"""Resumable collaudo: a tamper-evident ledger of proof verdicts, fingerprints of what each proof depends on,
and an honest classification of how a proof ended. Deterministic: nothing here calls a model.

Rules, all enforced in code:
- A verdict (PASS or FAIL) is never edited or erased. It stays valid for as long as the files its proof depends on
  are byte-identical; a PASS is reused without any model call.
- A FAIL stands. The same proof is not run again on identical dependencies unless the owner recorded an
  authorization (`authorize`), so a favourable result cannot be fished for.
- A timeout or a rate limit is an interruption, not a verdict. It is resumable, at most MAX_INTERRUPTIONS
  times per proof and dependency set.
- Deterministic proofs (unit tests, sandbox probe) cost no model call and are always repeated.
"""
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

PROOFS = ('unit-tests', 'sandbox-probe', 'smoke-project-alpha', 'smoke-project-beta', 'disagreement', 'web-sources',
          'strategy-benchmark')
ALWAYS = ('unit-tests', 'sandbox-probe')
MAX_INTERRUPTIONS = 2
COMMON = ('ops/runner.py', 'ops/bridge.py', 'ops/gates.py', 'ops/timeouts.json', 'ops/agent-instructions.md',
          'ops/compatibility.json', 'AGENTS.md', 'CLAUDE.md')
FIXTURE = COMMON + ('ops/schemas/strategy-role.json', 'ops/schemas/execution-role.json', 'ops/schemas/review-role.json')
DEPENDS = {
    'smoke-project-alpha': FIXTURE + ('projects/project-alpha/BRIEF.md',),
    'smoke-project-beta': FIXTURE + ('projects/project-beta/BRIEF.md',),
    'disagreement': FIXTURE + ('projects/project-alpha/BRIEF.md',),
    'web-sources': COMMON + ('ops/schemas/web-role.json', 'ops/sources.py'),
    'strategy-benchmark': COMMON + ('ops/schemas/strategy.json', 'ops/schemas/assessment.json'),
}
FOLDERS = {'smoke-project-alpha': 'projects/project-alpha/.installation/{run}-project-alpha',
           'smoke-project-beta': 'projects/project-beta/.installation/{run}-project-beta',
           'disagreement': 'projects/project-alpha/.installation/{run}-disagreement',
           'web-sources': 'ops/runs/{run}-web', 'strategy-benchmark': 'ops/runs/{run}-benchmark'}
LEDGER = 'ops/evidence/proof-ledger.json'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def fingerprint(root, proof, manifest=None):
    """{file: hash} of everything the proof depends on. A manifest (a run's recorded baseline) may stand for
    the files on disk, so a past proof can be fingerprinted as it was."""
    root = Path(root)
    names = list(DEPENDS[proof]) + sorted(p.relative_to(root).as_posix() for p in (root / 'studio').glob('*') if p.is_file())
    found = {}
    for name in names:
        if manifest is not None:
            found[name] = manifest.get(name)
        else:
            found[name] = sha((root / name).read_bytes()) if (root / name).is_file() else None
    return found


def digest(deps):
    return sha(json.dumps(deps, sort_keys=True).encode())


# ---------------------------------------------------------------- ledger

def load(root):
    path = Path(root) / LEDGER
    entries = json.loads(path.read_text()) if path.is_file() else []
    previous = ''
    for entry in entries:
        if entry.get('prev') != previous:
            raise ValueError('Registro delle prove alterato')
        previous = sha(json.dumps(entry, sort_keys=True, ensure_ascii=False).encode())
    return entries


def verify_git(root):
    """The ledger saved in Git must be an exact prefix of the working one. The hash chain cannot protect its last
    entry; the committed copy does. Outside a repository there is nothing to compare."""
    root = Path(root)
    git = lambda *a: subprocess.run(['git', *a], cwd=root, capture_output=True, text=True)
    if git('rev-parse', '--git-dir').returncode:
        return None
    saved = git('show', 'HEAD:' + LEDGER)
    if saved.returncode:
        raise ValueError('Registro delle prove non salvato in Git: committarlo prima di proseguire')
    committed, working = json.loads(saved.stdout), load(root)
    if working[:len(committed)] != committed:
        raise ValueError('Registro diverso dalla versione salvata in Git')
    return len(committed)


