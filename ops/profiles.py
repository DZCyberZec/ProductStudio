"""Project profiles: data, validated and confined to projects/<id>/. The engine holds no project names."""
import hashlib
import json

from gates import GateError, confined, known_project, mandate_hash, sha

SCHEMA = 'ops/schemas/project-profile.json'
# Ceilings, never targets. The default suits a simple request; wider research declares a larger budget.
DEFAULT_BUDGET = {'web_calls_research': 12, 'web_calls_correction': 6, 'web_calls_hard_per_call': 20,
                  'web_calls_total': 30, 'model_calls': 8, 'total_tokens': 1000000}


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
    if not isinstance(spec, dict) or set(spec) - {'name', 'request', 'criteria', 'brief_text', 'budget'}:
        raise GateError('Briefing non valido: ammessi name, request, criteria, brief_text, budget')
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
    check(root, data)
    folder = confined(root, 'projects/' + project)
    if (folder / 'profile.json').exists() or (folder / 'BRIEF.md').exists():
        raise GateError('Progetto già presente: nessuna sovrascrittura')
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'BRIEF.md').write_text(brief.rstrip('\n') + '\n')
    (folder / 'profile.json').write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')
    return load(root, project)


def fingerprint(text):
    return hashlib.sha256(text.encode()).hexdigest()
