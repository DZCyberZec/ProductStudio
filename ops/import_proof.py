#!/usr/bin/env python3
"""Import a separately passed proof into the acceptance gate. No inference, no hand-written verdicts.

Local hashes prove consistency, not protection from someone who rewrites every local file.
"""
import argparse
import ast
import hashlib
import json
from pathlib import Path
import subprocess
from unittest.mock import patch

import jsonschema

import bridge
import runner
from gates import GateError, confined, mandate_hash, sha, verify_artifacts, verify_git_baseline

# Files that may be added or change after a proof ran: they only import evidence.
IMPORTER_FILES = {'ops/import_proof.py', 'ops/test_import_proof.py', 'ops/compatibility.json'}
# Any other change is accepted only with the exact hash declared in ops/compatibility.json,
# and never when it touches these definitions.
PROTECTED = {'ops/bridge.py': {'PERMISSION_ARGS', 'environment', 'command', 'authenticate', 'rate_limited',
                               'claude_tool_calls', 'validate_output', 'object_response'},
             'ops/runner.py': {'MODE', 'CONTRACT_VERSION', 'RULES', 'context', 'packet', 'render_packet',
                               'review_accepts', 'require_ready', 'disagreement_result', 'benchmark', 'web_probe'}}
BASE_EVIDENCE = ('unit-tests', 'sandbox-probe', 'smoke-project-alpha', 'smoke-project-beta', 'disagreement', 'web-sources')
# Mandate, policy, briefs, schemas and agent instructions can never be declared compatible.
FROZEN = ('AGENTS.md', 'CLAUDE.md', 'INSTALL.md', 'studio/', 'projects/', 'ops/schemas/', 'ops/agent-instructions.md')
LIMIT_MESSAGE = 'BLOCKED: Limite di utilizzo CLI'


def need(condition, message):
    if not condition:
        raise GateError('Import rifiutato: ' + message)


def git(root, *args):
    result = subprocess.run(['git', *args], cwd=root, capture_output=True)
    need(result.returncode == 0, 'git ' + ' '.join(args))
    return result.stdout


def split_gates(source):
    """gates.py as (canonical file list, AST of everything else)."""
    tree = ast.parse(source)
    found = [n for n in tree.body if isinstance(n, ast.Assign)
             and [getattr(t, 'id', None) for t in n.targets] == ['CANONICAL_FILES']]
    need(len(found) == 1, 'elenco canonico ambiguo')
    tree.body.remove(found[0])
    return ast.literal_eval(found[0].value), ast.dump(tree)


def definitions(source, names):
    found = {}
    for node in ast.parse(source).body:
        name = getattr(node, 'name', None) or (isinstance(node, ast.Assign) and getattr(node.targets[0], 'id', None))
        if name in names:
            found.setdefault(name, []).append(ast.dump(node))
    return found


def check_compatibility(root, old_commit, old_hash, pin):
    git(root, 'merge-base', '--is-ancestor', old_commit, pin['commit'])
    old_names, old_code = split_gates(git(root, 'show', old_commit + ':ops/gates.py'))
    new_names, new_code = split_gates(git(root, 'show', pin['commit'] + ':ops/gates.py'))
    tree = git(root, 'ls-tree', '-r', '-z', '--name-only', old_commit).decode().split('\0')
    names = [n for n in tree if n in old_names or (n.startswith('studio/') and n.count('/') == 1)
             or (n.startswith('projects/') and n.endswith('/BRIEF.md') and n.count('/') == 2)]
    old = {n: hashlib.sha256(git(root, 'show', old_commit + ':' + n)).hexdigest() for n in names}
    need(mandate_hash(old) == old_hash, 'mandato della revisione provata non ricostruibile')
    need(old_code == new_code and set(old_names) <= set(new_names), 'logica dei gate cambiata')
    changed = {n for n in set(old) | set(pin['manifest']) if old.get(n) != pin['manifest'].get(n)}
    need(not set(old) - set(pin['manifest']), 'file del pin rimossi')
    need(not [n for n in changed if n.startswith(FROZEN)], 'mandato, policy, brief, schemi o istruzioni cambiati')
    declared = {}
    if 'ops/compatibility.json' in pin['manifest']:
        declared = json.loads(git(root, 'show', pin['commit'] + ':ops/compatibility.json'))['files']
    refused = sorted(n for n in changed - IMPORTER_FILES - {'ops/gates.py'} if declared.get(n) != pin['manifest'][n])
    need(not refused, 'file incompatibili: ' + ', '.join(refused))
    for name, names in PROTECTED.items():
        if name in changed and name in old:
            before = definitions(git(root, 'show', old_commit + ':' + name), names)
            after = definitions(git(root, 'show', pin['commit'] + ':' + name), names)
            need(before == after, 'definizioni protette cambiate: ' + name)
    return old, sorted(changed)


