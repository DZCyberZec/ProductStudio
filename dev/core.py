"""Versioned interface to the shared ProductLab core: the only module that imports ops/.

Nothing under ops/ is modified. A change to any CORE_FILES hash invalidates the
ProductDev pin, never the other way round.
"""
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