def append(root, entry):
    entries = load(root)
    entry = dict(entry, prev=sha(json.dumps(entries[-1], sort_keys=True, ensure_ascii=False).encode()) if entries else '',
                 at=time.strftime('%Y-%m-%dT%H:%M:%S%z'))
    path = Path(root) / LEDGER
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(entries + [entry], ensure_ascii=False, indent=1))
    temporary.replace(path)
    return entry


def decide(entries, proof, deps):
    """('reuse', entry) | ('run', note) | ('blocked', reason) for one proof under the current dependencies."""
    if proof in ALWAYS:
        return 'run', 'prova deterministica, sempre ripetuta'
    key = digest(deps)
    mine = [e for e in entries if e['proof'] == proof and e.get('deps_sha256') == key]
    state, passed, interruptions = 'none', None, 0
    for entry in mine:
        if entry['status'] == 'FAIL':
            state, passed, interruptions = 'failed', None, 0
        elif entry['status'] == 'AUTHORIZED_RETRY':
            state, interruptions = 'authorized', 0
        elif entry['status'] in ('PASS', 'COMPATIBLE'):
            if state != 'failed':  # a PASS recorded after a FAIL without an authorization does not count
                state, passed = 'passed', entry
        elif entry['status'] == 'INTERRUPTED':
            interruptions += 1
    if state == 'passed':
        return 'reuse', passed
    if state == 'failed':
        return 'blocked', ('verdetto FAIL già registrato per queste stesse dipendenze: nessuna nuova esecuzione senza '
                           'autorizzazione del proprietario (certification.py authorize)')
    if interruptions >= MAX_INTERRUPTIONS:
        return 'blocked', f'{interruptions} interruzioni tecniche consecutive: serve una decisione del proprietario'
    return 'run', ('ripresa dopo interruzione tecnica' if interruptions else
                   'nuova esecuzione autorizzata' if state == 'authorized' else 'prima esecuzione')


# ---------------------------------------------------------------- classification

def receipts(root, proof, run):
    folder = Path(root) / FOLDERS[proof].format(run=run)
    return sorted(folder.glob('**/*.receipt.json')) if folder.is_dir() else []


def artifact_check(criteria, artifact):
    """Exact-wording check of each comma-separated requirement of a failed criterion: exact, qualified or missing."""
    found = []
    for part in (p.strip() for p in criteria.split(',') if p.strip()):
        pattern = re.escape(part)
        if re.search(rf'(?<!\w){pattern}(?!\s+\w)', artifact, re.I):
            found.append({'required': part, 'wording': 'exact'})
        elif match := re.search(rf'(?<!\w){pattern}\s+\w+', artifact, re.I):
            found.append({'required': part, 'wording': 'qualified', 'found': match.group(0)})
        else:
            found.append({'required': part, 'wording': 'missing'})
    return found