class Inventory(dict):
    """Every file that supported the import, with its hash."""

    def __init__(self, root):
        super().__init__()
        self.root = root

    def text(self, name):
        path = confined(self.root, name)
        need(path.is_file(), 'prova mancante: ' + name)
        self[name] = sha(path)
        return path.read_text()

    def json(self, name):
        return json.loads(self.text(name))


def check_receipt(files, receipt_path):
    receipt = files.json(receipt_path)
    stem = receipt_path.removesuffix('.receipt.json')
    need(receipt.get('status') == 'completed' and receipt.get('exit_code') == 0, 'ricevuta non completata: ' + receipt_path)
    need(bridge.digest(files.text(stem + '.input.txt')) == receipt['input_sha256']
         and bridge.digest(files.text(stem + '.txt')) == receipt['output_sha256'], 'hash ricevuta errato: ' + receipt_path)
    need(receipt.get('api_spend_usd') == 0, 'spesa API nella ricevuta')
    return receipt


def check_base(files, base, base_run, old_commit, old):
    for test in ('T01', 'T02', 'T03', 'T04', 'T05', 'T06', 'T08'):
        need(base['tests'].get(test) == 'PASS', test + ' non superato nel collaudo di origine')
    need(all(base.get(k) == 'PASS' for k in ('technical', 'disagreement', 'web_sources')), 'collaudo di origine incompleto')
    need(any(t.get('id') == 'local-regressions' and t.get('origin') == 'runner' and t.get('exit_code') == 0
             and t.get('code_commit') == old_commit for t in base.get('executed_tests', [])), 'test locali non legati alla revisione')
    folder = 'ops/evidence/' + base_run + '/'
    for name in BASE_EVIDENCE:
        item = files.json(folder + name + '.json')
        need(item.get('origin') == 'runner' and item.get('exit_code') == 0 and item.get('command'), 'prova runner non valida: ' + name)
    # Only an interrupted T07 can be replaced: a graded failure is never overridden.
    interrupted = files.json(folder + 'strategy-benchmark.json')
    first = files.json('ops/runs/' + base_run + '-benchmark/strategy.receipt.json')
    need(interrupted.get('exit_code') != 0 and interrupted.get('stderr', '').startswith(LIMIT_MESSAGE)
         and first.get('status') == 'rate_limited', 'T07 di origine non interrotto dal limite d’uso')
    for project, suffix, status in (('project-alpha', 'project-alpha', 'completed'), ('project-beta', 'project-beta', 'completed'),
                                    ('project-alpha', 'disagreement', 'blocked')):
        run_id = base_run + '-' + suffix
        state = files.json(f'ops/runtime/{project}/{run_id}/state.json')
        stages = ('strategy', 'execution', 'review') if status == 'completed' else ('strategy', 'execution')
        need(state['status'] == status and state['commit'] == old_commit and state['baseline'] == old
             and tuple(state['accepted']) == stages, 'checkpoint incompatibile: ' + run_id)
        for accepted in state['accepted'].values():
            verify_artifacts(files.root, accepted['artifacts'])
            files.update(accepted['artifacts'])
        attempts = f'projects/{project}/.installation/{run_id}/attempt-0-0/'
        for stage in ('strategy', 'execution', 'review'):
            check_receipt(files, attempts + stage + '.receipt.json')
    result = files.json(f'projects/project-alpha/.installation/{base_run}-disagreement/disagreement-result.json')
    need(result.get('status') == 'PASS' and result.get('automatic_corrections') == 0, 'disaccordo non provato')
    web = f'ops/runs/{base_run}-web/'
    check_receipt(files, web + 'execution.receipt.json')
    result = files.json(web + 'result.json')
    need(result.get('status') == 'PASS' and result.get('sources'), 'fonte web non provata')
    for source in result['sources']:
        verify_artifacts(files.root, {path: source['sha256'][key] for key, path in source['files'].items()})
        files.update({path: source['sha256'][key] for key, path in source['files'].items()})


