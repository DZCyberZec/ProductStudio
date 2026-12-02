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
    def finish(code):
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
        report['installation_status'] = 'PASS' if code == 0 else 'PARTIAL'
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
    first = run_command('smoke-project-alpha', [sys.executable, str(ROOT / 'ops/runner.py'), 'smoke',
                                             '--project', 'project-alpha', '--run-id', run_id + '-project-alpha'], evidence_dir)
    report['tests']['T01'] = report['tests']['T02'] = 'PASS' if first.returncode == 0 else 'FAIL'
    save(target, report)
    if first.returncode:
        report['technical'] = 'FAIL'
        save(target, report)
        return finish(1)
    second = run_command('smoke-project-beta', [sys.executable, str(ROOT / 'ops/runner.py'), 'smoke',
                                           '--project', 'project-beta', '--run-id', run_id + '-project-beta'], evidence_dir)
    report['tests']['T06'] = 'PASS' if second.returncode == 0 else 'FAIL'
    report['technical'] = 'PASS' if second.returncode == 0 else 'FAIL'
    save(target, report)
    if second.returncode:
        return finish(1)
    disagreement = run_command('disagreement', [sys.executable, str(ROOT / 'ops/runner.py'), 'disagreement',
                                                '--run-id', run_id + '-disagreement'], evidence_dir)
    report['disagreement'] = 'PASS' if disagreement.returncode == 0 else 'FAIL'
    if disagreement.returncode:
        report['technical'] = 'FAIL'
        return finish(1)
    web = run_command('web-sources', [sys.executable, str(ROOT / 'ops/runner.py'), 'web-probe',
                                      '--run-id', run_id], evidence_dir)
    report['web_sources'] = 'PASS' if web.returncode == 0 else 'FAIL'
    if web.returncode:
        report['technical'] = 'FAIL'
        return finish(1)
    strategy = run_command('strategy-benchmark', [sys.executable, str(ROOT / 'ops/runner.py'), 'benchmark',
                                                 '--run-id', run_id], evidence_dir)
    result_path = ROOT / ('ops/runs/' + run_id + '-benchmark/result.json')
    passed = strategy.returncode == 0 and result_path.exists() and json.loads(result_path.read_text())['status'] == 'PASS'
    report['tests']['T07'] = report['strategy'] = 'PASS' if passed else 'FAIL'
    if result_path.exists():
        report['benchmark'] = json.loads(result_path.read_text())
    return finish(0 if passed else 1)