def classify(root, proof, run, exit_code, output=''):
    """How the proof really ended. PASS needs a zero exit; INTERRUPTED is technical and never a verdict."""
    if exit_code == 0:
        return {'status': 'PASS', 'kind': 'verified'}
    marks = []
    for path in receipts(root, proof, run):
        receipt = json.loads(path.read_text())
        if receipt.get('timed_out') or receipt.get('status') == 'rate_limited':
            events = path.with_name(path.name.replace('.receipt.json', '.events.jsonl'))
            lines = [json.loads(x) for x in events.read_text().splitlines() if x.strip()] if events.is_file() else []
            answered = any(e.get('type') not in ('thread.started', 'turn.started', 'system') for e in lines)
            marks.append({'receipt': path.relative_to(root).as_posix(), 'role': receipt.get('role'),
                          'cause': 'rate_limit' if receipt.get('status') == 'rate_limited' else 'timeout',
                          'seconds': receipt.get('timeout_seconds'), 'model_output_received': answered})
    if marks:
        return {'status': 'INTERRUPTED', 'kind': marks[0]['cause'], 'interruptions': marks,
                'reason': 'chiamata interrotta prima di un esito: nessun verdetto sul contenuto'}
    for path in receipts(root, proof, run):
        if path.name != 'review.receipt.json':
            continue
        text = path.with_name('review.txt')
        task = path.parent.parent / 'task.json'
        if text.is_file() and task.is_file():
            review = json.loads(text.read_text())
            criteria = {c['id']: c['text'] for c in json.loads(task.read_text())['criteria']}
            artifact = (path.parent.parent / 'ARTIFACT.md').read_text() if (path.parent.parent / 'ARTIFACT.md').is_file() else ''
            failed = [c['id'] for c in review.get('criteria', []) if c.get('pass') is False]
            checks = {i: artifact_check(criteria[i], artifact) for i in failed if i in criteria}
            exact = all(item['wording'] == 'exact' for rows in checks.values() for item in rows)
            return {'status': 'FAIL', 'kind': 'semantic_only' if exact else 'semantic_confirmed_by_wording_check',
                    'recommendation': review.get('recommendation'), 'failed_criteria': failed,
                    'wording_check': checks,
                    'reason': 'il revisore ha respinto un artefatto completato; ' + (
                        'il controllo letterale non spiega il rifiuto: oracolo da chiarire' if exact else
                        'il controllo letterale conferma una formulazione diversa dal requisito')}
    return {'status': 'FAIL', 'kind': 'gate', 'reason': (output.strip().splitlines() or ['uscita non zero'])[-1][:300]}


def record_run(root, proof, run, collaudo, result, deps, evidence, **extra):
    return append(root, dict({'proof': proof, 'run_id': run, 'collaudo': collaudo, 'status': result['status'],
                              'kind': result['kind'], 'reason': result.get('reason'), 'deps': deps,
                              'deps_sha256': digest(deps), 'evidence': evidence, 'detail': {
                                  k: v for k, v in result.items() if k not in ('status', 'kind', 'reason')}}, **extra))


STATES = {'smoke-project-alpha': ('project-alpha', '{run}-project-alpha'), 'smoke-project-beta': ('project-beta', '{run}-project-beta'),
          'disagreement': ('project-alpha', '{run}-disagreement')}


def import_attempt(root, collaudo):
    """Enter the verdicts of an attempt that predates the ledger, from its own evidence and receipts. The
    dependencies are those the run recorded (its baseline), not today's files. Done once per attempt."""
    root = Path(root)
    if any(e.get('collaudo') == collaudo for e in load(root)):
        raise ValueError('Tentativo già registrato: ' + collaudo)
    done = []
    for proof, (project, name) in STATES.items():
        file = root / 'ops/evidence' / collaudo / (proof + '.json')
        state = root / 'ops/runtime' / project / name.format(run=collaudo) / 'state.json'
        if not file.is_file() or not state.is_file():
            continue
        data = json.loads(file.read_text())
        deps = fingerprint(root, proof, json.loads(state.read_text())['baseline'])
        result = classify(root, proof, collaudo, data['exit_code'], data.get('stdout', '') + data.get('stderr', ''))
        done.append(record_run(root, proof, collaudo, collaudo, result, deps, file.relative_to(root).as_posix(),
                               imported=True))
    return done


LOCK_BLOCK = re.compile(r'ACQUISITION_LOCK = \{[^}]*\}\n')
DATA_ONLY = {'ops/sources.py': LOCK_BLOCK}  # the part of a dependency that no proof executes

