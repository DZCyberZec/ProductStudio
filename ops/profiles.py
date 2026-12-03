"""Project profiles: data, validated and confined to projects/<id>/. The engine holds no project names."""
import hashlib
import json

from acquisition import connectors
from gates import GateError, confined, known_project, mandate_hash, sha

SCHEMA = 'ops/schemas/project-profile.json'
# Ceilings, never targets. The default suits a simple request; wider research declares a larger budget.
DEFAULT_BUDGET = {'web_calls_research': 12, 'web_calls_correction': 6, 'web_calls_hard_per_call': 20,
                  'web_calls_total': 30, 'model_calls': 8, 'total_tokens': 1000000, 'gpt_calls': 4}


def validator(root):
    try:
        import jsonschema
    except ImportError as error:
        raise GateError('Serve il pacchetto jsonschema (pip install jsonschema)') from error
    return jsonschema.Draft202012Validator(json.loads((root / SCHEMA).read_text()))


def check(root, data):
    error = next(validator(root).iter_errors(data), None)
    if error is not None:
        raise GateError('Profilo non valido: ' + '/'.join(map(str, error.path)) + ' ' + error.message)
    if len({c['id'] for c in data['criteria']}) != len(data['criteria']):
        raise GateError('Profilo non valido: criteri duplicati')
    needs_gpt = data.get('verification', 'independent') != 'none'
    if needs_gpt and data['budget'].get('gpt_calls', 1) < 1:
        raise GateError('Profilo non valido: una ricerca con revisione indipendente richiede gpt_calls >= 1 '
                        '(per gpt_calls 0 dichiarare verification "none": risultato informativo non revisionato)')
    if data['budget'].get('gpt_calls', 1) < 1:  # no strategist either: every unit of work needs an agreed plan
        planned = all(m.get('work') for m in data['modules']) if 'modules' in data else bool(data.get('work'))
        if not planned:
            raise GateError('Profilo non valido: con gpt_calls 0 serve un piano concordato (work) per ogni unità di lavoro')
    if 'modules' in data:
        check_modules(data)