def check_no_other_grade(files, proof_run, first_receipt):
    keys = ('input_sha256', 'output_schema_sha256', 'instructions_sha256')
    for path in sorted((files.root / 'ops/runs').glob('*-benchmark')):
        other = path.relative_to(files.root).as_posix()
        if path.name == proof_run + '-benchmark':
            continue
        receipt = files.json(other + '/strategy.receipt.json')
        if all(receipt.get(k) == first_receipt[k] for k in keys):
            need(receipt.get('status') == 'rate_limited' and not (path / 'result.json').exists()
                 and not (path / 'review.receipt.json').exists(),
                 'altro tentativo sullo stesso input non interrotto dal limite: ' + other)


def check_benchmark(files, proof_run, pin):
    root = files.root
    evidence = files.json(f'ops/evidence/{proof_run}/strategy-benchmark.json')
    need(evidence.get('origin') == 'runner' and evidence.get('exit_code') == 0 and evidence.get('orca_terminal')
         and evidence.get('command', [])[1:] == [str(root / 'ops/runner.py'), 'benchmark', '--run-id', proof_run],
         'comando del benchmark non valido')
    folder = f'ops/runs/{proof_run}-benchmark/'
    receipts, outputs = {}, {}
    for role, schema in (('strategy', 'ops/schemas/strategy.json'), ('review', 'ops/schemas/assessment.json')):
        receipt = check_receipt(files, folder + role + '.receipt.json')
        need((receipt.get('role'), receipt.get('provider'), receipt.get('model'), receipt.get('effort'), receipt.get('research'))
             == (role, 'codex', 'gpt-6.2-astra', 'high', False), 'ruolo, modello o effort diversi: ' + role)
        need(receipt.get('output_schema_sha256') == pin['manifest'][schema]
             and receipt.get('instructions_sha256') == pin['manifest']['ops/agent-instructions.md'], 'schema o istruzioni diversi: ' + role)
        need(receipt.get('argv') == bridge.command('codex', 'gpt-6.2-astra', 'high', False, root / schema),
             'permessi o argomenti CLI diversi: ' + role)
        need(receipt.get('orca_terminal') == evidence['orca_terminal']
             and evidence['started_at'] <= receipt['started_at'] <= receipt['finished_at'] <= evidence['finished_at'],
             'ricevuta non appartiene al comando registrato: ' + role)
        outputs[role] = files.text(folder + role + '.txt')
        try:
            jsonschema.Draft202012Validator(json.loads((root / schema).read_text())).validate(json.loads(outputs[role]))
        except jsonschema.ValidationError as error:
            raise GateError('Import rifiutato: risposta non conforme allo schema: ' + error.message) from error
        events = [json.loads(line) for line in files.text(folder + role + '.events.jsonl').splitlines() if line.strip()]
        items = [e['item'] for e in events if e['type'] == 'item.completed']
        need([e.get('thread_id') for e in events if e['type'] == 'thread.started'] == [receipt['session_id']]
             and any(e['type'] == 'turn.completed' for e in events)
             and not any(e['type'] in ('error', 'turn.failed') for e in events)
             and '\n'.join(i['text'] for i in items if i['type'] == 'agent_message') == outputs[role],
             'eventi CLI incoerenti: ' + role)
        need(all(i['type'] in ('agent_message', 'reasoning') or (i['type'] == 'error' and i.get('message', '').startswith(
            'Under-development features enabled:')) for i in items), 'uso di strumenti nel benchmark: ' + role)
        receipts[role] = receipt
    need(receipts['strategy']['session_id'] != receipts['review']['session_id'], 'review non indipendente')

    # Re-run the pinned benchmark criteria on the recorded answers: same prompts or refusal.
    def replay(target, role, provider, prompt, model, effort, **unused):
        need(Path(target) == root / folder and bridge.digest(prompt) == receipts[role]['input_sha256'],
             'prompt diverso dal benchmark del pin: ' + role)
        return outputs[role], receipts[role]

    with patch.object(runner, 'call', replay), patch.object(runner, 'save'):
        report = runner.benchmark(proof_run)
    need(report == files.json(folder + 'result.json') == json.loads(evidence['stdout']), 'esito ricalcolato diverso da quello registrato')
    need(report['status'] == 'PASS', 'benchmark non superato')
    check_no_other_grade(files, proof_run, receipts['strategy'])
    return report


