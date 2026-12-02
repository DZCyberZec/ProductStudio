"""ProductDev level L: coordinates the existing M increments of a whole product.

It is a coordinator, not an orchestrator: every increment is an ordinary M run (new/approve/verify/review of
productdev.py) and every guarantee of that engine stays in force. This module only keeps the product plan and
the per-increment state, orders the increments with graphlib, derives each increment's SPEC from the plan the
owner approved, and integrates accepted work. It never calls GPT itself: the only GPT calls are the reviews
(and the corrections) of the M runs, which are counted against the product budget.

An AI call whose outcome is uncertain is never sent again here: the increment waits for the owner.
That blocks automatic resending; it is not a guarantee that the provider executed the call once.
"""
import contextlib
import datetime
import fcntl
import os
import graphlib
import json
from pathlib import Path
import re
import shutil
import subprocess

import core
import policy
import productdev as pd
import safety
import workers
from core import CallTimeout, GateError, RateLimitError, RunState

PRODUCT = re.compile(r'p-\d{3}')
ID = re.compile(r'[a-z][a-z0-9-]{0,30}')
FINISHED = ('accepted', 'adopted')
PROVISIONAL = ('provisional',)  # integrated and locally verified; no independent approval yet
BUDGET_OPTIONAL = ('corrections', 'review_seconds', 'tokens', 'workers', 'wall_minutes')
ALTERNATIVES = ('Alternative: cambiare il profilo del componente, accettare debito tecnico, proseguire su base provvisoria '
                'per i componenti non critici, fermarsi, o alzare il tetto con il tuo codice.')
STARTABLE = ('pending', 'stale')
DEFAULTS = {'setup': [], 'setup_network': False, 'ui': None, 'needs': [], 'priority': 100, 'owner_gate': None,
            'existing': None, 'profile': None, 'critical': None, 'owns': [], 'contract': '', 'complexity': 'ordinary',
            'review_requested': False, 'owner_class': None}
REQUIRED = ('id', 'scope', 'title', 'request', 'brief', 'criteria')
# What the owner sees and approves besides the mandate: changing any of these needs a new owner code.
ACCEPTANCE = ('request', 'brief', 'criteria', 'tests', 'setup', 'setup_network', 'ui', 'existing')
RIGOR = {None: -1, 'FAST': 0, 'BALANCED': 1, 'STRICT': 2}


# ---- plan --------------------------------------------------------------

def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def argv_tuples(plan):
    found = {tuple(c) for c in plan['integration']['tests']}
    ui = plan['integration']['ui']
    if ui:
        found.add(tuple(ui['serve']))
    for inc in plan['increments']:
        found |= {tuple(c) for c in inc['tests'] + inc['setup']}
        for ui in (inc['ui'], (inc['existing'] or {}).get('ui')):
            if ui:
                found.add(tuple(ui['serve']))
        found |= {tuple(c) for c in (inc['existing'] or {}).get('tests', [])}
    return found


def check_plan(plan):
    """Validate and normalise a product plan (defaults filled, so that hashes are stable)."""
    required = {'product', 'base', 'plan', 'mandate', 'integration', 'increments'}
    if not isinstance(plan, dict) or not required <= set(plan) <= required | {'profile', 'parallel'}:
        raise GateError('Piano: campi product, base, plan, mandate, integration, increments (opzionali profile, parallel)')
    plan = {**plan, 'profile': plan.get('profile'), 'parallel': plan.get('parallel')}
    if plan['profile'] is not None and plan['profile'] not in policy.load_profiles()['profiles']:
        raise GateError('Piano: profilo sconosciuto')
    if plan['parallel'] is not None and (not isinstance(plan['parallel'], dict) or set(plan['parallel']) != {'max_workers'}
                                         or type(plan['parallel']['max_workers']) is not int or not 1 <= plan['parallel']['max_workers'] <= 4):
        raise GateError('Piano: parallel {max_workers: 1-4}')
    mandate = plan['mandate']
    if not isinstance(mandate, dict) or set(mandate) != {'perimeter', 'budget'}:
        raise GateError('Piano: mandate con perimeter e budget')
    perimeter, budget = mandate['perimeter'], mandate['budget']
    if not isinstance(perimeter, dict) or not perimeter or not all(
            ID.fullmatch(k) and isinstance(v, str) and v.strip() for k, v in perimeter.items()):
        raise GateError('Piano: perimeter come {id: testo}, almeno una voce')
    if not isinstance(budget, dict) or not {'gpt_calls', 'increments'} <= set(budget) <= {'gpt_calls', 'increments', *BUDGET_OPTIONAL} or not all(
            type(v) is int and v > 0 for v in budget.values()):
        raise GateError('Piano: budget {gpt_calls, increments} interi positivi')
    integration = plan['integration']
    if not isinstance(integration, dict) or set(integration) != {'tests', 'ui'}:
        raise GateError('Piano: integration con tests e ui')
    pd.commands(integration['tests'], 'integration.tests', False)
    pd.check_ui(integration['ui'])
    if not all(isinstance(plan[k], str) and plan[k].strip() for k in ('product', 'base')):
        raise GateError('Piano: product e base obbligatori')
    if not isinstance(plan['increments'], list) or not plan['increments']:
        raise GateError('Piano: serve almeno un incremento')
    fixed, seen = [], set()
    for raw in plan['increments']:
        if not isinstance(raw, dict) or not set(REQUIRED) <= set(raw) <= set(REQUIRED) | set(DEFAULTS) | {'tests'}:
            raise GateError('Incremento: campi ammessi ' + ', '.join(sorted(set(REQUIRED) | set(DEFAULTS) | {'tests'})))
        inc = {**DEFAULTS, 'tests': [], **raw}
        if not isinstance(inc['id'], str) or not ID.fullmatch(inc['id']) or inc['id'] in seen:
            raise GateError('Incremento: id minuscolo e unico: ' + str(inc['id']))
        seen.add(inc['id'])
        if inc['scope'] not in perimeter:
            raise GateError(f'{inc["id"]}: scope fuori dal perimetro approvabile')
        if not all(isinstance(inc[k], str) and inc[k].strip() for k in ('title', 'request', 'brief')):
            raise GateError(f'{inc["id"]}: title, request e brief obbligatori')
        criteria = inc['criteria']
        if not isinstance(criteria, list) or not 1 <= len(criteria) <= 8 or not all(
                isinstance(c, str) and c.strip() for c in criteria):
            raise GateError(f'{inc["id"]}: da 1 a 8 criteri')
        pd.commands(inc['tests'], inc['id'] + '.tests', not inc['existing'])
        pd.commands(inc['setup'], inc['id'] + '.setup', False)
        if type(inc['setup_network']) is not bool or type(inc['priority']) is not int:
            raise GateError(f'{inc["id"]}: setup_network booleano e priority intera')
        pd.check_ui(inc['ui'])
        if inc['profile'] is not None and inc['profile'] not in policy.load_profiles()['profiles']:
            raise GateError(f'{inc["id"]}: profilo sconosciuto')
        if inc['critical'] not in (None, True, False) or inc['complexity'] not in ('ordinary', 'complex') or type(inc['review_requested']) is not bool \
                or inc['owner_class'] not in (None, 'ordinary'):
            raise GateError(f'{inc["id"]}: critical null/bool, complexity ordinary|complex, review_requested bool, owner_class null|ordinary')
        if not isinstance(inc['owns'], list) or not all(isinstance(g, str) and g and not g.startswith('/') and '..' not in g for g in inc['owns']) \
                or not isinstance(inc['contract'], str):
            raise GateError(f'{inc["id"]}: owns come lista di percorsi relativi, contract testo')
        gate = inc['owner_gate']
        if gate is not None and (not isinstance(gate, dict) or set(gate) != {'when', 'reason'}
                                 or gate['when'] not in ('start', 'integrate') or not str(gate['reason']).strip()):
            raise GateError(f'{inc["id"]}: owner_gate null oppure {{when: start|integrate, reason}}')
        existing = inc['existing']
        if existing is not None and (inc['owner_gate'] or inc['setup_network'] or inc['setup']):
            raise GateError(f'{inc["id"]}: il lavoro già fatto (existing) non ha soglie, setup o rete: si verifica solo con evidenze')
        if existing is not None:
            if not isinstance(existing, dict) or set(existing) - {'commit', 'tests', 'ui', 'note'} or not isinstance(
                    existing.get('commit'), str):
                raise GateError(f'{inc["id"]}: existing con commit e, per le evidenze, tests e ui')
            existing.setdefault('tests', [])
            existing.setdefault('ui', None)
            pd.commands(existing['tests'], inc['id'] + '.existing.tests', False)
            pd.check_ui(existing['ui'])
        if not isinstance(inc['needs'], list) or not all(isinstance(n, str) for n in inc['needs']):
            raise GateError(f'{inc["id"]}: needs come lista di id')
        fixed.append(inc)
    for inc in fixed:
        if inc['id'] in inc['needs'] or not set(inc['needs']) <= seen:
            raise GateError(f'{inc["id"]}: dipendenza sconosciuta o su se stesso')
    try:
        graphlib.TopologicalSorter({i['id']: i['needs'] for i in fixed}).prepare()
    except graphlib.CycleError as error:
        raise GateError('Dipendenze circolari: ' + ' -> '.join(error.args[1])) from error
    if any(not i['existing'] for i in fixed) and not plan['plan']:
        raise GateError('Gli incrementi da sviluppare richiedono la consultazione "plan" (campo plan)')
    if len([i for i in fixed if not i['existing']]) > budget['increments']:
        raise GateError('Piano: più incrementi da sviluppare del budget')
    return {**plan, 'increments': fixed}


