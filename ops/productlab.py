#!/usr/bin/env python3
"""The only operational entry point: projects, briefing, authorized runs. Used by the ProductLab skill."""
import argparse
import json
import os
import re
import subprocess
import sys
import time

import profiles
import research
import runner
from bridge import CallTimeout, RateLimitError, authenticate
from gates import GateError, confined, verify_git_baseline


def engine_status():
    """Whether this exact engine may start operational runs. Reads files only."""
    root = runner.ROOT
    result = {'engine_home': str(root), 'orca_terminal': bool(os.environ.get('ORCA_TERMINAL_HANDLE'))}
    try:
        pin = json.loads((root / 'ops/installation.json').read_text())
        result['pin'] = pin['commit']
        verify_git_baseline(root, pin['manifest'], pin['commit'])
        result['pin_ok'] = True
        runner.require_ready(pin, json.loads((root / 'ops/evidence/acceptance.json').read_text()))
        result.update(certified=True, reason=None)
    except (GateError, OSError, ValueError, KeyError) as error:
        result.setdefault('pin_ok', False)
        result.update(certified=False, reason=str(error))
    return result


def projects():
    found = []
    for path in sorted((runner.ROOT / 'projects').glob('*/profile.json')):
        try:
            loaded = profiles.load(runner.ROOT, path.parent.name)
            found.append({'id': path.parent.name, 'name': loaded['profile']['name'], 'valid': True})
        except GateError as error:
            found.append({'id': path.parent.name, 'valid': False, 'reason': str(error)})
    return found


def runs(project=None):
    found = []
    for path in sorted((runner.ROOT / 'ops/runtime').glob(f'{project or "*"}/*/state.json')):
        data = json.loads(path.read_text())
        if 'engine' in data and 'calls' in data:
            found.append(research.summary(data))
    return found


def briefing(project):
    loaded = profiles.load(runner.ROOT, project)
    return {'profile': loaded['profile'], 'files': loaded['texts'], 'confirm_code': loaded['code'],
            'engine': engine_status(),
            'models': {role: ' '.join(values) for role, values in research.MODELS.items()}}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('doctor')
    commands.add_parser('list')
    new = commands.add_parser('new')
    new.add_argument('project')
    new.add_argument('--spec', required=True, help='JSON: name, request, criteria, brief_text, budget facoltativo')
    commands.add_parser('show').add_argument('project')
    start = commands.add_parser('start')
    start.add_argument('project')
    start.add_argument('--confirm', required=True, help='confirm_code mostrato da show: prova che il briefing è quello approvato')
    start.add_argument('--run-id')
    resume = commands.add_parser('resume')
    resume.add_argument('project')
    resume.add_argument('run_id')
    commands.add_parser('status').add_argument('project', nargs='?')
    args = parser.parse_args(argv)
    if args.command == 'doctor':
        result = engine_status()
    elif args.command == 'list':
        result = projects()
    elif args.command == 'new':
        with open(args.spec) as stream:
            loaded = profiles.create(runner.ROOT, args.project, json.load(stream))
        result = {'created': args.project, 'confirm_code': loaded['code']}
    elif args.command == 'show':
        result = briefing(args.project)
    elif args.command == 'status':
        result = runs(args.project)
    else:
        if not os.environ.get('ORCA_TERMINAL_HANDLE'):
            raise GateError('Avvio richiesto da un terminale in Orca')
        authenticate()  # subscriptions only; paid API variables are removed from every child process
        if args.command == 'start':
            run_id = args.run_id or time.strftime('run-%Y%m%d-%H%M%S')
            previous = runner.ROOT / 'ops/runtime' / args.project / run_id / 'state.json'
            if previous.is_file() and 'engine' in json.loads(previous.read_text()):
                raise GateError('Run già esistente: usa resume')
            result = research.run(args.project, run_id, code=args.confirm)
        else:
            if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,80}', args.run_id) or not confined(
                    runner.ROOT, f'ops/runtime/{args.project}/{args.run_id}/state.json').is_file():
                raise GateError('Run inesistente')
            result = research.run(args.project, args.run_id, resume=True)
    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
    if isinstance(result, dict) and args.command in ('start', 'resume'):
        return 0 if result['status'].startswith('completed') else 2
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except RateLimitError as error:
        print('IN PAUSA (quota): ' + str(error) + '. Riprendere con resume dopo il ripristino.', file=sys.stderr)
        sys.exit(3)
    except (GateError, CallTimeout, RuntimeError, ValueError, OSError, subprocess.SubprocessError) as error:
        print('BLOCKED: ' + str(error), file=sys.stderr, flush=True)
        sys.exit(1)