def module_budget(data, module):
    """Unset values are an even share of the project ceilings, so modules never add up to more."""
    count, total = len(data['modules']), data['budget']
    shared = ('web_calls_total', 'total_tokens')
    budget = {k: max(1, v // count) if k in shared else v for k, v in total.items()}
    budget.update(module.get('budget', {}))
    return budget


def check_budget(data):
    """New profiles only (profiles of runs already started keep loading): the global call budget must cover what every
    module needs at least once: its strategist call when no plan is agreed, the execution and the mandatory review."""
    total, modules = data['budget'], data.get('modules', [])
    review = 0 if data.get('verification') == 'none' else 1
    plans = [0 if m.get('work') or data.get('work') else 1 for m in modules]
    if (sum(plans) + review * len(modules) > total.get('gpt_calls', DEFAULT_BUDGET['gpt_calls'])
            or sum(1 + p + review for p in plans) > total.get('model_calls', DEFAULT_BUDGET['model_calls'])):
        raise GateError('Profilo non valido: il budget globale non basta per strategia, ricerca e revisione obbligatoria '
                        'di tutti i moduli')
    for m in modules:
        for key in ('gpt_calls', 'model_calls'):
            if m.get('budget', {}).get(key, 0) > total.get(key, DEFAULT_BUDGET[key]):
                raise GateError(f'Profilo non valido: il budget del modulo {m["id"]} supera il totale {key}')


def check_modules(data):
    modules = data['modules']
    if len({m['id'] for m in modules}) != len(modules):
        raise GateError('Profilo non valido: moduli duplicati')
    covered = [c for m in modules for c in m['criteria']]
    if sorted(covered) != sorted(c['id'] for c in data['criteria']):
        raise GateError('Profilo non valido: ogni criterio deve stare in un solo modulo')
    budgets = [module_budget(data, m) for m in modules]
    for key in ('web_calls_total', 'total_tokens'):
        if sum(b[key] for b in budgets) > data['budget'][key]:
            raise GateError('Profilo non valido: i budget dei moduli superano il totale ' + key)
    if any(b['total_tokens'] < 100000 for b in budgets):
        raise GateError('Profilo non valido: ogni modulo richiede almeno 100000 token di tetto')
    catalog = connectors.catalog()
    for module in modules:
        tasks = module.get('acquisitions', [])
        if len({t['id'] for t in tasks}) != len(tasks):
            raise GateError('Profilo non valido: acquisizioni duplicate nel modulo ' + module['id'])
        for task in tasks:
            if 'connector' in task:
                if task['connector'] not in catalog:
                    raise GateError('Profilo non valido: connettore sconosciuto ' + task['connector'])
                connectors.check_params(catalog[task['connector']], task['params'])
                for variant in task.get('variants', ()):
                    connectors.check_params(catalog[task['connector']], variant['params'])


def module_view(loaded, name):
    """The same agreed briefing reduced to one module: its criteria, budget and evidence plan."""
    data = loaded['profile']
    module = next((m for m in data.get('modules', []) if m['id'] == name), None)
    if module is None:
        raise GateError('Modulo sconosciuto: ' + str(name))
    view = dict(data, name=f'{data["name"]}, modulo {module["title"]}',
                criteria=[c for c in data['criteria'] if c['id'] in module['criteria']],
                budget=module_budget(data, module))
    return dict(loaded, profile=view, module=module)


def load(root, project):
    """The profile, its files and a code that changes when any of them changes."""
    if not known_project(root, project):
        raise GateError('Progetto sconosciuto')
    folder = 'projects/' + project + '/'
    path = confined(root, folder + 'profile.json')
    if not path.is_file():
        raise GateError('Profilo mancante: ' + folder + 'profile.json')
    try:
        data = json.loads(path.read_text())
    except ValueError as error:
        raise GateError('Profilo non valido: JSON illeggibile') from error
    check(root, data)
    if data['id'] != project:
        raise GateError('Profilo di un altro progetto')
    files = {folder + 'profile.json': sha(path)}
    texts = {}
    for name in [data['brief'], *data['context_files']]:
        item = confined(root, folder + name)
        if not item.is_file():
            raise GateError('File del profilo mancante: ' + folder + name)
        files[folder + name] = sha(item)
        texts[name] = item.read_text()
    return {'profile': data, 'files': files, 'texts': texts, 'code': mandate_hash(files)[:12]}


def create(root, project, spec):
    """Write a new isolated project from a briefing agreed with the owner."""
    if not isinstance(spec, dict) or set(spec) - {'name', 'request', 'criteria', 'brief_text', 'budget', 'modules',
                                                 'verification', 'work', 'synthesis'}:
        raise GateError('Briefing non valido: ammessi name, request, criteria, brief_text, budget, modules, verification, work, synthesis')
    criteria = [{'id': f'C{n}', 'text': text} for n, text in enumerate(spec.get('criteria', []), 1)]
    brief = spec.get('brief_text')
    if not isinstance(brief, str) or not brief.strip():
        raise GateError('Briefing non valido: brief_text mancante')
    data = {'profile_version': 1, 'id': project, 'name': spec.get('name'), 'workflow': 'research',
            'brief': 'BRIEF.md', 'request': spec.get('request'), 'criteria': criteria, 'context_files': [],
            'authorizations': {'web_research': True, 'paid_api': False, 'extra_spend_usd': 0,
                               'external_contact': False, 'publication': False, 'development': False,
                               'outside_workspace': False},
            'budget': dict(DEFAULT_BUDGET, **spec.get('budget', {}))}
    if 'modules' in spec:
        data['modules'] = spec['modules']
    data.update({k: spec[k] for k in ('verification', 'work', 'synthesis') if k in spec})
    check(root, data)
    check_budget(data)
    folder = confined(root, 'projects/' + project)
    if (folder / 'profile.json').exists() or (folder / 'BRIEF.md').exists():
        raise GateError('Progetto già presente: nessuna sovrascrittura')
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'BRIEF.md').write_text(brief.rstrip('\n') + '\n')
    (folder / 'profile.json').write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')
    return load(root, project)


def fingerprint(text):
    return hashlib.sha256(text.encode()).hexdigest()
