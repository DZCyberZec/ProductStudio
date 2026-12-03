#!/usr/bin/env python3
"""The only operational entry point: projects, briefing, authorized runs. Used by the ProductLab skill."""
import argparse
import json
import os
import re
import subprocess
import sys
import time

import memory
import consult
import modules
import profiles
import research
import runner
from acquisition import archive, collect, connectors, limits
from bridge import CallTimeout, RateLimitError, authenticate, environment
from gates import GateError, confined, verify_git_baseline
from sources import fetch_public, verify_acquisition
import integrity


def engine_status():
    """Whether this exact engine may start operational runs. Reads files only."""
    root = runner.ROOT
    result = {'engine_home': str(root), 'orca_terminal': bool(os.environ.get('ORCA_TERMINAL_HANDLE'))}
    head = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=root, capture_output=True, text=True)
    result['engine_commit'] = head.stdout.strip() or None
    try:
        pin = json.loads((root / 'ops/installation.json').read_text())
        result['pin'] = pin['commit']
        verify_git_baseline(root, pin['manifest'], pin['commit'])
        verify_acquisition()
        result['pin_ok'] = True
        runner.require_ready(pin, json.loads((root / 'ops/evidence/acceptance.json').read_text()))
        result.update(certified=True, reason=None)
    except (GateError, OSError, ValueError, KeyError) as error:
        result.setdefault('pin_ok', False)
        result.update(certified=False, reason=str(error))
    result['integrity'] = integrity.report()  # informational: methods and shared core, see ops/integrity.py
    return result


def auth(providers):
    """Subscription checks, only for the providers this work can call: a Claude-only run needs no Codex login.
    The full check is bridge.authenticate; the single-provider checks are the same commands and conditions."""
    providers = set(providers)
    if providers >= {'claude', 'codex'}:
        return authenticate()
    env, found = environment(), {}
    if 'claude' in providers:
        account = json.loads(subprocess.run(['claude', 'auth', 'status'], env=env, text=True, capture_output=True,
                                            check=True, timeout=30).stdout)
        if not (account.get('loggedIn') and account.get('authMethod') == 'claude.ai'
                and account.get('planTier') == 'max_5x'):
            raise RuntimeError('Claude Max 5x ufficiale non verificato')
        found['claude'] = {k: account[k] for k in ('authMethod', 'planTier')}
    if 'codex' in providers:
        done = subprocess.run(['codex', 'login', 'status'], env=env, text=True, capture_output=True, timeout=30)
        if done.returncode or 'using ChatGPT' not in done.stdout + done.stderr:
            raise RuntimeError('Login Codex ChatGPT non verificato')
        found['codex'] = 'ChatGPT'
    return dict(found, paid_api_environment_removed=True)


def providers_for(profile):
    """Claude always; Codex only when the profile allows GPT calls."""
    return ('claude', 'codex') if profile['budget'].get('gpt_calls', 1) > 0 else ('claude',)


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


def preview(project, module=None):
    """Run only the planned acquisitions, with no model and no quota: coverage before spending."""
    loaded = profiles.load(runner.ROOT, project)
    chosen = [profiles.module_view(loaded, module)['module']] if module else loaded['profile'].get('modules', [])
    if not chosen:
        raise GateError('Il progetto non definisce moduli con acquisizioni')
    verify_acquisition()
    folder = confined(runner.ROOT, f'projects/{project}/acquisitions/{time.strftime("%Y%m%d-%H%M%S")}')
    result = {'folder': folder.relative_to(runner.ROOT).as_posix(), 'modules': []}
    for item in chosen:
        target = folder / item['id']
        collector = collect.Collector(archive.Archive(target), limits.load(), fetch_public,
                                      item.get('browser_hosts', ()))
        done = collect.run_plan(collector, item.get('acquisitions', []), target / 'plan')
        result['modules'].append({'module': item['id'], 'queries': [
            {'id': r['task']['id'], 'items': len(r['items']), 'status': r['coverage']['status'],
             'total_reported': r['coverage'].get('total_reported'), 'gaps': r['coverage']['gaps']} for r in done]})
    return result


def briefing(project):
    loaded = profiles.load(runner.ROOT, project)
    return {'profile': loaded['profile'], 'files': loaded['texts'], 'confirm_code': loaded['code'],
            'engine': engine_status(),
            'models': {role: ' '.join(values) for role, values in research.MODELS.items()}}


def request_of(args):
    """The consultation request from a brief file (one JSON, preferred) or from the separate options."""
    brief = consult.read_brief(args.brief) if getattr(args, 'brief', None) else {}
    if brief and (args.question or args.question_file or args.context_file or args.attach or args.decision):
        raise GateError('Con --brief la richiesta sta tutta nel file: niente altre opzioni di contenuto')
    if brief:
        question, reason, context = brief.get('question'), brief.get('reason'), brief.get('context')
        attach, decisions = brief.get('attach', []), brief.get('decisions', [])
    else:
        if bool(args.question) == bool(args.question_file):
            raise GateError('Una sola tra --question, --question-file e --brief')
        question = args.question or consult.read_input(args.question_file)
        reason = args.reason
        context = consult.read_input(args.context_file) if args.context_file else None
        attach, decisions = args.attach, args.decision
    return dict(question=question, reason=reason or args.reason, attach=attach, context=context, decisions=decisions,
                alternatives=brief.get('alternatives'), reasoning=brief.get('reasoning'),
                open_points=brief.get('open_points'))


