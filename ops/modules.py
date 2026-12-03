"""Modular research: each module is one run of the unchanged workflow, executed one at a time.

A failure stays inside its module and corrections touch only that module. Quota pauses and
integrity violations stop everything, as they would in a single run.
"""
import json

import profiles
import research
import runner
from bridge import RateLimitError, save
from gates import GateError, confined

APPROVED = ('completed', 'completed_with_notes')
UNREVIEWED = ('delivered_unreviewed',)  # informative result of a quick research: never counted as approved
WAITING = ('awaiting_review', 'awaiting_strategy')  # the independent GPT consultation is pending: not approved


def state_of(project, run_id):
    path = confined(runner.ROOT, f'ops/runtime/{project}/{run_id}/state.json')
    return json.loads(path.read_text()) if path.is_file() else None


def synthesis(data, results):
    """The base of the final strategic synthesis, built by code with no model call: every module sorted by how far its
    result can be trusted. Cross-module conclusions are written from this base by Claude, in the same classes; when the
    synthesis is part of an independent review that review is not repeated."""
    groups = (('Dati verificati (modulo approvato dalla revisione indipendente)', APPROVED),
              ('Risultati informativi NON revisionati', UNREVIEWED + ('review_pending', 'awaiting_review')),
              ('Lacune: moduli in attesa di strategia, fermati per budget o quota, o falliti',
               ('awaiting_strategy', 'budget_exhausted', 'rate_limited', 'module_failed', 'stopped_uncertain')),
              ('Non approvati dopo le correzioni (rilievi nel documento del modulo)', ('delivered_not_approved',)))
    lines = [f'# {data["name"]}: base per la sintesi strategica', '',
             'Generata dal codice, senza modelli. Le ipotesi e le conclusioni fra moduli vanno dichiarate come tali e '
             'non sono verificate dal motore.', '']
    for title, statuses in groups:
        found = [r for r in results if r['status'] in statuses]
        lines += [f'## {title}', *([f'- {r["module"]} ({r["status"]}): criteri {", ".join(r["criteria"])}; '
                                   f'documento `{r.get("document") or r.get("preliminary") or "nessuno"}`'
                                   + (f'; {r["reason"]}' if r.get('reason') else '') for r in found] or ['- nessuno']), '']
    return '\n'.join(lines)


def report(project, run_id, data, results):
    folder = confined(runner.ROOT, f'projects/{project}/runs/{run_id}')
    folder.mkdir(parents=True, exist_ok=True)
    approved = [r for r in results if r['status'] in APPROVED]
    complete = len(approved) == len(data['modules'])
    waiting = [r for r in results if r['status'] in WAITING]
    unreviewed = [r for r in results if r['status'] in UNREVIEWED]
    status = 'completed' if complete else 'awaiting_review' if waiting else \
        'delivered_unreviewed' if results and len(unreviewed) == len(results) == len(data['modules']) else \
        'budget_exhausted' if any(r['status'] == 'budget_exhausted' for r in results) else 'delivered_not_approved'
    lines = [f'# {data["name"]}: ricerca modulare', '',
             f'Moduli approvati: {len(approved)} su {len(data["modules"])}.',
             '' if complete else '**La ricerca nel suo insieme NON è approvata.** Valgono solo i moduli approvati, '
             'ciascuno limitatamente ai propri criteri.', '']
    if unreviewed:
        lines += ['**Risultati INFORMATIVI non revisionati:** nessuna revisione indipendente richiesta o eseguita per i moduli '
                  f'{", ".join(r["module"] for r in unreviewed)}. Fonti verificate dal motore, conclusioni non validate.', '']
    if any(r['status'] == 'budget_exhausted' for r in results):
        lines += ['**Budget interno esaurito:** il lavoro completato è conservato. Per proseguire: '
                  '`productlab.py extend <progetto> <run> --reason "..."`, poi `resume` (solo i moduli pendenti).', '']
    if waiting:
        lines += ['**Risultati preliminari NON REVISIONATI:** la revisione indipendente (GPT) è in attesa. Il lavoro è '
                  'conservato e si riprende con `resume`, solo per i moduli in attesa; nessun modulo è stato approvato '
                  'da chi lo ha scritto.', '']
    for item in results:
        lines += [f'## {item["module"]}: {item["status"].upper()}',
                  f'Criteri: {", ".join(item["criteria"])}. Chiamate: {item.get("calls", 0)}. '
                  f'Token registrati: {item.get("tokens", 0)} (misurati {item.get("tokens_measured", 0)}; '
                  f'chiamate con consumo non disponibile: {item.get("calls_unmeasured", 0)}). Chiamate GPT: {item.get("gpt_calls", 0)}.',
                  f'Documento: `{item["document"]}`.' if item.get('document') else 'Nessun documento prodotto.',
                  f'Motivo: {item["reason"]}' if item.get('reason') else '',
                  f'Risultato preliminare, non revisionato: `{item["preliminary"]}`.' if item.get('preliminary') else '', '']
    (folder / 'MODULES.md').write_text('\n'.join(lines))
    if data.get('synthesis'):
        (folder / 'SYNTHESIS.md').write_text(synthesis(data, results))
    result = {'status': status, 'project': project, 'run_id': run_id, 'modules': results,
              'tokens': sum(r.get('tokens', 0) for r in results),
              'calls': sum(r.get('calls', 0) for r in results),
              **{k: sum(r.get(k, 0) for r in results) for k in ('calls_unmeasured', 'tokens_measured', 'gpt_calls')},
              'document': (folder / 'MODULES.md').relative_to(runner.ROOT).as_posix()}
    save(folder / 'modules.json', result)
    return result


