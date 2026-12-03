"""Generic derived view of the engine's real data (profiles, runs, consultations, approved decisions).

Reads files only: no model, no network, no document contents, no credentials. Project names, priorities
and states come from the data, never from this code.
"""
import json

import profiles
import research
import runner
from gates import GateError

# Headings are matched literally, in Italian or English.
BINDING = ('## Decisioni architetturali', '## Decisioni di singoli progetti',
           '## Architectural decisions', '## Single-project decisions')
NOTE = 'Vista derivata, non governa i gate, non viene importata nelle regole.'


def clip(text, limit):
    text = ' '.join(str(text).split())
    return text if len(text) <= limit else text[:limit - 1] + '…'


def approved_decisions(root):
    """Binding sections of studio/DECISIONS.md (architectural and project decisions), copied as they are.

    History and proposals are excluded: they are not binding."""
    path = root / 'studio/DECISIONS.md'
    if not path.is_file():
        return '(nessun file di decisioni)'
    sections = ('## ' + s for s in path.read_text().split('\n## ')[1:])
    kept = [s.strip() for s in sections if s.startswith(BINDING)]
    return '\n\n'.join(kept) or '(nessuna decisione vincolante)'



def last_run(root, project, modular):
    """Latest run of the project as lines of text, from state files only (paths, never contents)."""
    if modular:
        found = sorted((root / 'projects' / project / 'runs').glob('*/modules.json'))
        if not found:
            return ['nessuna run']
        data = json.loads(found[-1].read_text())
        lines = [f"run {data['run_id']}: {data['status']}"]
        lines += [f"- modulo {m['module']}: {m['status']}; documento: {m.get('document') or '-'}; "
                  f"motivo: {m.get('reason') or '-'}" for m in data.get('modules', [])]
        return lines
    for path in reversed(sorted((root / 'ops/runtime' / project).glob('*/state.json'))):
        data = json.loads(path.read_text())
        if 'engine' in data and 'calls' in data:
            s = research.summary(data)
            return [f"run {s['run_id']}: {s['status']}; documento: {s['document'] or '-'}; motivo: {s['reason'] or '-'}"]
    return ['nessuna run']


def consultation(root, project):
    path = root / 'projects' / project / 'consult/consult.json'
    if not path.is_file():
        return ['nessuna consulenza']
    data = json.loads(path.read_text())
    lines = [f"contesto: {clip(data.get('context', '-'), 400)}"]
    lines += [f"- decisione approvata ({d.get('at', 'senza data')}): {clip(d.get('text', ''), 300)}"
              for d in data.get('decisions', [])]
    return lines


def card(root, project, loaded):
    p = loaded['profile']
    lines = [f"# {p['name']}", '', NOTE, '', f"Id: {project}", '', '## Richiesta originale', '', clip(p['request'], 400),
             '', '## Criteri', '']
    lines += [f"- {c['id']}: {clip(c['text'], 200)}" for c in p['criteria']]
    for title, body in (('Ultima run', last_run(root, project, 'modules' in p)),
                        ('Consulenze', consultation(root, project))):
        lines += ['', f'## {title}', ''] + [f'- {x}' if not x.startswith('- ') else x for x in body]
    return '\n'.join(lines) + '\n'


def export(root=None):
    """Write memory-export/PROGETTI.md and progetti/<id>.md (never the legacy files). Returns the paths."""
    root = root or runner.ROOT
    out = root / 'memory-export'
    (out / 'progetti').mkdir(parents=True, exist_ok=True)
    index, written = ['# Progetti', '', NOTE, '', '## Progetti', ''], []
    for path in sorted((root / 'projects').glob('*/profile.json')):
        project = path.parent.name
        try:
            loaded = profiles.load(root, project)
            target = out / 'progetti' / f'{project}.md'
            target.write_text(card(root, project, loaded))
            written.append(target)
            index.append(f"- {project}: {loaded['profile']['name']} (progetti/{project}.md)")
        except (GateError, OSError, ValueError, KeyError) as error:
            index.append(f'- {project}: INVALIDO, saltato ({clip(error, 200)})')
    index += ['', '## Decisioni approvate', '', approved_decisions(root), '']
    (out / 'PROGETTI.md').write_text('\n'.join(index))
    return [out / 'PROGETTI.md', *written]
