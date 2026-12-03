#!/usr/bin/env python3
"""Create an isolated, working copy of the engine (own folder, own git history, own state) next to the source checkout.

    python3 scripts/install_engine.py --home ~/.productstudio/engine [--workspace ~/.productstudio/workspace-next]

What it does, in this order, and nothing else:
 1. clones the source checkout (which must be clean and committed) into --home; refuses if --home exists;
 2. copies the neutral governance templates (templates/governance/) into the copy and commits them;
 3. writes ops/installation.json from that commit (pin: commit + hashes of the canonical files) and commits it;
 4. checks `doctor`: the pin must verify; `certified` stays false (structured research stays blocked until you run and approve an acceptance run);
 5. with --workspace: creates a small git folder with a project-level test skill `productlab-next` (the same SKILL.md under another name, so it never
    competes with an installed `productlab`) and a project setting that exports PRODUCTSTUDIO_HOME. Add that folder to Orca and start Claude Code in it.
It never touches ~/.claude, ~/.codex or any installed skill, and makes no model call. Remove everything with: rm -rf <home> <workspace>.
State (consultations, runs, evidence) lives untracked inside --home; the source checkout is never written to after the clone."""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1]
IDENTITY = ['-c', 'user.name=ProductStudio installer', '-c', 'user.email=installer@localhost.invalid', '-c', 'commit.gpgsign=false']


def git(cwd, *args, check=True):
    done = subprocess.run(['git', *IDENTITY, *args], cwd=cwd, capture_output=True, text=True)
    if check and done.returncode:
        raise SystemExit(f'git {" ".join(args)} failed in {cwd}: {done.stderr.strip()}')
    return done.stdout.strip()


def install_governance(home):
    base = home / 'templates/governance'
    if not base.is_dir():
        raise SystemExit('templates/governance is missing in the source')
    for path in sorted(p for p in base.rglob('*') if p.is_file() and p.name != 'README.md'):
        target = home / path.relative_to(base)
        if target.exists():
            raise SystemExit(f'{target.relative_to(home)} already exists in the source: governance files are not shipped there')
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(path, target)


def pin(home):
    sys.path.insert(0, str(home / 'ops'))
    import gates
    path = home / 'ops/installation.json'
    data = json.loads(path.read_text())
    data['commit'] = git(home, 'rev-parse', 'HEAD')
    data['manifest'] = gates.baseline(home)
    path.write_text(json.dumps(data, indent=2) + '\n')


def doctor(home):
    env = {**os.environ, 'PRODUCTSTUDIO_HOME': str(home), 'ORCA_TERMINAL_HANDLE': os.environ.get('ORCA_TERMINAL_HANDLE', 'installer-check'),
           'PYTHONDONTWRITEBYTECODE': '1'}
    done = subprocess.run([sys.executable, str(home / 'ops/productlab.py'), 'doctor'], cwd=home, env=env, capture_output=True, text=True)
    if done.returncode:
        raise SystemExit('doctor failed: ' + done.stderr.strip())
    return json.loads(done.stdout)


def test_skill(home, workspace):
    text = (home / 'skills/productlab/SKILL.md').read_text()
    text, count = re.subn(r'^name: productlab$', 'name: productlab-next', text, count=1, flags=re.M)
    text, count2 = re.subn(r'^description: >-\n', 'description: >-\n  TEST BUILD of ProductLab 0.3.0 (ProductStudio). Use only when the user types /productlab-next.\n', text, count=1, flags=re.M)
    if count != 1 or count2 != 1:
        raise SystemExit('unexpected SKILL.md frontmatter')
    skill = workspace / '.claude/skills/productlab-next'
    skill.mkdir(parents=True)
    (skill / 'SKILL.md').write_text(text)
    (workspace / '.claude/settings.json').write_text(json.dumps({'env': {'PRODUCTSTUDIO_HOME': str(home)}}, indent=2) + '\n')
    (workspace / 'CLAUDE.md').write_text('# ProductStudio test workspace\n\nThis folder is used with the skill `productlab-next`. In conversations here, the skill\'s section on memory decides what to read from the owner\'s notes: '
                                         'do not read the notes index, project notes or earlier discussions at the start of a conversation on your own initiative, even if a general instruction suggests it. '
                                         'Read the profile only when the answer depends on the owner\'s skills and resources.\n')
    (workspace / 'README.md').write_text('# ProductStudio test workspace\n\nProject-level test skill `productlab-next`; the engine is in `' + str(home) + '`.\n')
    git(workspace, 'init', '-q')
    git(workspace, 'add', '-A')
    git(workspace, 'commit', '-q', '-m', 'Test workspace for the productlab-next skill')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--home', required=True, type=Path)
    parser.add_argument('--workspace', type=Path)
    parser.add_argument('--source', type=Path, default=SOURCE)
    args = parser.parse_args(argv)
    home, source = args.home.expanduser().resolve(), args.source.resolve()
    if home.exists() or (args.workspace and args.workspace.expanduser().exists()):
        raise SystemExit('refusing to overwrite: --home or --workspace already exists')
    if git(source, 'status', '--porcelain'):
        raise SystemExit('the source checkout has uncommitted changes: commit them first')
    home.parent.mkdir(parents=True, exist_ok=True)
    git(home.parent, 'clone', '-q', '--no-hardlinks', str(source), str(home))
    install_governance(home)
    git(home, 'add', '-A')
    git(home, 'commit', '-q', '-m', 'Governance templates (installation)')
    pin(home)
    git(home, 'add', '-A')
    git(home, 'commit', '-q', '-m', 'Installation pin')
    status = doctor(home)
    if not status.get('pin_ok'):
        raise SystemExit('the pin did not verify: ' + str(status.get('reason')))
    if status.get('certified'):
        raise SystemExit('unexpected: a new installation must not be certified')
    if args.workspace:
        workspace = args.workspace.expanduser().resolve()
        workspace.mkdir(parents=True)
        test_skill(home, workspace)
    print(json.dumps({'home': str(home), 'workspace': str(args.workspace.expanduser().resolve()) if args.workspace else None,
                      'source_commit': git(source, 'rev-parse', 'HEAD'), 'pin_ok': status['pin_ok'], 'certified': status['certified'],
                      'reason': status['reason'], 'integrity': status.get('integrity')}, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
