"""Versioned interface to the shared ProductLab core: the only module that imports ops/.

Nothing under ops/ is modified. A change to any CORE_FILES hash invalidates the
ProductDev pin, never the other way round.
"""
import contextlib
import json
import os
from pathlib import Path
import sys

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE / 'ops'))

from bridge import CallTimeout, RateLimitError, authenticate, call, digest, save  # noqa: E402
from gates import GateError, RunState, confined, sha  # noqa: E402
from runner import review_accepts  # noqa: E402

INTERFACE_VERSION = 1
CORE_FILES = ('ops/bridge.py', 'ops/gates.py', 'ops/runner.py', 'ops/timeouts.json',
              'ops/agent-instructions.md', 'ops/schemas/review-role.json')
# Fixed on purpose: no automatic model or account change, no fallback.
GPT = ('codex', 'gpt-6.2-astra', 'high')


# ---- timeouts per call kind -------------------------------------------
# ops/timeouts.json (shared with ProductLab) stays untouched. Inside the ProductDev process only, the timeout of a call
# is looked up by the kind of the call (strategy, plan, briefing, audit, review) in dev/timeouts.json, which the owner
# can override in <state>/timeouts.json. Research calls (ProductLab) keep the shared value. The limit in force is
# written in the call receipt (timeout_seconds). A timeout never causes a re-send.
MIN_TIMEOUT, MAX_TIMEOUT = 60, 3600
_current = {'key': None}
bridge_module = sys.modules['bridge']
_shared_timeout_for = bridge_module.timeout_for


def state_home():
    return Path(os.environ.get('PRODUCTDEV_STATE') or Path.home() / '.productdev').resolve()


def timeout_config():
    values = json.loads((ENGINE / 'dev' / 'timeouts.json').read_text())
    override = state_home() / 'timeouts.json'
    if override.is_file():
        values.update(json.loads(override.read_text()))
    for key, value in values.items():
        if type(value) is not int or not MIN_TIMEOUT <= value <= MAX_TIMEOUT:
            raise ValueError(f'Timeout "{key}" non valido: intero tra {MIN_TIMEOUT} e {MAX_TIMEOUT} secondi')
    return values


def _timeout_for(role, research):
    if research:
        return _shared_timeout_for(role, research)
    values = timeout_config()
    key = _current['key']
    if key in values:
        return values[key]
    return values.get(role) or _shared_timeout_for(role, research)


@contextlib.contextmanager
def timeout_key(key):
    previous, _current['key'] = _current['key'], key
    try:
        yield
    finally:
        _current['key'] = previous


bridge_module.timeout_for = _timeout_for