def definition(inc):
    keys = ('request', 'brief', 'criteria', 'tests', 'setup', 'setup_network', 'ui', 'existing', 'profile', 'critical',
            'complexity', 'review_requested', 'owner_class')
    return core.digest(canonical({k: inc[k] for k in keys}))


def mandate_of(plan):
    commands = sorted(list(c) for c in argv_tuples(plan))
    mandate = {**plan['mandate'], 'commands': commands}
    return {**mandate, 'sha256': core.digest(canonical(mandate))}


# ---- state -------------------------------------------------------------

def load(name, pid):
    if not PRODUCT.fullmatch(pid):
        raise GateError('Id prodotto non valido: ' + pid)
    path = pd.run_dir(name, pid) / 'state.json'
    if not path.is_file() or pd.read(path).get('kind') != 'product':
        raise GateError('Prodotto sconosciuto: ' + pid)
    return pd.read(path)


def mutate(name, pid, change):
    """One short critical section: the project lock is never held while an M run command executes."""
    with RunState(pd.home(), name, pid) as state:
        change(state.data)
        state.save()
        return json.loads(json.dumps(state.data))


def note(data, text):
    data.setdefault('log', []).append({'at': pd.now(), 'text': text})


def plan_inc(data, inc_id):
    return next(i for i in data['plan']['increments'] if i['id'] == inc_id)


def spec_for(data, inc, base):
    """The SPEC of an increment, derived from the approved plan: product tests always run as regression."""
    plan = data['plan']
    tests = inc['tests'] + [c for c in plan['integration']['tests'] if c not in inc['tests']]
    spec = {'request': f'[{data["run_id"]}/{inc["id"]}#{data["incs"][inc["id"]]["attempt"] + 1}] {inc["request"]}',
            'level': 'M', 'brief': inc['brief'], 'criteria': inc['criteria'], 'tests': tests, 'setup': inc['setup'],
            'setup_network': inc['setup_network'], 'base': base, 'plan': plan['plan'], 'ui': inc['ui']}
    named = [x for x in (plan.get('profile'), inc['profile']) if x]
    if named:
        spec['profile'] = policy.stronger(named[0], named[-1])
    if inc['critical']:
        spec['critical'] = True
    if inc['review_requested']:
        spec['review_requested'] = True
    if inc['complexity'] != 'ordinary':
        spec['complexity'] = inc['complexity']
    if inc['owner_class']:
        spec['owner_class'] = inc['owner_class']
    return spec


def used_calls(name, data):
    return usage(name, data)['calls']


def call_seconds(name, run, call):
    path = pd.run_dir(name, run['run_id']) / 'calls' / f'{call["n"]:02}' / f'{call["role"]}.receipt.json'
    if call['status'] == 'submitted' or not path.is_file():
        return 0
    started = pd.read(path).get('started_at')
    return max(0, int(path.stat().st_mtime - started)) if started else 0


def usage(name, data):
    """What the product has consumed, from the run states and receipts. `reserved` holds back the calls a running increment may
    still need, so that concurrent increments cannot all spend the same remaining budget."""
    figures = {'calls': 0, 'tokens_in': 0, 'tokens_out': 0, 'review_seconds': 0, 'corrections': 0, 'reserved': 0}
    for record in data['incs'].values():
        for run_id in record['runs']:
            run = pd.read(pd.run_dir(name, run_id) / 'state.json')
            figures['calls'] += pd.used(run)
            figures['corrections'] += run.get('corrections') or 0
            for call in run.get('calls', []):
                tokens = call.get('usage') or {}
                figures['tokens_in'] += tokens.get('input_tokens', 0)
                figures['tokens_out'] += tokens.get('output_tokens', 0)
                figures['review_seconds'] += call_seconds(name, run, call)
            if record['state'] == 'implementing' and record.get('run') == run_id and run['status'] in (
                    'approved', 'tests_failed', 'changes_requested', 'verified', 'rate_limited'):
                figures['reserved'] += max(0, pd.MAX_REVIEW_CALLS - pd.used(run))
    return figures