def import_benchmark(root, base_run, proof_run):
    root = Path(root).resolve()
    for run_id in (base_run, proof_run):
        need(run_id and all(c.isalnum() or c in '_.-' for c in run_id), 'run ID non valido')
    pin = json.loads((root / 'ops/installation.json').read_text())
    verify_git_baseline(root, pin['manifest'], pin['commit'])
    files = Inventory(root)
    base = files.json(f'ops/evidence/{base_run}/acceptance.json')
    need(base.get('run_id') == base_run, 'collaudo di origine diverso')
    need(base.get('contract_version') == pin.get('contract_version') == runner.CONTRACT_VERSION, 'versione contratto incompatibile')
    # A newer collaudo owns the gate: its verdicts are never overridden by an older base run.
    gate = root / 'ops/evidence/acceptance.json'
    need(not gate.exists() or json.loads(gate.read_text()).get('run_id') == base_run,
         'il gate appartiene a un altro collaudo')
    old_commit = base['installation_commit']
    old, changed = check_compatibility(root, old_commit, base['mandate_hash'], pin)
    check_base(files, base, base_run, old_commit, old)
    benchmark = check_benchmark(files, proof_run, pin)

    record_path = f'ops/evidence/{proof_run}/import.json'
    record = {'origin': 'import_proof', 'proof': 'T07', 'base_run': base_run, 'proof_run': proof_run,
              'evidence_commit': old_commit, 'installation_commit': pin['commit'], 'changed_pinned_files': changed,
              'verified_files_sha256': dict(sorted(files.items()))}
    accepted = dict(base, strategy=benchmark['status'], tests=dict(base['tests'], T07=benchmark['status']),
                    benchmark=benchmark, installation_commit=pin['commit'], mandate_hash=mandate_hash(pin['manifest']),
                    evidence_commit=old_commit, imports=[record_path], installation_status='READY_FOR_PILOT')
    runner.require_ready(pin, accepted)
    bridge.save(root / record_path, record)
    bridge.save(root / 'ops/evidence/acceptance.json', accepted)
    return accepted


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('proof', choices=['benchmark'])
    parser.add_argument('--base-run', required=True)
    parser.add_argument('--proof-run', required=True)
    args = parser.parse_args()
    accepted = import_benchmark(bridge.ROOT, args.base_run, args.proof_run)
    runner.export_memory()
    print(accepted['installation_status'] + ': ' + accepted['installation_commit'])


if __name__ == '__main__':
    try:
        main()
    except (GateError, ValueError, KeyError, OSError) as error:
        raise SystemExit('BLOCKED: ' + str(error))
