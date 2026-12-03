#!/usr/bin/env python3
"""Regenerate every derived hash of the tree in the right order, or check that they are current.

    python3 scripts/regen_pins.py            # rewrite: ACQUISITION_LOCK, ops/installation.json manifest, ops/integrity.json
                                             # (methods only), dev/pin.json
    python3 scripts/regen_pins.py --check    # change nothing; exit 1 and list what is stale
    python3 scripts/regen_pins.py --accept-core-change   # also re-record the core ProductDev consumes (deliberate)

This is bookkeeping, NOT a certification: it does not run tests (run tests/run_all.sh first) and never touches
ops/evidence. The `commit` of ops/installation.json is left as it is."""
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'ops'), str(ROOT / 'dev')]
import gates  # noqa: E402
import integrity  # noqa: E402

LOCK = re.compile(r'(ACQUISITION_LOCK = \{)(.*?)(\n\}\n)', re.S)


PENDING = {}  # path -> text computed in this run and not written yet (so --check never writes)


def sha(name):
    data = PENDING[name].encode() if name in PENDING else (ROOT / name).read_bytes()
    return hashlib.sha256(data).hexdigest()


def dump(data):
    return json.dumps(data, indent=2) + '\n'


def lock_text(text):
    names = re.findall(r'"([^"]+)":', LOCK.search(text).group(2))
    body = ''.join(f'\n    "{n}": "{sha("ops/" + n)}",' for n in names).rstrip(',')
    return LOCK.sub(lambda m: m.group(1) + body + ',' + m.group(3), text, count=1)


def plan(accept_core):
    """Ordered (path, new text). Each step reads the files the earlier steps wrote."""
    out = {}
    data_path = ROOT / 'ops/integrity.json'
    data = json.loads(data_path.read_text())
    data['methods'] = {n: sha(n) for n in integrity.methods()}
    if accept_core:
        data['core'] = {n: sha(n) for n in integrity.CORE_FILES}
        data['review_accepts_sha256'] = integrity.review_accepts_sha()
    out[data_path] = dump(data)
    sources = ROOT / 'ops/sources.py'
    out[sources] = lock_text(sources.read_text())
    PENDING['ops/sources.py'] = out[sources]  # later hashes depend on it
    pin_path = ROOT / 'ops/installation.json'
    pin = json.loads(pin_path.read_text())
    pin['manifest'] = {n: sha(n) for n in gates.CANONICAL_FILES[2:] if (ROOT / n).exists()}
    out[pin_path] = dump(pin)
    import productdev
    dev_path = ROOT / 'dev/pin.json'
    dev = {'interface_version': productdev.core.INTERFACE_VERSION,
           'files': {n: sha(n) for n in productdev.pinned_files()}}
    out[dev_path] = dump(dev)
    return out


def main(argv):
    check = '--check' in argv
    new = plan('--accept-core-change' in argv)
    stale = [str(p.relative_to(ROOT)) for p, text in new.items() if p.read_text() != text]
    if not check:
        for p, text in new.items():
            p.write_text(text)
    if check:
        print('stale: ' + ', '.join(stale) if stale else 'all derived hashes are current')
        return 1 if stale else 0
    print('rewritten: ' + ', '.join(stale) if stale else 'nothing to change')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
