"""Integrity beyond the pins: the methodology files (guidance text, not code) and the core that ProductDev consumes.

The pins already cover the engine code, the skill and the acquisition subsystem. This adds what they do not cover:
- methods: a silent edit of a methodology document is reported;
- core: the files and the one function (`review_accepts`) that ProductDev imports stay as they were when the two
  components were joined. A deliberate change is recorded with `scripts/regen_pins.py --accept-core-change`.
Reads files only; informational (never blocks a run). Regenerating these hashes is not a certification."""
import ast
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(__file__).with_name('integrity.json')
CORE_FILES = ('ops/bridge.py', 'ops/gates.py', 'ops/timeouts.json', 'ops/agent-instructions.md',
              'ops/schemas/review-role.json')  # runner.py is shared too, but only review_accepts is consumed


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def methods():
    files = [p for p in (ROOT / 'skills/productlab/methods').rglob('*') if p.is_file()]
    files.append(ROOT / 'skills/productlab/operations.md')  # the engine procedures, loaded only when the engine is used
    return sorted(p.relative_to(ROOT).as_posix() for p in files)


def review_accepts_sha(root=ROOT):
    text = (Path(root) / 'ops/runner.py').read_text()
    node = next(n for n in ast.parse(text).body if isinstance(n, ast.FunctionDef) and n.name == 'review_accepts')
    return hashlib.sha256(ast.get_source_segment(text, node).encode()).hexdigest()


def current():
    return {'methods': {name: sha(ROOT / name) for name in methods()},
            'core': {name: sha(ROOT / name) for name in CORE_FILES},
            'review_accepts_sha256': review_accepts_sha()}


def report():
    """What differs from the recorded hashes. `methods_ok` and `core_ok` are False when anything differs."""
    try:
        recorded = json.loads(DATA.read_text())
        now = current()
        changed = [f'method: {n}' for n in sorted(set(now['methods']) | set(recorded['methods']))
                   if now['methods'].get(n) != recorded['methods'].get(n)]
        core = [f'core: {n}' for n in CORE_FILES if now['core'][n] != recorded['core'].get(n)]
        if now['review_accepts_sha256'] != recorded['review_accepts_sha256']:
            core.append('core: runner.review_accepts')
    except (OSError, ValueError, StopIteration, KeyError, TypeError, AttributeError, SyntaxError) as error:
        return {'methods_ok': False, 'core_ok': False, 'changed': ['integrity data or core unreadable: ' + repr(error)]}
    return {'methods_ok': not changed, 'core_ok': not core, 'changed': changed + core}