def run(project, run_id, code=None, resume=False):
    loaded = profiles.load(runner.ROOT, project)
    data = loaded['profile']
    if 'modules' not in data:
        raise GateError('Il progetto non definisce moduli')
    states = [s for s in (state_of(project, f'{run_id}.{m["id"]}') for m in data['modules']) if s and 'engine' in s]
    # Modules not started yet must run under the briefing the owner already confirmed.
    if any(s['inputs'].get(n) != h for s in states for n, h in loaded['files'].items()):
        raise GateError('Profilo cambiato dopo l’avvio: nessun modulo riparte con un briefing diverso')
    if not states and code != loaded['code']:
        raise GateError('Codice di conferma del profilo diverso: mostra di nuovo il briefing prima di avviare')
    results, gpt_down = [], False
    for module in data['modules']:
        name = f'{run_id}.{module["id"]}'
        entry = {'module': module['id'], 'criteria': module['criteria']}
        if gpt_down and not module.get('work'):  # without an agreed plan this module would need GPT first
            results.append(dict(entry, status='awaiting_strategy', reason='GPT non disponibile: strategia in attesa. Claude può preparare in chat un piano provvisorio non vincolante'))
            report(project, run_id, data, results)
            continue
        try:
            previous = state_of(project, name)
            started_here = bool(previous and 'engine' in previous)
            outcome = research.run(project, run_id, code=loaded['code'], resume=started_here,
                                   module=module['id'], review_allowed=not gpt_down)
            entry.update({k: outcome.get(k) for k in ('status', 'calls', 'tokens', 'corrections', 'reason', 'document',
                                                'calls_unmeasured', 'tokens_measured', 'gpt_calls')})
            if outcome['status'] == 'review_pending':
                entry.update(status='awaiting_review', preliminary=outcome['preliminary'],
                             reason='revisione indipendente in attesa: GPT non disponibile')
        except RateLimitError:
            pending = (state_of(project, name) or {}).get('pending') or {}
            if pending.get('role') in ('review', 'strategy'):
                # Only the independent consultation is blocked. Save it, go on with what needs no GPT.
                gpt_down = True
                current = state_of(project, name)
                entry.update(status='awaiting_review' if pending['role'] == 'review' else 'awaiting_strategy',
                             reason='quota GPT esaurita: consultazione in attesa, nessuna ripetizione automatica',
                             preliminary=(current.get('research') or {}).get('folder'))
                results.append(entry)
                print(f'modulo {module["id"]}: {entry["status"]}', flush=True)
                report(project, run_id, data, results)
                continue
            results.append(dict(entry, status='rate_limited', reason='quota esaurita: riprendere'))
            report(project, run_id, data, results)
            raise
        except research.Tampered:
            raise
        except (GateError, ValueError, KeyError, OSError, RuntimeError) as error:
            entry.update(status='module_failed', reason=f'{type(error).__name__}: {error}')
        results.append(entry)
        print(f'modulo {module["id"]}: {entry["status"]}', flush=True)
        report(project, run_id, data, results)
    return report(project, run_id, data, results)