# Classes of dependency, used only to decide whether a recorded PASS may follow a change. The fingerprint above is
# unchanged: it stays strict, and everything not listed here is an exact dependency whose change forbids reuse.
# - IMPLICIT: documents a CLI may load by itself from the engine tree. A change is harmless to a proof only if every
#   call the recorded run made (its receipts) was made by a CLI shown not to load them.
# - DESCRIPTIVE: documents no proof sends to a model; they matter to the deterministic gates, which the unit tests
#   cover, not to model behaviour. test_certification keeps a tripwire on where the runner mentions them.
# - CONSUMED: documents a proof does read on purpose, reduced to the part that reaches a model (an extract) by the
#   same reading the runner does.
IMPLICIT = ('AGENTS.md', 'CLAUDE.md')
DESCRIPTIVE = ('studio/OWNER.md', 'studio/WORKFLOW.md', 'studio/DECISIONS.md', 'studio/ACCEPTANCE.md',
               'studio/BENCHMARK.md')
CONSUMED = {proof: {'studio/DECISIONS.md': 'runner_packet'} for proof in
            ('smoke-project-alpha', 'smoke-project-beta', 'disagreement')}
CONSUMED['strategy-benchmark'] = {'studio/BENCHMARK.md': 'benchmark_inputs'}


def ignores_project_docs(receipt):
    """Is it shown, from the command the call really ran with, that its CLI does not load project documents by
    itself? Codex: yes, the recorded command disables them. Claude: not shown (an empty --setting-sources is not proof
    that CLAUDE.md is skipped), so it counts as loading them."""
    return receipt.get('provider') == 'codex' and 'project_doc_max_bytes=0' in (receipt.get('argv') or [])


def extract(kind, text, root):
    """The part of a consumed document that reaches a model, read as the runner reads it. None if it is not there."""
    if kind == 'benchmark_inputs':  # the two reads of runner.benchmark: the case and the whole rubric tail
        if '## Caso\n' not in text or '## Riferimento' not in text:
            return None
        return json.dumps([text.split('## Caso\n', 1)[1].split('## Riferimento', 1)[0].strip(),
                           text.split('## Riferimento', 1)[1]])
    import runner
    with tempfile.TemporaryDirectory() as folder:
        fake = Path(folder)
        (fake / 'studio').mkdir()
        (fake / 'studio/DECISIONS.md').write_text(text)
        shutil.copy(Path(root) / 'studio/policy.json', fake / 'studio/policy.json')
        saved, runner.ROOT = runner.ROOT, fake
        try:
            return json.dumps(runner.packet({'original_request': 'x', 'criteria': []}), sort_keys=True)
        except (StopIteration, OSError, ValueError, KeyError):
            return None
        finally:
            runner.ROOT = saved


def blob_with(root, path, digest_wanted):
    """The committed content of a file whose sha256 is digest_wanted, searched in the file's history."""
    git = lambda *a: subprocess.run(['git', *a], cwd=root, capture_output=True)
    for commit in git('log', '--format=%H', '--', path).stdout.decode().split():
        data = git('show', f'{commit}:{path}').stdout
        if sha(data) == digest_wanted:
            return data
    return None


def judge(root, proof, name, old, new, calls):
    """(reason it is safe, None) or (None, why it is not) for one dependency whose hash changed. `calls` are the
    receipts of the recorded run."""
    if old is None or new is None:
        return None, 'dipendenza aggiunta o rimossa'
    try:
        pattern = DATA_ONLY.get(name)
        if pattern:
            before = blob_with(root, name, old)
            if before is not None and pattern.sub('', before.decode()) == pattern.sub('', (Path(root) / name).read_text()):
                return 'identico senza la tabella ACQUISITION_LOCK', None
            return None, 'parte eseguita dalla prova diversa'
        kind = CONSUMED.get(proof, {}).get(name)
        if kind:
            before = blob_with(root, name, old)
            mine = extract(kind, before.decode(), root) if before is not None else None
            now = extract(kind, (Path(root) / name).read_text(), root)
            if mine is not None and mine == now:
                return f'la parte che raggiunge i modelli ({kind}) è identica', None
            return None, 'la parte che raggiunge i modelli è cambiata o non verificabile'
    except (OSError, ValueError) as error:
        return None, f'non verificabile ({error})'
    if name in DESCRIPTIVE:
        return 'documento descrittivo: nessun modello della prova lo riceve', None
    if name in IMPLICIT:
        if not calls:
            return None, 'nessuna ricevuta della prova registrata: non si sa quale CLI la eseguì'
        loading = sorted({c.get('provider', '?') for c in calls if not ignores_project_docs(c)})
        if loading:
            return None, 'caricabile in modo implicito da ' + ', '.join(loading) + ' e non dimostrato disattivato'
        return 'le CLI della prova non caricano documenti di progetto (disattivati dal comando registrato)', None
    return None, 'dipendenza di comportamento (codice, schema, policy, istruzioni o fixture)'