def budget(name, data):
    limit = data['mandate']['budget']
    started = sum(1 for r in data['incs'].values() if r['runs'])
    spent = usage(name, data)
    out = {'gpt_calls': limit['gpt_calls'], 'used': spent['calls'], 'remaining': limit['gpt_calls'] - spent['calls'],
           'reserved': spent['reserved'], 'available': limit['gpt_calls'] - spent['calls'] - spent['reserved'],
           'increments': limit['increments'], 'started': started,
           'tokens_observed': spent['tokens_in'] + spent['tokens_out'], 'review_seconds': spent['review_seconds'],
           'corrections': spent['corrections']}
    for key in BUDGET_OPTIONAL:
        if key in limit:
            out['limit_' + key] = limit[key]
    began = datetime.datetime.strptime(data['created_at'], '%Y-%m-%dT%H:%M:%S%z')
    out['wall_minutes'] = int((datetime.datetime.now(began.tzinfo) - began).total_seconds() // 60)
    return out


def over_budget(figures):
    """Why a new call must not start, or None. Token and time limits are observed after the fact: the stop is conservative
    (a typical next call is added) because the provider cannot cap a call in advance."""
    if figures['remaining'] < 1:
        return 'chiamate GPT del prodotto esaurite'
    ceiling = os.environ.get('PD_CALL_CEILING')  # the owner's cap for this session, tighter than the mandate's
    if ceiling and figures['used'] >= int(ceiling):
        return 'tetto di chiamate GPT fissato dal proprietario per questa sessione'
    if 'limit_corrections' in figures and figures['corrections'] >= figures['limit_corrections']:
        return 'correzioni del prodotto esaurite'
    if 'limit_review_seconds' in figures and figures['review_seconds'] >= figures['limit_review_seconds']:
        return 'tempo di revisione esaurito'
    if 'limit_wall_minutes' in figures and figures.get('wall_minutes', 0) >= figures['limit_wall_minutes']:
        return 'tempo complessivo del prodotto esaurito'
    if 'limit_tokens' in figures and figures['tokens_observed'] + 60_000 > figures['limit_tokens']:
        return 'token osservati vicini al tetto (stima conservativa della prossima chiamata: 60.000)'
    return None


@contextlib.contextmanager
def exclusive(name, pid):
    """One command at a time per product: two concurrent advances would race on run creation and integration."""
    load(name, pid)
    with (pd.run_dir(name, pid) / 'product.lock').open('a+') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise GateError('Prodotto in uso da un altro comando') from error
        yield


def locked(function):
    def wrapper(name, pid, *args, **kwargs):
        with exclusive(name, pid):
            return function(name, pid, *args, **kwargs)
    wrapper.__name__ = function.__name__
    return wrapper


def settled(data):
    if any(r['state'] == 'integrating' for r in data['incs'].values()):
        raise GateError('Un incremento è in integrazione: eseguire advance prima di modificare il piano o decidere')


def plan_code(data, new_plan):
    """Approval code of a plan change: bound to this product, this version and the plan being replaced."""
    return core.digest(canonical({'project': data['project'], 'pid': data['run_id'], 'version': data['version'],
                                  'old': core.digest(canonical(data['plan'])), 'new': new_plan}))[:12]


def check_integration(name, data):
    """The integration branch moves only through this module: anything else is refused, never merged."""
    tree = integration_tree(name, data)
    expected = data['integration']
    if safety.git(tree, 'rev-parse', '--abbrev-ref', 'HEAD').strip() != expected['branch']:
        raise GateError('Il worktree di integrazione non è sul ramo previsto')
    if head(tree) != expected['head']:
        raise GateError('Il ramo di integrazione è stato modificato fuori dal piano: nessun incremento avviato')
    if pd.modified(tree) or pd.untracked(tree):
        raise GateError('Il worktree di integrazione non è pulito')
    return tree


# ---- git ---------------------------------------------------------------

def worktrees_dir(name, repo):
    return Path(pd.worktrees_root(name, repo))


def head(tree):
    return safety.git(tree, 'rev-parse', 'HEAD').strip()


def is_ancestor(tree, old, new):
    return subprocess.run(['git', 'merge-base', '--is-ancestor', old, new], cwd=tree, capture_output=True).returncode == 0


def make_worktree(repo, path, branch, start, reuse_for=None):
    root = Path(repo).resolve()
    for entry in pd.worktree_entries(repo):
        if entry['branch'] == branch:
            if Path(entry['path']).resolve() == root:
                raise GateError('Il ramo è quello del checkout originale: nessuna worktree di lavoro su di esso')
            if Path(entry['path']).is_dir():
                return Path(entry['path'])  # already there (ours, Orca's or the owner's): never a second copy
    path = Path(path)
    if reuse_for and not path.exists():
        has_branch = subprocess.run(['git', 'rev-parse', '--verify', '-q', 'refs/heads/' + branch], cwd=repo,
                                    capture_output=True).returncode == 0
        reused = None if has_branch else pd.reuse_worktree(reuse_for, branch, start)
        if reused:
            return Path(reused['worktree'])  # an idle folder of ours takes the new branch: no new directory
    if path.exists():
        if safety.git(path, 'rev-parse', '--abbrev-ref', 'HEAD').strip() != branch:
            raise GateError('Worktree esistente su un altro ramo: ' + str(path))
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    if subprocess.run(['git', 'rev-parse', '--verify', '-q', 'refs/heads/' + branch], cwd=repo, capture_output=True).returncode == 0:
        safety.git(repo, 'worktree', 'add', '-q', '--force', str(path), branch)  # interrupted before the folder existed
    else:
        safety.git(repo, 'worktree', 'add', '-q', '-b', branch, str(path), start)
    return path


@contextlib.contextmanager
def disposable(name, repo, label, commit):
    """A throwaway detached worktree for one check, removed afterwards (never any other deletion)."""
    path = worktrees_dir(name, repo) / f'{label}.disposable'  # no increment id can produce a dot; a leftover stops the next check
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        raise GateError('Cartella di controllo già presente (interruzione precedente?): rimuoverla a mano ' + str(path))
    safety.git(repo, 'worktree', 'add', '-q', '--detach', str(path), commit)
    try:
        yield path, (path / safety.git(path, 'rev-parse', '--git-common-dir').strip()).resolve()
    finally:
        safety.git(repo, 'worktree', 'remove', '--force', str(path))


def integration_tree(name, data):
    tree = data['integration']['worktree']
    if not Path(tree).is_dir():
        raise GateError('Worktree di integrazione mancante: ' + tree)
    return tree


# ---- commands ----------------------------------------------------------

def new(name, plan_path):
    pd.verify_pin()
    project = pd.authorized(name, 'develop')
    pd.authorized(name, 'consult')
    plan = check_plan(pd.read(plan_path))
    for other in sorted(pd.core.confined(pd.home(), 'ops/runtime/' + name).glob('p-*/state.json')):
        if pd.read(other)['status'] != 'closed':
            raise GateError('Esiste già un prodotto attivo: ' + other.parent.name)
    base = safety.git(project['repo'], 'rev-parse', '--verify', plan['base'] + '^{commit}').strip()
    check_consult(name, plan)
    pid = pd.new_run_id(name, 'p')
    mandate = mandate_of(plan)
    with RunState(pd.home(), name, pid) as state:
        state.data.update(kind='product', status='awaiting_approval', created_at=pd.now(), version=1, plan=plan,
                          mandate=mandate, approved_commands=[], base_sha=base, integration=None, checks={}, log=[],
                          incs={i['id']: {'state': 'declared' if i['existing'] else 'pending', 'def': definition(i),
                                          'attempt': 0, 'runs': []} for i in plan['increments']})
        state.save()
    save_plan(name, pid, plan, 1)
    return {'product': pid, 'mandate': {k: mandate[k] for k in ('perimeter', 'budget')},
            'commands': mandate['commands'], 'increments': [
                {'id': i['id'], 'title': i['title'], 'criteria': i['criteria'], 'needs': i['needs'],
                 'gate': i['owner_gate'], 'existing': bool(i['existing'])} for i in plan['increments']],
            'confirm_code': approval_code(name, pid, plan)}


def check_consult(name, plan):
    if plan['plan']:
        ref = pd.run_dir(name, plan['plan']) / 'state.json'
        if not ref.is_file() or pd.read(ref).get('mode') != 'plan' or pd.read(ref)['status'] != 'completed':
            raise GateError('Il campo plan deve indicare una consultazione "plan" completata')


def approval_code(project, pid, plan):
    return core.digest(canonical({'project': project, 'pid': pid, 'plan': plan}))[:12]


def save_plan(name, pid, plan, version):
    core.save(pd.run_dir(name, pid) / 'plans' / f'{version:03}.json', plan)


@locked
def approve(name, pid, confirm):
    pd.verify_pin()
    pd.authorized(name, 'develop')
    data = load(name, pid)
    if data['status'] != 'awaiting_approval' or confirm != approval_code(name, pid, data['plan']):
        raise GateError('Approvazione rifiutata: stato o codice non validi')
    repo = pd.read(pd.project_dir(name) / 'project.json')['repo']
    branch = f'pd/{pid}/integration'
    existing = subprocess.run(['git', 'rev-parse', '--verify', '-q', 'refs/heads/' + branch], cwd=repo, capture_output=True, text=True)
    if existing.returncode == 0 and existing.stdout.strip() != data['base_sha']:
        raise GateError(f'Il ramo {branch} esiste già e non è sulla base del prodotto: avanzi di un altro stato o progetto')
    tree = make_worktree(repo, worktrees_dir(name, repo) / f'{pid}-integration', branch, data['base_sha'])

    def change(d):
        d.update(status='approved', approved_at=pd.now(), approved_commands=d['mandate']['commands'],
                 integration={'branch': branch, 'worktree': str(tree), 'base': d['base_sha'], 'head': d['base_sha']})
        note(d, 'mandato approvato dal proprietario')
    mutate(name, pid, change)
    return status(name, pid)


def finished(data):
    return {i for i, r in data['incs'].items() if r['state'] in FINISHED}


def is_critical(data, inc_id, run=None):
    """Critical work never proceeds on a provisional base and is never delivered unapproved: STRICT profile, a plan or owner
    mark, or a critical risk found in the actual change."""
    inc = plan_inc(data, inc_id)
    project_profile = pd.read(pd.project_dir(data['project']) / 'project.json').get('profile')
    named = [x for x in (project_profile, data['plan'].get('profile'), inc['profile']) if x]
    if inc['critical'] or (named and max(named, key=RIGOR.get) == 'STRICT'):
        return True
    verified = (run or {}).get('verified') or []
    return bool(verified and (verified[-1].get('risk') or {}).get('level') == 'critical')


def provisional_needs(data, inc_id):
    """Provisional increments among the needs of `inc_id`, directly or through other increments."""
    seen, stack, found = set(), list(plan_inc(data, inc_id)['needs']), []
    while stack:
        node = stack.pop()
        if node in seen:
            continue
        seen.add(node)
        if data['incs'][node]['state'] in PROVISIONAL:
            found.append(node)
        stack += plan_inc(data, node)['needs']
    return found


def promote_for_critical(name, pid, data):
    """A critical increment cannot start on unapproved work: the provisional work it needs gets its independent review (late,
    inside the budget) or, when that review's outcome is uncertain, waits for the owner. Never an automatic re-send."""
    plan = data['plan']['increments']
    for inc in plan:
        record = data['incs'][inc['id']]
        if record['state'] not in STARTABLE or not is_critical(data, inc['id']):
            continue
        for dep in provisional_needs(data, inc['id']):
            kind = data['incs'][dep].get('review')
            if kind == 'waived':
                mutate(name, pid, lambda d, dep=dep: d['incs'][dep].update(review='pending', late_review=True))
                note_changed = True
            elif kind == 'uncertain':
                needs_owner(name, pid, dep, f'{inc["id"]} (critico) dipende da lavoro la cui revisione ha avuto esito incerto: serve una tua decisione '
                            '(resolve --decision review autorizza una nuova revisione)')


def ready(data):
    """Increments whose needs are done (accepted, adopted, or provisional for non-critical successors), in priority order.
    graphlib is rebuilt from the saved plan."""
    plan = data['plan']['increments']
    sorter = graphlib.TopologicalSorter({i['id']: i['needs'] for i in plan if data['incs'][i['id']]['state'] != 'removed'})
    sorter.prepare()
    done, found = finished(data) | {i for i, r in data['incs'].items() if r['state'] in PROVISIONAL}, []
    while sorter.is_active():
        batch = sorter.get_ready()
        if not batch:
            break
        for node in batch:
            if node in done:
                sorter.done(node)
            elif data['incs'][node]['state'] in STARTABLE:
                found.append(node)
    order = {i['id']: n for n, i in enumerate(plan)}
    waiting_for_approval = [i for i in found if is_critical(data, i) and provisional_needs(data, i)]
    found = [i for i in found if i not in waiting_for_approval]
    return sorted(found, key=lambda i: (plan_inc(data, i)['priority'], order[i]))


@locked
def adopt(name, pid):
    """Pre-existing work is never trusted: it is adopted only when its declared evidence runs green now."""
    pd.verify_pin()
    project = pd.authorized(name, 'develop')
    data = load(name, pid)
    if data['status'] != 'approved':
        raise GateError('Prodotto non approvato')
    repo, results = project['repo'], {}
    for inc in data['plan']['increments']:
        record = data['incs'][inc['id']]
        if not inc['existing'] or record['state'] not in ('declared', 'unverified'):
            continue
        outcome = check_evidence(name, pid, data, repo, inc)
        results[inc['id']] = outcome

        def change(d, inc=inc, outcome=outcome):
            d['incs'][inc['id']].update(state='adopted' if outcome['green'] else 'unverified', reason=outcome['reason'],
                                        evidence=outcome)
            note(d, f'{inc["id"]}: ' + ('adottato con evidenze verdi' if outcome['green'] else 'non verificato: ' + outcome['reason']))
        mutate(name, pid, change)
    return {'adoption': results, 'status': status(name, pid)}


def check_evidence(name, pid, data, repo, inc):
    existing = inc['existing']
    if not existing['tests'] and not existing['ui']:
        return {'green': False, 'reason': 'nessuna evidenza eseguibile dichiarata (tests o ui)'}
    try:
        commit = safety.git(repo, 'rev-parse', '--verify', existing['commit'] + '^{commit}').strip()
    except GateError:
        return {'green': False, 'reason': 'commit dichiarato inesistente'}
    if not is_ancestor(repo, commit, data['base_sha']):
        return {'green': False, 'reason': 'il commit dichiarato non è nella storia della base del prodotto'}
    folder = pd.run_dir(name, pid) / 'adopt' / inc['id']
    folder.mkdir(parents=True, exist_ok=True)
    with disposable(name, repo, f'{pid}-evidence-{inc["id"]}', data['base_sha']) as (path, git_dir):  # evidence must hold on the base
        ran = []
        for index, argv in enumerate(existing['tests']):
            result = safety.run_command(argv, path, git_dir, pd.home(), folder / f'{index:02}.log')
            ran.append({'command': argv, 'exit_code': result['exit_code']})
        ui = pd.check_interface(existing['ui'], path, git_dir, folder) if existing['ui'] else None
    green = not any(r['exit_code'] for r in ran) and (ui is None or ui['passed'])
    return {'green': green, 'commit': commit, 'evaluated_on': data['base_sha'], 'tests': ran, 'ui_passed': None if ui is None else ui['passed'],
            'reason': 'evidenze verdi' if green else 'evidenze rosse'}


def start(name, pid, inc_id):
    """Create the worktree, the SPEC and the approved M run of one increment, recoverable at every point."""
    data = load(name, pid)
    inc, record = plan_inc(data, inc_id), data['incs'][inc_id]
    repo = pd.read(pd.project_dir(name) / 'project.json')['repo']
    attempt = record['attempt'] + 1
    base = head(check_integration(name, data))
    if not set(map(tuple, inc['tests'] + inc['setup'])) <= set(map(tuple, data['approved_commands'])):
        raise GateError(f'{inc_id}: comandi non compresi nel mandato approvato')
    spec = spec_for(data, inc, base)
    marker = spec['request'].split(' ', 1)[0]
    mutate(name, pid, lambda d: d['incs'][inc_id].update(creating={'marker': marker, 'at': pd.now()}))

    def abandon(why):
        # Nothing here is reused or approved: the attempt number moves on, the old run and branch stay as history.
        mutate(name, pid, lambda d: (d['incs'][inc_id].update(attempt=attempt, creating=None), note(d, f'{inc_id}: {why}')))
        return start(name, pid, inc_id)

    run = None
    for path in sorted(pd.core.confined(pd.home(), 'ops/runtime/' + name).glob('r-*/spec.json')):
        if pd.read(path)['request'].startswith(marker + ' '):
            if pd.read(path) != spec:
                return abandon(f'run {path.parent.name} con SPEC diversa dal piano, abbandonata')
            run = path.parent.name  # created before an interruption: never duplicated
    branch = f'pd/{pid}/{inc_id}-{attempt}'
    tree = make_worktree(repo, worktrees_dir(name, repo) / f'{pid}-{inc_id}-{attempt}', branch, base, reuse_for=name)
    if run is None and head(tree) != base:
        return abandon(f'worktree {tree} non sulla base attuale, abbandonato')
    if run is None:
        folder = pd.run_dir(name, pid) / 'specs'
        folder.mkdir(parents=True, exist_ok=True)
        core.save(folder / f'{inc_id}-{attempt}.json', spec)
        run = pd.new_dev(name, folder / f'{inc_id}-{attempt}.json')['run']
    try:
        brief = workers.write_brief(pd.run_dir(name, pid) / 'briefs', project=name, product=pid, increment=inc_id, title=inc['title'],
                                    request=inc['request'], criteria=inc['criteria'], owns=inc['owns'], contract=inc['contract'],
                                    base=base, tests=spec['tests'], version=data['version'], name=f'{inc_id}-{attempt}')
    except ValueError as error:
        raise GateError('Brief del worker rifiutato: ' + str(error)) from error
    state = pd.read(pd.run_dir(name, run) / 'state.json')
    if state.get('kind') != 'develop':
        return abandon(f'run {run} creata a metà (stato {state.get("status")}), abbandonata')
    if state['status'] == 'awaiting_approval':
        pd.approve(name, run, core.sha(pd.run_dir(name, run) / 'spec.json')[:12])

    def change(d):
        d['incs'][inc_id].update(state='implementing', attempt=attempt, branch=branch, worktree=str(tree), base=base,
                                 run=run, def_start=definition(inc))
        d['incs'][inc_id]['runs'].append(run)
        d['incs'][inc_id]['brief'] = str(brief)
        d['incs'][inc_id].pop('worker', None)
        d['incs'][inc_id].pop('creating', None)
        d['incs'][inc_id].pop('reason', None)
        d['incs'][inc_id].pop('cleared_integrate', None)
        note(d, f'{inc_id}: run {run} avviata nel worktree {tree}')
    mutate(name, pid, change)
    return run


def needs_owner(name, pid, inc_id, reason, gate=None):
    """gate is 'start' or 'integrate' for an owner threshold of the plan; None for any other blocking reason."""
    mutate(name, pid, lambda d: (d['incs'][inc_id].update(state='needs_owner', reason=reason, waiting_on=gate),
                                 note(d, f'{inc_id}: serve il proprietario: {reason}')))
    return {'action': 'needs_owner', 'increment': inc_id, 'reason': reason}


def max_workers(data):
    configured = (data['plan'].get('parallel') or {}).get('max_workers') or policy.load_profiles()['parallel']['max_workers']
    return min(configured, data['mandate']['budget'].get('workers', configured))


def can_start(data, inc_id, active):
    """Parallel start needs room and disjoint declared file ownership; an increment without `owns` runs alone."""
    if len(active) >= max_workers(data):
        return False
    if not active:
        return True
    lists = [plan_inc(data, i)['owns'] for i in active] + [plan_inc(data, inc_id)['owns']]
    return all(lists) and workers.disjoint_all(lists)


def aggregate(actions):
    return actions[0] if len(actions) == 1 else {**actions[0], 'tasks': actions}


@locked
def advance(name, pid):
    """Do every deterministic step; stop only when Claude must write code or the owner must decide. Independent increments with
    disjoint file ownership are started together (up to max_workers); integration is always serialized."""
    pd.verify_pin()
    pd.authorized(name, 'develop')
    tried, promoted = set(), False
    eligible = {i for i, r in load(name, pid)['incs'].items() if r['state'] in PROVISIONAL and r.get('review') == 'pending'}
    for _ in range(300):
        data = load(name, pid)
        if data['status'] != 'approved':
            raise GateError('Prodotto non approvato')
        active = [i for i, r in data['incs'].items() if r['state'] in ('implementing', 'integrating')]
        actions, moved = [], False
        for inc_id in active:
            outcome = drive(name, pid, inc_id)
            if outcome is None:
                moved = True
                break
            actions.append(outcome)
        if moved:
            continue
        blocked_on_integration = any(r['state'] == 'needs_owner' and r.get('waiting_on') == 'integrate' for r in data['incs'].values())
        stopped, started = None, False
        if not blocked_on_integration:
            running = [i for i in active if data['incs'][i]['state'] == 'implementing']
            for inc_id in ready(data):
                inc = plan_inc(data, inc_id)
                gate = inc['owner_gate']
                if (inc['setup_network'] or (gate and gate['when'] == 'start')) and not data['incs'][inc_id].get('cleared_start'):
                    needs_owner(name, pid, inc_id, ' / '.join(x for x in (gate['reason'] if gate and gate['when'] == 'start' else None,
                                                                           'setup con rete: serve il tuo consenso' if inc['setup_network'] else None) if x), 'start')
                    continue
                if not can_start(data, inc_id, running):
                    continue
                figures = budget(name, data)
                limit = over_budget(figures)
                if (not data['incs'][inc_id]['runs'] and figures['started'] >= figures['increments']) or figures['available'] < pd.MAX_REVIEW_CALLS or limit:
                    stopped = {'action': 'needs_owner', 'reason': (limit or 'budget del prodotto esaurito') + ' ' + ALTERNATIVES, 'budget': figures}
                    break
                start(name, pid, inc_id)
                started = True
                break
        if started:
            continue
        if not promoted:
            promoted = True
            before_promotion = {i: r.get('review') for i, r in data['incs'].items()}
            promote_for_critical(name, pid, data)
            after = load(name, pid)
            if {i: r.get('review') for i, r in after['incs'].items()} != before_promotion:
                eligible |= {i for i, r in after['incs'].items() if r['state'] in PROVISIONAL and r.get('review') == 'pending'}
                continue
        pending = [i for i, r in data['incs'].items() if r['state'] in PROVISIONAL and r.get('review') == 'pending' and i not in tried and i in eligible]
        if pending and not over_budget(budget(name, data)):
            tried.add(pending[0])  # one late attempt per call: a persistent quota pause must not loop
            mutate(name, pid, lambda d: d['incs'][pending[0]].update(state='implementing', review=None))
            continue
        if actions:
            return aggregate(actions)
        if stopped:
            return stopped
        return summary(name, pid)
    raise GateError('Troppi passi in una sola chiamata')


def logs_of(record):
    return [r['log'] for r in record['results'] if r['exit_code']]


def uncertain_text():
    return 'chiamata AI con esito incerto: nessun reinvio automatico, decidi tu'


def drive(name, pid, inc_id):
    """One step of an increment. None means: keep going; a dict is what the caller must act on."""
    data = load(name, pid)
    record = data['incs'][inc_id]
    run = pd.read(pd.run_dir(name, record['run']) / 'state.json')
    spec = pd.read(pd.run_dir(name, record['run']) / 'spec.json')
    tree, status_ = record['worktree'], run['status']
    critical = is_critical(data, inc_id, run)
    if record['state'] == 'integrating':
        return integrate(name, pid, inc_id, run['verified'][-1]['head'], record.get('integrating_as'))
    if status_ == 'rate_limited':
        try:
            pd.resume(name, record['run'])
        except RateLimitError:
            return {'action': 'paused_quota', 'increment': inc_id, 'run': record['run']}
        return None
    if status_ == 'stopped_uncertain':
        if not critical and run.get('verified'):
            return integrate(name, pid, inc_id, run['verified'][-1]['head'], 'uncertain')  # never asked again; delivery needs the owner
        return needs_owner(name, pid, inc_id, uncertain_text())
    if status_ in ('delivered_not_approved', 'owner_rejected'):
        return needs_owner(name, pid, inc_id, run.get('reason') or 'consegna non approvata dopo i limiti di correzione')
    if status_ in ('completed', 'completed_with_notes'):
        return integrate(name, pid, inc_id, run['verified'][-1]['head'])
    if status_ == 'locally_verified' and not record.get('late_review'):
        return integrate(name, pid, inc_id, run['verified'][-1]['head'], 'waived')
    if status_ not in ('approved', 'tests_failed', 'changes_requested', 'verified', 'locally_verified'):
        return needs_owner(name, pid, inc_id, f'run in uno stato imprevisto ({status_}): serve una decisione')
    if status_ in ('verified', 'locally_verified'):
        reason = over_budget(budget(name, data))
        if reason:
            if not critical:
                return integrate(name, pid, inc_id, run['verified'][-1]['head'], 'pending')
            return {'action': 'needs_owner', 'reason': reason + ' ' + ALTERNATIVES}
        try:
            pd.review(name, record['run'], tree, via_product=True)
        except RateLimitError:
            if not critical:  # the call never left: develop on, review later
                return integrate(name, pid, inc_id, run['verified'][-1]['head'], 'pending')
            return {'action': 'paused_quota', 'increment': inc_id, 'run': record['run']}
        except (CallTimeout, RuntimeError, ValueError, OSError) as error:
            after = pd.read(pd.run_dir(name, record['run']) / 'state.json')
            if after['status'] == 'stopped_uncertain':
                if not critical:
                    return integrate(name, pid, inc_id, run['verified'][-1]['head'], 'uncertain')
                return needs_owner(name, pid, inc_id, uncertain_text())
            if after['status'] in ('delivered_not_approved',):
                return None
            if isinstance(error, GateError) and 'concorrente' not in str(error):
                return needs_owner(name, pid, inc_id, 'review non eseguibile: ' + str(error)[:300])
            return {'action': 'retry_later', 'increment': inc_id, 'error': str(error)[:300]}
        after = pd.read(pd.run_dir(name, record['run']) / 'state.json')
        if after['status'] == 'changes_requested':
            return {'action': 'fix', 'increment': inc_id, 'worktree': tree, 'corrections': after['corrections'],
                    'findings': after['last_review']['findings']}
        return None
    # approved / tests_failed / changes_requested: a worker or Claude writes, the script measures
    try:
        current = head(tree)
        helper = record.get('worker')
        if helper and helper.get('state') == 'starting':
            return needs_owner(name, pid, inc_id, 'avvio del worker interrotto: esito sconosciuto, nessuna riassegnazione automatica')
        if helper:
            seen = workers.status(helper)
            if seen['state'] == 'running':
                return {'action': 'waiting_worker', 'increment': inc_id, 'worker': seen}
            dirty = bool(pd.modified(tree) or pd.untracked(tree))
            if seen['state'] in ('failed', 'gone_unknown') or (seen['state'] == 'finished_ok' and current == spec['base'] and not dirty):
                return needs_owner(name, pid, inc_id, f'worker terminato con esito {seen["state"]}'
                                   + (' senza commit' if seen['state'] == 'finished_ok' else '') + ': nessuna riassegnazione automatica')
        if helper and seen['state'] == 'finished_ok' and dirty:
            return commit_worker_changes(name, pid, inc_id, tree, plan_inc(data, inc_id)['owns'])  # the worker never runs git itself
        if run['baseline'] is None:
            if current != spec['base']:
                raise GateError('Il worktree non è sul commit di base: baseline impossibile')
            pd.verify(name, record['run'], tree)
            return None
        if current == spec['base']:
            return {'action': 'implement', 'increment': inc_id, 'worktree': tree, 'run': record['run'],
                    'title': plan_inc(data, inc_id)['title'], 'criteria': spec['criteria'], 'brief': record.get('brief'),
                    'owns': plan_inc(data, inc_id)['owns'], 'contract': plan_inc(data, inc_id)['contract'],
                    'profile': run.get('profile')}
        owns = plan_inc(data, inc_id)['owns']
        if owns:
            outside = workers.within_owns(list(filter(None, git_names(tree, spec['base'], current))), owns)
            if outside:
                return needs_owner(name, pid, inc_id, 'modifiche fuori dalla proprietà dichiarata: ' + ', '.join(outside[:5]))
        if run['verified'] and run['verified'][-1]['head'] == current:
            return {'action': 'fix', 'increment': inc_id, 'worktree': tree, 'corrections': run['corrections'],
                    'failed_logs': logs_of(run['verified'][-1]), 'findings': (run.get('last_review') or {}).get('findings', [])}
        pd.verify(name, record['run'], tree)
    except GateError as error:
        if 'non pulito' in str(error):
            return {'action': 'commit_needed', 'increment': inc_id, 'worktree': tree, 'detail': str(error)}
        raise
    return None


def git_names(tree, base, current):
    return safety.git(tree, 'diff', '--name-only', '--no-renames', '-z', base, current).split('\0')


def commit_worker_changes(name, pid, inc_id, tree, owns):
    """The engine, not the worker, commits what a finished worker left: only inside the declared ownership."""
    lines = safety.git(tree, '--no-optional-locks', 'status', '--porcelain', '--untracked-files=all', '-z').split('\0')
    paths = [line[3:] for line in lines if len(line) > 3]
    outside = workers.within_owns(paths, owns) if owns else paths
    if outside:
        return needs_owner(name, pid, inc_id, 'il worker ha lasciato modifiche fuori dalla proprietà dichiarata: ' + ', '.join(outside[:5]))
    safety.git(tree, 'add', '-A')
    safety.git(tree, '-c', 'user.name=ProductDev', '-c', 'user.email=productdev@localhost', 'commit', '-q', '-m',
               f'{inc_id}: lavoro del worker (commit del motore)')
    return None


def already_replayed(tree, record, commit):
    """True only when this engine recorded the replay of exactly this commit and the integration head is exactly its result.
    A commit message is never trusted: nothing a worker writes can make the engine believe work was integrated."""
    intent = record.get('replaying')
    return bool(intent) and intent['commit'] == commit and head(tree) == intent['combined']


def replay(name, pid, inc_id, commit, record, tree):
    """Integrate a branch that did not start from the current integration head: cherry-pick its own commits onto a throwaway
    worktree at that head, re-run the increment's tests there, and only then fast-forward the integration branch. The worker
    branch is never rewritten; each integrated commit records the original (cherry-pick -x)."""
    repo = pd.read(pd.project_dir(name) / 'project.json')['repo']
    if already_replayed(tree, record, commit):
        return None  # applied before an interruption: never applied twice
    # only the commits whose change is not already in the integration head (a late correction sits on top of integrated work)
    commits = safety.git(tree, 'rev-list', '--reverse', '--right-only', '--cherry-pick', f'{head(tree)}...{commit}').split()
    if not commits:
        return None
    spec = pd.read(pd.run_dir(name, record['run']) / 'spec.json')
    with disposable(name, repo, f'{pid}-replay-{inc_id}', head(tree)) as (work, git_dir):
        try:
            safety.git(work, '-c', 'user.name=ProductDev', '-c', 'user.email=productdev@localhost', 'cherry-pick', '-x', *commits)
        except GateError as error:
            subprocess.run(['git', 'cherry-pick', '--abort'], cwd=work, capture_output=True)
            return needs_owner(name, pid, inc_id, 'conflitto tra rami paralleli (integrazione sospesa): ' + str(error)[:200])
        folder = pd.run_dir(name, pid) / 'replay' / inc_id
        folder.mkdir(parents=True, exist_ok=True)
        for index, argv in enumerate(spec['tests']):  # the evidence of the combined tree, not of the old base
            result = safety.run_command(argv, work, git_dir, pd.home(), folder / f'{index:02}.log')
            if result['exit_code']:
                return needs_owner(name, pid, inc_id, f'regressione dopo l\'integrazione con i rami paralleli: {" ".join(argv)[:120]}')
        combined = head(work)
    mutate(name, pid, lambda d: d['incs'][inc_id].update(replaying={'commit': commit, 'combined': combined}))  # intent before the move
    safety.git(tree, 'merge', '--ff-only', combined)
    mutate(name, pid, lambda d: d['incs'][inc_id].update(replayed={'from': commit, 'to': combined, 'commits': len(commits)}))
    return None


def integrate(name, pid, inc_id, commit, provisional=None):
    """Bring the increment's commit into the integration branch: fast-forward when it descends from the head, otherwise replay.
    Safe to repeat. `provisional` ('waived', 'pending', 'uncertain') marks work integrated without an independent approval."""
    data = load(name, pid)
    inc, record = plan_inc(data, inc_id), data['incs'][inc_id]
    if record.get('def_start') and record['def_start'] != definition(inc):
        return needs_owner(name, pid, inc_id, 'il piano è cambiato durante la run: serve una run nuova (rerun)')
    gate = inc['owner_gate']
    if gate and gate['when'] == 'integrate' and not record.get('cleared_integrate'):
        run = pd.read(pd.run_dir(name, record['run']) / 'state.json')
        shots = (run['verified'][-1].get('ui') or {}).get('screenshots', [])
        out = needs_owner(name, pid, inc_id, gate['reason'], 'integrate')
        return {**out, 'review_these': shots, 'commit': commit}
    tree = integration_tree(name, data)
    if head(tree) not in (data['integration']['head'], commit) and not already_replayed(tree, record, commit) \
            or pd.modified(tree) or pd.untracked(tree):
        raise GateError('Il ramo di integrazione è stato modificato fuori dal piano')
    mutate(name, pid, lambda d: d['incs'][inc_id].update(state='integrating', accepted_head=commit, integrating_as=provisional))
    if not is_ancestor(tree, commit, head(tree)):
        if is_ancestor(tree, head(tree), commit):
            try:
                safety.git(tree, 'merge', '--ff-only', commit)
            except GateError as error:
                return needs_owner(name, pid, inc_id, 'integrazione non in avanzamento rapido: ' + str(error)[:200])
        else:
            outcome = replay(name, pid, inc_id, commit, record, tree)
            if outcome is not None:
                return outcome

    def change(d):
        d['incs'][inc_id].update(state='provisional' if provisional else 'accepted', accepted_by='mandato', integrated=head(tree),
                                 review=provisional or 'done', **{'def': definition(plan_inc(d, inc_id))})
        for key in ('cleared_integrate', 'cleared_start', 'integrating_as', 'replaying'):
            d['incs'][inc_id].pop(key, None)
        d['integration']['head'] = head(tree)
        note(d, f'{inc_id}: integrato' + (f' provvisoriamente (revisione: {provisional})' if provisional else '')
             + f' in {d["integration"]["branch"]} a {head(tree)[:12]}')
    mutate(name, pid, change)
    return None


@locked
def resolve(name, pid, inc_id, decision, confirm=None):
    """Owner decisions on one increment: accept a gate, run it again from the integration head, or block it."""
    pd.verify_pin()
    data = load(name, pid)
    pd.authorized(name, 'develop')
    if data['status'] != 'approved':
        raise GateError('Prodotto non approvato o chiuso')
    settled(data)
    record = data['incs'].get(inc_id)
    if record is None or decision not in ('accept', 'rerun', 'block', 'review'):
        raise GateError('Incremento sconosciuto o decisione non valida (accept, rerun, block, review)')
    code = core.digest(f'{name}|{pid}|{data["version"]}|{inc_id}|{decision}|{record["attempt"]}|{record["state"]}|{record.get("waiting_on")}')[:10]
    if confirm is None:
        return {'increment': inc_id, 'state': record['state'], 'reason': record.get('reason'), 'decision': decision,
                'confirm_code': code}
    if confirm != code:
        raise GateError('Codice di conferma errato')

    if decision == 'review' and record.get('run'):
        with pd.open_run(name, record['run']) as run_state:  # the owner accepts the uncertainty of the earlier call and asks again
            if run_state.data['status'] == 'stopped_uncertain' and run_state.data.get('verified'):
                run_state.data['status'] = 'verified'
                run_state.data['owner_review_override'] = {'at': pd.now(), 'after': 'chiamata con esito incerto'}
                run_state.save()

    def change(d):
        r = d['incs'][inc_id]
        if decision == 'accept':
            if r['state'] != 'needs_owner' or r.get('waiting_on') not in ('start', 'integrate'):
                raise GateError('Solo un blocco dovuto a una soglia del proprietario si accetta')
            r['cleared_' + r['waiting_on']] = True
            r['state'] = 'pending' if r['waiting_on'] == 'start' else 'implementing'
        elif decision == 'review':
            if r['state'] not in PROVISIONAL + ('needs_owner',) or not r.get('run'):
                raise GateError('La revisione si autorizza per lavoro provvisorio o in attesa del proprietario')
            r.update(state='provisional', review='pending', late_review=True)  # the owner accepts the uncertainty of the earlier call
        elif decision == 'rerun':
            if r['state'] not in ('needs_owner', 'blocked', 'unverified'):
                raise GateError('Nuova run possibile solo da needs_owner, blocked o unverified')
            r['state'] = 'declared' if plan_inc(d, inc_id)['existing'] else 'pending'
            r.pop('cleared_start', None)
            r.pop('cleared_integrate', None)
        else:
            if r['state'] not in ('needs_owner', 'unverified', 'pending', 'stale', 'declared'):
                raise GateError('Si blocca solo un incremento non concluso (in attesa, da verificare o da rifare)')
            r['state'] = 'blocked'
        note(d, f'{inc_id}: decisione del proprietario {decision}')
    mutate(name, pid, change)
    return status(name, pid)


@locked
def revise(name, pid, plan_path, confirm=None):
    """Update the plan while it runs. Operational edits apply; anything the owner approved needs a code."""
    pd.verify_pin()
    data = load(name, pid)
    if data['status'] != 'approved':
        raise GateError('Il piano si modifica solo dopo l\'approvazione del mandato')
    settled(data)
    new_plan = check_plan(pd.read(plan_path))
    check_consult(name, new_plan)
    old_plan = data['plan']
    old = {i['id']: i for i in old_plan['increments']}
    fresh = {i['id']: i for i in new_plan['increments']}
    substantial = []
    limit, was = new_plan['mandate']['budget'], old_plan['mandate']['budget']
    if new_plan['mandate']['perimeter'] != old_plan['mandate']['perimeter']:
        substantial.append('perimetro modificato')
    if limit['gpt_calls'] > was['gpt_calls'] or limit['increments'] > was['increments']:
        substantial.append('budget aumentato')
    if limit['gpt_calls'] < used_calls(name, data):
        raise GateError('Budget inferiore alle chiamate già usate')
    if RIGOR[new_plan['profile']] < RIGOR[old_plan['profile']]:
        substantial.append('profilo di prodotto abbassato')
    if (new_plan['parallel'] or {}).get('max_workers', 0) > (old_plan['parallel'] or {}).get('max_workers', 1):
        substantial.append('più worker concorrenti')
    if any(k not in was and k in limit for k in BUDGET_OPTIONAL) or any(limit.get(k, 0) > was.get(k, 0) for k in BUDGET_OPTIONAL if k in was):
        substantial.append('limiti di budget aumentati o aggiunti')
    if new_plan['integration'] != old_plan['integration']:
        substantial.append('test o interfaccia di integrazione modificati')
    if new_plan['plan'] != old_plan['plan']:
        substantial.append('consultazione plan modificata')
    gated = {i['scope'] for i in old_plan['increments'] if i['owner_gate']}
    for inc_id, inc in fresh.items():
        if inc_id not in old and inc['scope'] in gated:
            substantial.append(f'{inc_id}: nuovo incremento in un ambito con soglie del proprietario')
        if inc_id not in old and inc['existing']:
            substantial.append(f'{inc_id}: nuovo incremento da adottare per evidenze (verrebbe accettato senza review)')
    extra = sorted(list(c) for c in argv_tuples(new_plan) - {tuple(c) for c in data['approved_commands']})
    if extra:
        substantial.append('comandi nuovi non approvati: ' + canonical(extra))
    for inc_id, inc in old.items():
        if inc_id not in fresh:
            if data['incs'][inc_id]['state'] != 'removed':
                substantial.append(f'{inc_id}: incremento approvato rimosso (anche un cambio di id lo elude)')
            continue
        other = fresh[inc_id]
        if any(inc[k] != other[k] for k in ACCEPTANCE):
            substantial.append(f'{inc_id}: criteri di accettazione, test o interfaccia modificati')
        if inc['owner_gate'] != other['owner_gate']:
            substantial.append(f'{inc_id}: soglia del proprietario modificata')
        if RIGOR[other['profile']] < RIGOR[inc['profile']] or (inc['critical'] and not other['critical']) or inc['owner_class'] != other['owner_class'] \
                or (inc['review_requested'] and not other['review_requested']):
            substantial.append(f'{inc_id}: profilo, criticità o richiesta di revisione abbassati')
        if inc['owns'] != other['owns'] and data['incs'][inc_id]['state'] != 'pending':
            substantial.append(f'{inc_id}: proprietà dei file modificata su lavoro già avviato')
        if set(inc['needs']) - set(other['needs']):
            substantial.append(f'{inc_id}: dipendenze ridotte')
        if inc['scope'] != other['scope']:
            substantial.append(f'{inc_id}: ambito modificato')
        if not inc['setup_network'] <= other['setup_network']:
            substantial.append(f'{inc_id}: consenso di rete modificato')
    code = plan_code(data, new_plan)
    if substantial and confirm != code:
        return {'applied': False, 'needs_owner': True, 'reasons': substantial, 'confirm_code': code}

    def change(d):
        d['version'] += 1
        d['plan'] = new_plan
        if substantial:
            d['mandate'] = mandate_of(new_plan)
            d['approved_commands'] = d['mandate']['commands']
            note(d, 'piano modificato con approvazione del proprietario: ' + '; '.join(substantial))
        else:
            d['mandate'] = {**d['mandate'], 'budget': limit}  # a smaller budget applies at once
        for inc_id in old:
            if inc_id not in fresh:
                d['incs'][inc_id]['state'] = 'removed'
        for inc in new_plan['increments']:
            if d['incs'].get(inc['id'], {}).get('state') == 'removed':  # an id that comes back starts over
                record = d['incs'][inc['id']]
                record.update(state='declared' if inc['existing'] else 'pending', waiting_on=None, run=None, reason=None)
                for key in ('cleared_start', 'cleared_integrate', 'creating', 'def_start', 'accepted_head'):
                    record.pop(key, None)
                record['def'] = definition(inc)
        for inc in new_plan['increments']:
            record = d['incs'].setdefault(inc['id'], {'state': 'declared' if inc['existing'] else 'pending',
                                                       'attempt': 0, 'runs': []})
            record['def'] = record.get('def') if inc['id'] in old else definition(inc)
            if inc['id'] in old and record['state'] != 'removed' and definition(inc) != record['def']:
                if record['state'] == 'needs_owner' and record.get('waiting_on') == 'integrate':
                    record['waiting_on'] = None  # a threshold on work judged against old criteria is void: only rerun
                invalidate(d, inc['id'], 'definizione modificata')
                record['def'] = definition(inc)
        changed = True
        while changed:  # to a fixed point: work that needs anything unfinished or invalid is invalid too, adopted work included
            changed = False
            for inc in new_plan['increments']:
                record = d['incs'][inc['id']]
                if record['state'] in FINISHED + PROVISIONAL + ('implementing',) and not set(inc['needs']) <= (
                        finished(d) | {i for i, r in d['incs'].items() if r['state'] in PROVISIONAL}):
                    invalidate(d, inc['id'], 'dipende da lavoro non concluso o invalidato')
                    changed = True
        note(d, f'piano aggiornato alla versione {d["version"]}')
    after = mutate(name, pid, change)
    save_plan(name, pid, new_plan, after['version'])
    return {'applied': True, 'version': after['version'], 'status': status(name, pid)}


def invalidate(data, inc_id, why):
    """Work that was accepted or running is invalid. What waits for the owner stays put: only resolve moves it."""
    record = data['incs'][inc_id]
    if record['state'] in ('pending', 'declared', 'needs_owner', 'blocked', 'unverified', 'removed'):
        return
    existing = plan_inc(data, inc_id)['existing']
    record.update(state='declared' if existing else 'stale', reason=why, accepted_head=None)
    record.pop('cleared_start', None)
    record.pop('cleared_integrate', None)
    note(data, f'{inc_id}: invalidato ({why}); il codice resta nel ramo di integrazione')


@locked
def integrate_all(name, pid):
    """Integration and regression over the integrated head, in a disposable detached worktree: the integration
    worktree itself is never touched by test leftovers."""
    pd.verify_pin()
    project = pd.authorized(name, 'develop')
    data = load(name, pid)
    if data['status'] != 'approved':
        raise GateError('Prodotto non approvato o chiuso')
    key = head(check_integration(name, data))
    folder = pd.run_dir(name, pid) / 'integration' / key[:12]
    folder.mkdir(parents=True, exist_ok=True)
    results, flows = [], []
    if data['plan']['integration']['ui']:
        flows.append(('integration', data['plan']['integration']['ui']))
    for inc in data['plan']['increments']:
        ui = inc['ui'] or (inc['existing'] or {}).get('ui')
        if ui and data['incs'][inc['id']]['state'] in FINISHED + PROVISIONAL:
            flows.append((inc['id'], ui))
    with disposable(name, project['repo'], f'{pid}-check', key) as (tree, git_dir):
        for index, argv in enumerate(data['plan']['integration']['tests']):
            result = safety.run_command(argv, tree, git_dir, pd.home(), folder / f'{index:02}.log')
            results.append({'check': 'test', 'command': argv, 'exit_code': result['exit_code']})
        for label, ui in flows:
            (folder / label).mkdir(parents=True, exist_ok=True)
            report = pd.check_interface(ui, str(tree), git_dir, folder / label)
            results.append({'check': 'ui', 'flow': label, 'passed': report['passed']})
    passed = not any(r.get('exit_code') or r.get('passed') is False for r in results)

    def change(d):
        d['checks'][key] = {'at': pd.now(), 'passed': passed, 'results': results, 'fingerprint': fingerprint(d)}
        note(d, f'integrazione e regressione su {key[:12]}: ' + ('superate' if passed else 'NON superate'))
    mutate(name, pid, change)
    return {'passed': passed, 'results': results, 'head': key}


def fingerprint(data):
    """What a passed integration check vouches for: the integration commands, the flows, and exactly the finished work."""
    plan = data['plan']
    finished_now = sorted(finished(data) | {i for i, r in data['incs'].items() if r['state'] in PROVISIONAL})
    return core.digest(canonical({'integration': plan['integration'], 'finished': finished_now,
                                  'defs': {i: data['incs'][i]['def'] for i in finished_now},
                                  'ui': {i['id']: i['ui'] or (i['existing'] or {}).get('ui') for i in plan['increments']
                                         if i['id'] in finished_now}}))


def report_path(pid):
    return f'docs/productdev/{pid}.md'


def deliver(name, pid, confirm=None, report=False, allow_provisional=False):
    """Owner-authorized landing of the integration branch in the original repository: local fast-forward only.
    --report first adds docs/productdev/<pid>.md to the integration branch (a documentation-only commit).
    Only checked work is delivered: integration and regression must have passed on exactly this head."""
    pd.verify_pin()
    project = pd.authorized(name, 'develop')
    with exclusive(name, pid):
        data = load(name, pid)
        if data['status'] != 'approved':
            raise GateError('Prodotto non approvato o chiuso')
        tree = integration_tree(name, data)
        data = recover_report(name, pid, data, tree)
        check_integration(name, data)
        open_ = [i for i, r in data['incs'].items() if r['state'] in ('stale', 'implementing', 'integrating', 'needs_owner', 'declared', 'unverified')
                 and not (r['state'] == 'needs_owner' and r.get('waiting_on') == 'start' and not r['runs'])]  # unstarted: nothing in the branch
        if open_:
            raise GateError('Lavoro non concluso o invalidato: ' + ', '.join(open_) + '. Nessuna consegna')
        provisional = sorted(i for i, r in data['incs'].items() if r['state'] in PROVISIONAL)
        critical = [i for i in provisional if is_critical(data, i, pd.read(pd.run_dir(name, data['incs'][i]['run']) / 'state.json'))]
        if critical:
            raise GateError('Componenti critici senza approvazione indipendente: ' + ', '.join(critical) + '. Nessuna consegna')
        if provisional and not allow_provisional:
            raise GateError('Componenti non critici integrati provvisoriamente, senza revisione indipendente: ' + ', '.join(
                f'{i} ({data["incs"][i].get("review")})' for i in provisional) + '. Con --allow-provisional e il codice del proprietario si consegnano dichiarando il livello di verifica')
        commit = head(tree)
        check = data['checks'].get(commit) or {}
        if not check.get('passed') or check.get('fingerprint', check.get('inherited_fingerprint')) != fingerprint(data):
            raise GateError('Eseguire product integrate con esito positivo su questa testa e su questo piano prima di consegnare')
        target, before = pd.land(project['repo'], commit)
        code = core.digest(f'{name}|{pid}|deliver|{commit}|{target}|{before}|{bool(report)}|{fingerprint(data)}|{",".join(provisional)}')[:10]
        if confirm is None:
            return {'product': pid, 'integration_head': commit, 'target_branch': target, 'from': before, 'report': bool(report),
                    'confirm_code': code, 'effect': 'fast-forward locale del checkout originale, nessun push'}
        if confirm != code:
            raise GateError('Codice di conferma errato')
        if report:
            text = report_text(name, pid)
            mutate(name, pid, lambda d: d['integration'].update(expect_report={'parent': commit, 'file': report_path(pid)}))
            target_file = Path(tree) / report_path(pid)
            target_file.parent.mkdir(parents=True, exist_ok=True)
            target_file.write_text(text)
            safety.git(tree, 'add', '--', report_path(pid))
            if safety.git(tree, 'diff', '--cached', '--name-only').strip():
                safety.git(tree, '-c', 'user.name=ProductDev', '-c', 'user.email=productdev@localhost', 'commit', '-q', '-m',
                           f'ProductDev: report del prodotto {pid}')
            data = recover_report(name, pid, load(name, pid), tree)
            commit = head(tree)
            if data['integration']['head'] != commit:
                raise GateError('Il ramo di integrazione è cambiato durante la consegna: nessuna consegna')
        safety.git(project['repo'], 'merge', '--ff-only', commit)
        mutate(name, pid, lambda d: (d['integration'].pop('expect_report', None),
                                     d.setdefault('delivered', []).append({'head': commit, 'branch': target, 'at': pd.now()}),
                                     note(d, f'consegnato a {target} ({commit[:12]}), nessun push')))
        return {'delivered': commit, 'branch': target}


def report_text(name, pid):
    summary(name, pid)
    return '\n'.join(line for line in (pd.run_dir(name, pid) / 'PRODUCT.md').read_text().splitlines()
                     if not line.startswith('Ramo di integrazione')) + '\n'  # a head hash would make it unstable


def recover_report(name, pid, data, tree):
    """The only head movement accepted outside advance: our own one-file documentation commit (or its leftovers)."""
    integration = data['integration']
    expected = integration.get('expect_report')
    if not expected:
        return data
    current = head(tree)
    file = expected['file']
    if current == integration['head']:
        # Interrupted between writing the report and committing it: the only leftover allowed is our own file.
        dirty = {line[3:] for line in safety.git(tree, '--no-optional-locks', 'status', '--porcelain', '--untracked-files=all').splitlines()}
        if dirty == {file}:
            if subprocess.run(['git', 'cat-file', '-e', f'HEAD:{file}'], cwd=tree, capture_output=True).returncode == 0:
                safety.git(tree, 'checkout', '-q', 'HEAD', '--', file)  # already committed: back to the committed text
            else:
                if subprocess.run(['git', 'ls-files', '--error-unmatch', '--', file], cwd=tree, capture_output=True).returncode == 0:
                    safety.git(tree, 'rm', '-q', '-f', '--cached', '--', file)  # staged by us, never committed
                (Path(tree) / file).unlink()
        elif dirty:
            return data
    elif (safety.git(tree, 'rev-parse', current + '^').strip() == expected['parent'] == integration['head']
          and safety.git(tree, 'diff', '--name-only', integration['head'], current).split() == [file]
          and safety.git(tree, 'show', f'{current}:{file}') == report_text(name, pid)):  # exactly what we would write
        def accept(d):
            d['integration']['head'] = current
            parent = d['checks'].get(expected['parent'], {'passed': False})
            d['checks'].setdefault(current, {**parent, 'inherited_from': expected['parent'],
                                             'inherited_fingerprint': parent.get('fingerprint')})
        return mutate(name, pid, accept)
    else:
        return data  # anything else is tampering: the usual refusal follows
    return data


def summary(name, pid):
    data = load(name, pid)
    states = {i: r['state'] for i, r in data['incs'].items()}
    waiting = {i: r.get('reason') for i, r in data['incs'].items() if r['state'] in ('needs_owner', 'blocked', 'unverified')}
    open_ = [i for i, s in states.items() if s in ('pending', 'stale', 'declared', 'implementing', 'integrating')]
    if not open_ and not waiting:
        action = 'done_with_provisional' if any(v in PROVISIONAL for v in states.values()) else 'done'
    elif waiting:
        action = 'waiting_owner'
    else:
        action = 'blocked_by_dependencies'
    out = {'action': action, 'states': states, 'waiting': waiting, 'budget': budget(name, data),
           'integration_head': head(integration_tree(name, data))}
    lines = [f'# Prodotto {data["plan"]["product"]} ({pid}), piano v{data["version"]}', '',
             f'Ramo di integrazione: `{data["integration"]["branch"]}` a {out["integration_head"][:12]} (locale, nessun push).',
             f'Budget: {out["budget"]["used"]}/{out["budget"]["gpt_calls"]} chiamate GPT.', '', '## Incrementi']
    lines += [f'- {i}: {s}' + (f' ({waiting[i]})' if waiting.get(i) else '') for i, s in states.items()]
    checks = list(data['checks'].values())
    lines += ['', '## Ultima integrazione', 'nessuna eseguita' if not checks else
              f'{checks[-1]["at"]}: ' + ('superata' if checks[-1]['passed'] else 'NON superata'),
              '', 'Merge in main, push, deploy e pubblicazione non eseguiti. Restano UX, hardware e rilascio al proprietario.', '']
    (pd.run_dir(name, pid) / 'PRODUCT.md').write_text('\n'.join(lines))
    out['provisional'] = {i: data['incs'][i].get('review') for i in states if states[i] in PROVISIONAL}
    return out


def status(name, pid):
    data = load(name, pid)
    out = {'product': pid, 'status': data['status'], 'version': data['version'], 'log': data.get('log', [])[-8:]}
    if data['status'] == 'approved':
        out.update(summary(name, pid), ready=ready(data), last_check=(list(data['checks'].values()) or [None])[-1])
    return out


@locked
def close_product(name, pid, confirm=None):
    """Only the owner closes a product (this frees the project for another one)."""
    pd.verify_pin()
    pd.authorized(name, 'develop')
    data = load(name, pid)
    code = core.digest(f'{name}|{pid}|close|{data["version"]}')[:10]
    if data['status'] not in ('approved', 'awaiting_approval'):
        raise GateError('Prodotto già chiuso')
    if confirm is None:
        return {'product': pid, 'confirm_code': code, 'status': data['status'], 'open': [i for i, r in data['incs'].items() if r['state'] not in FINISHED + ('removed',)]}
    if confirm != code:
        raise GateError('Codice di conferma errato')
    mutate(name, pid, lambda d: (d.update(status='closed'), note(d, 'prodotto chiuso dal proprietario')))
    return {'product': pid, 'status': 'closed'}


@locked
def worker(name, pid, inc_id, action, backend=None):
    """Optional headless worker for one increment, in its own worktree. backends: what exists here; start/status/stop/collect.
    The coordinator may equally work itself or use native subagents (nothing to start): `sequential` says so explicitly."""
    pd.verify_pin()
    pd.authorized(name, 'develop')
    data = load(name, pid)
    if action == 'backends':
        return workers.backends()
    record = data['incs'].get(inc_id)
    if record is None or record['state'] != 'implementing':
        raise GateError('Il worker serve a un incremento in sviluppo')
    folder = pd.run_dir(name, pid) / 'workers'
    folder.mkdir(exist_ok=True)
    if action == 'start':
        if record.get('worker'):
            raise GateError('Worker già avviato (o avvio interrotto) per questo incremento: nessuna riassegnazione automatica')
        if (backend or 'sequential') not in ('sequential', 'claude-cli'):
            raise GateError('Backend non ammesso per un incremento di prodotto: solo claude-cli (restrizioni di percorso) e sequential; '
                            'codex-cli legge l\'intero disco e non ha isolamento dimostrato')
        mutate(name, pid, lambda d: d['incs'][inc_id].update(worker={'state': 'starting', 'backend': backend or 'sequential'}))
        try:
            brief = folder / Path(record['brief']).name  # the adapter reads the brief from its own folder
            shutil.copyfile(record['brief'], brief)
            started = workers.start(backend or 'sequential', record['worktree'], brief, folder,
                                    supported_efforts=policy.supported_efforts())
        except ValueError as error:
            mutate(name, pid, lambda d: d['incs'][inc_id].pop('worker', None))
            raise GateError('Worker non avviato: ' + str(error)) from error
        mutate(name, pid, lambda d: (d['incs'][inc_id].update(worker=started), note(d, f'{inc_id}: worker {started["backend"]} avviato')))
        return started
    if not record.get('worker'):
        raise GateError('Nessun worker per questo incremento')
    if action == 'status':
        return workers.status(record['worker'])
    if action == 'stop':
        return workers.stop(record['worker'])
    if action == 'collect':
        return workers.collect(record['worker'])
    raise GateError('Azione worker: backends, start, status, stop, collect')