def consultation(args):
    if args.show:
        return consult.show(args.topic)
    if getattr(args, 'wait', False):  # local engine state only: no terminal, no provider
        if bool(getattr(args, 'turn', None)) == bool(getattr(args, 'brief', None)):
            raise GateError('Indicare il turno (--turn) oppure il brief (--brief)')
        key = None
        if args.brief:
            request = request_of(args)
            data = consult.load(consult.folder_of(args.topic)) or {'context': '', 'decisions': []}
            packet, _ = consult.request(args.topic, data, request['question'], request['reason'] or 'attesa',
                                        request['attach'], request['context'], request['decisions'],
                                        request['alternatives'], request['reasoning'], request['open_points'])
            key = consult.identity(packet)
        return consult.wait(args.topic, args.turn, key, args.max_seconds)
    if not os.environ.get('ORCA_TERMINAL_HANDLE'):
        raise GateError('Avvio richiesto da un terminale in Orca')
    status = engine_status()
    if not status['pin_ok']:
        raise GateError('Pin del motore non verificato: ' + str(status['reason']))
    request = request_of(args)
    # the login is checked only when a call is really about to be made: only the strategist is called
    result = consult.consult(args.topic, gpt_calls=args.gpt_calls, again=getattr(args, 'again', False),
                             retry_quota=getattr(args, 'retry_quota', False),
                             before_call=lambda: auth(('codex',)), **request)
    return dict(result, engine_certified=status['certified'])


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
    catalogue = commands.add_parser('sources', help='banche dati primarie disponibili, da consultare prima del piano')
    catalogue.add_argument('--tag', action='append', default=[])
    catalogue.add_argument('--territory')
    acquire = commands.add_parser('acquire', help='solo acquisizioni del piano, senza modelli')
    acquire.add_argument('project')
    acquire.add_argument('--module')
    extend = commands.add_parser('extend', help='estensione esplicita e registrata del budget di una run, senza modelli')
    extend.add_argument('project')
    extend.add_argument('run_id')
    extend.add_argument('--reason', required=True)
    extend.add_argument('--model-calls', type=int, default=0)
    extend.add_argument('--gpt-calls', type=int, default=0)
    extend.add_argument('--tokens', type=int, default=0)
    commands.add_parser('memory', help='vista derivata in memory-export/, senza modelli')
    ask = commands.add_parser('consult', help='consulenza strategica: un parere mirato di GPT, senza ricerca')
    ask.add_argument('topic')
    ask.add_argument('--question')
    ask.add_argument('--question-file')
    ask.add_argument('--reason')
    ask.add_argument('--attach', action='append', default=[])
    ask.add_argument('--context-file', help='contesto (max 12000 caratteri), salvato prima della chiamata')
    ask.add_argument('--decision', action='append', default=[], help='decisione approvata dal proprietario: solo su sua conferma')
    ask.add_argument('--gpt-calls', type=int, help='tetto di chiamate GPT, valido solo alla creazione del tema')
    ask.add_argument('--brief', help='file JSON con tutta la richiesta (percorso relativo alla radice del motore)')
    ask.add_argument('--again', action='store_true', help='nuova consultazione voluta, anche se identica a una già inviata')
    ask.add_argument('--retry-quota', action='store_true', help='nuovo tentativo dopo quota esaurita, solo su richiesta del proprietario')
    ask.add_argument('--wait', action='store_true', help='attende la fine della consultazione dallo stato del motore (--turn o --brief)')
    ask.add_argument('--turn', help='identità del turno da attendere')
    ask.add_argument('--max-seconds', type=int, default=330, help='attesa massima di --wait; scaduta, la consultazione resta in corso')
    ask.add_argument('--show', action='store_true', help='contesto, decisioni e turni con stato reale, senza chiamate')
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
    elif args.command == 'sources':
        result = connectors.describe(args.tag, args.territory)
    elif args.command == 'acquire':
        result = preview(args.project, args.module)
    elif args.command == 'extend':
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,80}', args.run_id):
            raise GateError('Run inesistente')
        result = research.extend(args.project, args.run_id, args.reason, {
            'model_calls': args.model_calls, 'gpt_calls': args.gpt_calls, 'total_tokens': args.tokens})
    elif args.command == 'memory':
        result = [p.relative_to(runner.ROOT).as_posix() for p in memory.export(runner.ROOT)]
    elif args.command == 'consult':
        result = consultation(args)
    else:
        if not os.environ.get('ORCA_TERMINAL_HANDLE'):
            raise GateError('Avvio richiesto da un terminale in Orca')
        profile = profiles.load(runner.ROOT, args.project)['profile']
        auth(providers_for(profile))  # subscriptions only; paid API variables are removed from every child process
        modular = 'modules' in profile
        workflow = modules.run if modular else research.run
        if args.command == 'start':
            run_id = args.run_id or time.strftime('run-%Y%m%d-%H%M%S')
            previous = runner.ROOT / 'ops/runtime' / args.project / run_id / 'state.json'
            if previous.is_file() and 'engine' in json.loads(previous.read_text()) \
                    or confined(runner.ROOT, f'projects/{args.project}/runs/{run_id}/modules.json').is_file():
                raise GateError('Run già esistente: usa resume')
            result = workflow(args.project, run_id, code=args.confirm)
        else:
            known = f'projects/{args.project}/runs/{args.run_id}/modules.json' if modular \
                else f'ops/runtime/{args.project}/{args.run_id}/state.json'
            if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,80}', args.run_id) \
                    or not confined(runner.ROOT, known).is_file():
                raise GateError('Run inesistente')
            result = workflow(args.project, args.run_id, resume=True)
    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
    if args.command == 'consult' and result.get('status') in ('pending', 'stopped_uncertain', 'malformed_output', 'in_progress'):
        return {'pending': 3, 'in_progress': 4}.get(result['status'], 2)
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