def reaffirm(root, proof, entries=None):
    """Carry a recorded PASS over to today's dependencies when every dependency that changed is shown not to matter to
    this proof: data no proof executes, a consumed document whose model-facing extract is identical, a descriptive
    document no model receives, or a project document no CLI of the proof loads. Anything else refuses, and only
    this proof stays invalid. The original verdict stays untouched, and the basis of the carry-over is recorded."""
    root = Path(root)
    entries = entries if entries is not None else load(root)
    now = fingerprint(root, proof)
    last = next((e for e in reversed(entries) if e['proof'] == proof and e['status'] in ('PASS', 'COMPATIBLE')), None)
    if last is None:
        raise ValueError('Nessun PASS registrato da riaffermare: ' + proof)
    action = decide(entries, proof, now)[0]
    if action == 'reuse':
        raise ValueError('Dipendenze già uguali: nulla da riaffermare')
    if action == 'blocked':
        raise ValueError('Verdetto FAIL o interruzioni già registrati per queste dipendenze: nulla da riaffermare')
    calls = [json.loads(path.read_text()) for path in receipts(root, proof, last.get('run_id') or last['collaudo'])]
    basis, refused = {}, []
    for name in sorted(set(now) | set(last['deps'])):  # a dependency that disappeared counts as a change
        old, value = last['deps'].get(name), now.get(name)
        if old == value:
            continue
        reason, why = judge(root, proof, name, old, value, calls)
        if reason is None:
            refused.append(f'{name} ({why})')
        else:
            basis[name] = {'old_sha256': old, 'new_sha256': value, 'reason': reason}
    if not refused and not basis:
        refused.append('nessuna differenza spiegata')
    if refused:
        raise ValueError('Dipendenza cambiata in modo rilevante per la prova: ' + '; '.join(refused))
    return append(root, {'proof': proof, 'status': 'COMPATIBLE', 'kind': 'compatibility_proof',
                         'collaudo': last['collaudo'], 'evidence': last['evidence'], 'run_id': last.get('run_id'),
                         'deps': now, 'deps_sha256': digest(now), 'carried_from_deps_sha256': last['deps_sha256'],
                         'basis': basis})


def authorize(root, proof, note):
    """The owner allows one new execution of a proof whose FAIL verdict stands. Recorded, never implicit."""
    return append(root, {'proof': proof, 'status': 'AUTHORIZED_RETRY', 'note': note,
                         'deps_sha256': digest(fingerprint(root, proof))})


def main(argv):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from bridge import ROOT
    if len(argv) >= 3 and argv[0] == 'authorize' and argv[1] in DEPENDS:
        print(json.dumps(authorize(ROOT, argv[1], ' '.join(argv[2:])), ensure_ascii=False, indent=1))
        return 0
    if len(argv) == 2 and argv[0] == 'import':
        print(json.dumps([{k: e[k] for k in ('proof', 'status', 'kind')} for e in import_attempt(ROOT, argv[1])]))
        return 0
    if len(argv) == 2 and argv[0] == 'reaffirm' and argv[1] in DEPENDS:
        print(json.dumps(reaffirm(ROOT, argv[1]), ensure_ascii=False, indent=1))
        return 0
    print('uso: certification.py reaffirm <prova> | import <collaudo> | authorize <prova> <motivazione del proprietario>')
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
