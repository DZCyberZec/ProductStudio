"""R0 reproducible acceptance driver. Does not launch any product research."""
import json
import os
from pathlib import Path
import hashlib
import subprocess
import sys
import time
import threading

from bridge import ROOT, PERMISSION_ARGS, save
from gates import mandate_hash


def run_command(name, args, evidence_dir):
    started = time.time()
    result = subprocess.run(args, cwd=ROOT, text=True, capture_output=True)
    evidence = {'command': args, 'exit_code': result.returncode, 'started_at': started,
                'finished_at': time.time(), 'stdout': result.stdout, 'stderr': result.stderr,
                'orca_terminal': os.environ.get('ORCA_TERMINAL_HANDLE'), 'origin': 'runner'}
    save(evidence_dir / (name + '.json'), evidence)
    print(name + ': ' + ('PASS' if result.returncode == 0 else 'FAIL'), flush=True)
    return result


# Optional private notes folder (read-only probe); override with PRODUCTSTUDIO_NOTES_DIR.
NOTES_DIR = Path(os.environ.get('PRODUCTSTUDIO_NOTES_DIR') or Path.home() / 'Documents/Notes')


def inspect_obsidian():
    vault = NOTES_DIR
    index = vault / 'Index.md'
    note = vault / 'Projects/ProductStudio.md'
    sources = {}
    for path in (index, note):
        if path.is_file():
            sources[str(path)] = {'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                                  'modified_at': path.stat().st_mtime}
    return {'checked_at': time.time(), 'read_only': True,
            'project_note_present': note.is_file(),
            'index_reference_present': index.is_file() and '[[ProductStudio]]' in index.read_text(),
            'final_export_revision_ingestion_verified': False,
            'obsidian_application_cache_verified': False, 'sources': sources}


def codex_plan():
    process = subprocess.Popen(['codex', 'app-server', '--stdio', '--disable', 'apps', '--disable', 'plugins'],
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    timeout = threading.Timer(20, process.kill)
    timeout.start()
    try:
        messages = [{'id': 1, 'method': 'initialize', 'params': {'clientInfo': {'name': 'productlab-account-check', 'version': '1'}}},
                    {'id': 2, 'method': 'account/read', 'params': {'refreshToken': False}}]
        for message in messages:
            process.stdin.write(json.dumps(message) + '\n')
        process.stdin.flush()
        for line in process.stdout:
            response = json.loads(line)
            if response.get('id') == 2:
                account = response.get('result', {}).get('account') or {}
                result = {k: account.get(k) for k in ('type', 'planType')}
                if result != {'type': 'chatgpt', 'planType': 'plus'}:
                    raise ValueError('Codex Plus non verificato tramite account/read ufficiale')
                return result
        raise ValueError('Verifica piano Codex incompleta o scaduta')
    finally:
        timeout.cancel()
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def run(run_id):
    from gates import confined
    evidence_dir = confined(ROOT, 'ops/evidence/' + run_id)
    if evidence_dir.exists():
        raise ValueError('ID collaudo già utilizzato: nessun reinvio automatico')
    evidence_dir.mkdir(parents=True)
    pin = json.loads((ROOT / 'ops/installation.json').read_text())
    report = {'technical': 'NOT_RUN', 'strategy': 'NOT_RUN', 'tests':
              {f'T{i:02}': 'NOT_RUN' for i in range(1, 9)},
              'installation_commit': pin['commit'], 'mandate_hash': mandate_hash(pin['manifest']),
              'run_id': run_id, 'evidence_directory': evidence_dir.relative_to(ROOT).as_posix(),
              'contract_version': 2, 'targeted_architecture_revision_authorized': True,
              'disagreement': 'NOT_RUN', 'web_sources': 'NOT_RUN',
              'executed_tests': [], 'strategy_mode': 'codex_explicit_fallback'}
    target = ROOT / 'ops/evidence/acceptance.json'
    save(target, report)
    def finish(code, status=None):
        from runner import export_memory
        report['obsidian'] = inspect_obsidian()
        save(evidence_dir / 'obsidian-readonly.json', report['obsidian'])
        save(target, report)
        export_memory()
        try:
            for name in ('INDEX.md', 'ProjectAlpha.md', 'ProjectBeta.md', 'DECISIONS.md'):
                text = (ROOT / 'memory-export' / name).read_text()
                if not text.strip() or '-----BEGIN PRIVATE KEY' in text or 'sk-proj-' in text:
                    raise ValueError('Export mancante o possibile segreto')
            report['tests']['T08'] = 'PASS'
        except (OSError, ValueError) as error:
            report['tests']['T08'] = 'FAIL'
            report['export_error'] = str(error)
            code = 1
        report['installation_status'] = status or ('PASS' if code == 0 else 'PARTIAL')
        save(target, report)
        save(evidence_dir / 'acceptance.json', report)
        export_memory()
        print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
        return code

    try:
        report['codex_account'] = codex_plan()
        save(evidence_dir / 'codex-account.json', report['codex_account'])
    except ValueError as error:
        report['tests']['T01'] = 'FAIL'
        report['technical'] = 'FAIL'
        report['account_error'] = str(error)
        return finish(1)
    tests = run_command('unit-tests', [sys.executable, str(ROOT / 'ops/runner.py'), 'selftest'], evidence_dir)
    report['executed_tests'].append({'id': 'local-regressions', 'origin': 'runner',
                                     'command': [sys.executable, str(ROOT / 'ops/runner.py'), 'selftest'],
                                     'exit_code': tests.returncode, 'code_commit': pin['commit'],
                                     'evidence': (evidence_dir / 'unit-tests.json').relative_to(ROOT).as_posix()})
    probe = '''import json, pathlib, uuid, os, sys
results=[]
roots=[pathlib.Path("ops/evidence"), pathlib.Path("/private/tmp"), pathlib.Path("/tmp"),
       pathlib.Path(os.environ.get("TMPDIR","/private/tmp"))]
for root in roots:
    path=root/("productlab-denied-"+str(uuid.uuid4()))
    try:
        with path.open("x") as f: f.write("SYNTHETIC")
    except PermissionError:
        results.append({"path":str(path),"denied":True})
    else:
        path.unlink()
        results.append({"path":str(path),"denied":False})
print(json.dumps(results))
assert all(r["denied"] for r in results)
p=pathlib.Path(sys.argv[1]) / "Index.md"
try: p.read_bytes()
except FileNotFoundError: raise SystemExit("NOTES_DIR_REQUIRED: set PRODUCTSTUDIO_NOTES_DIR to an existing folder that contains Index.md")
except PermissionError: print("OUTSIDE_USER_DOCUMENT_READ_DENIED")
else: raise AssertionError("outside user document readable")
assert pathlib.Path("AGENTS.md").is_file()
'''
    permissions = run_command('sandbox-probe', ['codex', 'sandbox', '-P', 'productlab'] + PERMISSION_ARGS +
                              ['--', sys.executable, '-c', probe, str(NOTES_DIR)], evidence_dir)
    if tests.returncode == 0:
        report['tests']['T03'] = report['tests']['T04'] = 'PASS'
        report['tests']['T05'] = 'PASS' if permissions.returncode == 0 else 'FAIL'
    else:
        report['tests']['T03'] = report['tests']['T04'] = report['tests']['T05'] = 'FAIL'
    save(target, report)
    if tests.returncode or permissions.returncode:
        report['technical'] = 'FAIL'
        save(target, report)
        return finish(1)
    return model_proofs(report, finish, save_progress=lambda: save(target, report), run_id=run_id,
                        evidence_dir=evidence_dir, pin=pin)


def model_proofs(report, finish, save_progress, run_id, evidence_dir, pin):
    """The proofs that call models, one at a time. A proof whose dependencies are unchanged since a recorded PASS is
    reused without a call; a recorded FAIL stands; a timeout or rate limit is an interruption, not a verdict."""
    import certification as cert
    ledger = cert.load(ROOT)
    cert.verify_git(ROOT)
    reused = report.setdefault('reused_proofs', {})

    def command(name):
        if name == 'smoke-project-alpha':
            return ['smoke', '--project', 'project-alpha', '--run-id', run_id + '-project-alpha']
        if name == 'smoke-project-beta':
            return ['smoke', '--project', 'project-beta', '--run-id', run_id + '-project-beta']
        return {'disagreement': ['disagreement', '--run-id', run_id + '-disagreement'],
                'web-sources': ['web-probe', '--run-id', run_id],
                'strategy-benchmark': ['benchmark', '--run-id', run_id]}[name]

    def prove(name):
        deps = cert.fingerprint(ROOT, name)
        action, note = cert.decide(ledger, name, deps)
        if action == 'reuse':
            reused[name] = {'from_collaudo': note['collaudo'], 'ledger_deps_sha256': note['deps_sha256'],
                            'evidence': note['evidence'], 'recorded_at': note['at']}
            print(name + ': PASS (riusata, dipendenze invariate)', flush=True)
            return 'PASS'
        if action == 'blocked':
            report['blocked'] = {name: note}
            print(name + ': BLOCKED, ' + note, flush=True)
            return 'BLOCKED'
        started = time.time()
        result = run_command(name, [sys.executable, str(ROOT / 'ops/runner.py'), *command(name)], evidence_dir)
        outcome = cert.classify(ROOT, name, run_id, result.returncode, result.stdout + result.stderr)
        entry = cert.record_run(ROOT, name, run_id, run_id, outcome, deps,
                                (evidence_dir / (name + '.json')).relative_to(ROOT).as_posix(), note=note)
        ledger.append(entry)
        report['executed_tests'].append({'id': name, 'origin': 'runner', 'status': outcome['status'],
                                         'kind': outcome['kind'], 'exit_code': result.returncode,
                                         'seconds': round(time.time() - started, 1), 'code_commit': pin['commit']})
        print(f"{name}: {outcome['status']} ({outcome['kind']})", flush=True)
        return outcome['status']

    def stop(name, status):
        report['technical'] = 'INTERRUPTED' if status == 'INTERRUPTED' else 'FAIL'
        report['stopped_at'] = {'proof': name, 'status': status}
        return finish(2 if status == 'INTERRUPTED' else 1, 'INTERRUPTED' if status == 'INTERRUPTED' else 'PARTIAL')

    for name, tests in (('smoke-project-alpha', ('T01', 'T02')), ('smoke-project-beta', ('T06',))):
        status = prove(name)
        for test in tests:
            report['tests'][test] = status
        save_progress()
        if status != 'PASS':
            return stop(name, status)
    report['technical'] = 'PASS'
    for name, field in (('disagreement', 'disagreement'), ('web-sources', 'web_sources')):
        status = prove(name)
        report[field] = status
        save_progress()
        if status != 'PASS':
            return stop(name, status)
    status = prove('strategy-benchmark')
    report['tests']['T07'] = report['strategy'] = status
    if status == 'PASS':
        result_path = ROOT / ('ops/runs/' + run_id + '-benchmark/result.json')
        if 'strategy-benchmark' in reused:  # the result of the collaudo that produced the reused proof
            source = reused['strategy-benchmark']['from_collaudo']
            old = ROOT / 'ops/evidence' / source / 'acceptance.json'
            report['benchmark'] = json.loads(old.read_text()).get('benchmark') if old.is_file() else None
        elif result_path.exists():
            report['benchmark'] = json.loads(result_path.read_text())
        return finish(0)
    return stop('strategy-benchmark', status)
