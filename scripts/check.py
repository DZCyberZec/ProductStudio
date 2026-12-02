#!/usr/bin/env python3
"""Prerequisite check: `which` and `--version` only. No login, no network, no model call."""
import shutil
import subprocess
import sys

MIN_PYTHON = (3, 9)  # shortcut: from the stdlib APIs used (Path.is_relative_to); tests ran on 3.11 and 3.13 only


def version(tool):
    path = shutil.which(tool)
    if not path:
        return None, ''
    try:
        out = subprocess.run([path, '--version'], capture_output=True, text=True, timeout=15)
        return path, (out.stdout or out.stderr).strip().splitlines()[0] if (out.stdout or out.stderr).strip() else '?'
    except (OSError, subprocess.TimeoutExpired):
        return path, 'version not readable'


def main():
    ok = sys.version_info >= MIN_PYTHON
    print(f"[{'ok' if ok else 'FAIL'}] python {sys.version.split()[0]} (required >= {'.'.join(map(str, MIN_PYTHON))})")
    failed = not ok
    for tool, need, why in (('git', True, 'required by the gates and by ProductDev worktrees'),
                            ('codex', False, 'needed for GPT consultations and reviews'),
                            ('claude', False, 'needed for ProductLab research runs and, for the login check, by ProductDev consultations')):
        path, text = version(tool)
        if path:
            print(f'[ok] {tool}: {text} ({path})')
        else:
            print(f"[{'FAIL' if need else 'missing'}] {tool} not found: {why}")
            failed = failed or need
    try:
        import jsonschema  # noqa: F401
        print('[ok] jsonschema (python package, required by ops/bridge.py and ops/profiles.py)')
    except ImportError:
        print('[FAIL] jsonschema not installed: pip install jsonschema')
        failed = True
    print('Not checked here: CLI login state, macOS sandbox-exec (ProductDev verify), Orca (ProductLab runs), AliasMode (browser).')
    print('Result: ' + ('prerequisites missing' if failed else 'required prerequisites present (codex/claude only needed for live runs)'))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
