"""Synthetic evidence only: accepted import plus every refusal that protects the gate."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import bridge
import import_proof
import runner
from gates import CANONICAL_FILES, GateError, baseline, mandate_hash

REPO = Path(__file__).resolve().parents[1]
GOV = REPO / 'tests/governance'  # synthetic stand-ins for the governance files that are not published
BASE, PROOF = 'synthetic-base', 'synthetic-proof'


class ImportProofTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        names = set(CANONICAL_FILES) - import_proof.IMPORTER_FILES
        names.update(p.relative_to(base).as_posix() for base in (REPO, GOV) for p in (base / 'studio').glob('*') if p.is_file())
        names.update(f'projects/{p}/BRIEF.md' for p in ('project-alpha', 'project-beta'))
        for name in names:
            source = next((b / name for b in (REPO, GOV) if (b / name).is_file()), None)
            if source:
                self.write(name, source.read_text())
        gates = (self.root / 'ops/gates.py').read_text()
        before = gates
        for name in import_proof.IMPORTER_FILES:
            before, count = re.subn(r',\s*"' + re.escape(name) + '"', '', before)
            self.assertEqual(count, 1)
        self.write('ops/gates.py', before)
        subprocess.run(['git', 'init', '-q'], cwd=self.root, check=True)
        self.old = self.commit('old')
        self.old_manifest = baseline(self.root)
        for target in (runner, bridge):
            item = patch.object(target, 'ROOT', self.root)
            item.start()
            self.addCleanup(item.stop)
        self.build_base()
        self.write('ops/gates.py', gates)
        for name in import_proof.IMPORTER_FILES:
            shutil.copy2(REPO / name, self.root / name)
        self.grade = {'scores': [{'id': i, 'score': 2, 'quote': 'SYNTHETIC', 'reason': 'SYNTHETIC'} for i in range(1, 7)],
                      'automatic_failure': False, 'failure_reasons': [], 'limitations': 'SYNTHETIC'}

    def write(self, name, value):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value if isinstance(value, str) else json.dumps(value))

    def commit(self, message):
        subprocess.run(['git', 'add', '-A', '.'],
                       cwd=self.root, check=True)
        subprocess.run(['git', '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                        'commit', '-qm', message], cwd=self.root, check=True)
        return subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=self.root, text=True).strip()

    def receipt(self, stem, output='SYNTHETIC', **extra):
        self.write(stem + '.input.txt', 'SYNTHETIC input')
        self.write(stem + '.txt', output)
        self.write(stem + '.receipt.json', dict(status='completed', exit_code=0, api_spend_usd=0,
                                                input_sha256=bridge.digest('SYNTHETIC input'),
                                                output_sha256=bridge.digest(output), **extra))

    def build_base(self):
        evidence = f'ops/evidence/{BASE}/'
        for name in import_proof.BASE_EVIDENCE:
            self.write(evidence + name + '.json', {'origin': 'runner', 'exit_code': 0, 'command': ['SYNTHETIC']})
        self.write(evidence + 'strategy-benchmark.json',
                   {'exit_code': 1, 'stderr': import_proof.LIMIT_MESSAGE + ' CLI'})
        tests = {f'T{i:02}': 'PASS' for i in range(1, 9)}
        tests['T07'] = 'FAIL'
        self.base = {'run_id': BASE, 'contract_version': 2, 'installation_commit': self.old,
                     'mandate_hash': mandate_hash(self.old_manifest), 'tests': tests, 'technical': 'PASS',
                     'strategy': 'FAIL', 'disagreement': 'PASS', 'web_sources': 'PASS',
                     'executed_tests': [{'id': 'local-regressions', 'origin': 'runner', 'exit_code': 0,
                                         'code_commit': self.old}]}
        self.write(evidence + 'acceptance.json', self.base)
        for project, suffix in (('project-alpha', 'project-alpha'), ('project-beta', 'project-beta'), ('project-alpha', 'disagreement')):
            run_id = BASE + '-' + suffix
            folder = f'projects/{project}/.installation/{run_id}/'
            accepted = {}
            for stage in ('strategy', 'execution', 'review'):
                self.receipt(folder + 'attempt-0-0/' + stage)
                if stage == 'review' and suffix == 'disagreement':
                    continue
                path = folder + 'attempt-0-0/' + stage + '.txt'
                accepted[stage] = {'artifacts': {path: hashlib.sha256((self.root / path).read_bytes()).hexdigest()}}
            self.write(f'ops/runtime/{project}/{run_id}/state.json',
                       {'status': 'blocked' if suffix == 'disagreement' else 'completed', 'commit': self.old,
                        'baseline': self.old_manifest, 'accepted': accepted})
        self.write(f'projects/project-alpha/.installation/{BASE}-disagreement/disagreement-result.json',
                   {'status': 'PASS', 'automatic_corrections': 0})
        web = f'ops/runs/{BASE}-web/'
        self.receipt(web + 'execution')
        self.write(web + 'proof.txt', 'SYNTHETIC')
        self.write(web + 'result.json', {'status': 'PASS', 'sources': [
            {'files': {'text': web + 'proof.txt'}, 'sha256': {'text': bridge.digest('SYNTHETIC')}}]})
        self.write(f'ops/runs/{BASE}-benchmark/strategy.receipt.json', {'status': 'rate_limited'})

    def pin(self):
        commit = self.commit('new')
        self.write('ops/installation.json', {'commit': commit, 'contract_version': 2, 'manifest': baseline(self.root)})
        return commit

    def run_proof(self):
        strategy = {'briefing': 'SYNTHETIC', 'decision': 'INSUFFICIENT_DATA', 'rationale': 'SYNTHETIC',
                    'next_task': {'objective': 'SYNTHETIC', 'allowed_actions': ['a'], 'criteria': ['b'],
                                  'stop_conditions': ['c']}}
        payloads = {'strategy': strategy, 'review': self.grade}

        def fake(folder, role, provider, prompt, model, effort, output_schema):
            stem = (folder / role).relative_to(self.root).as_posix()
            output = json.dumps(payloads[role])
            self.receipt(stem, output)
            self.write(stem + '.input.txt', prompt)
            receipt = json.loads((self.root / (stem + '.receipt.json')).read_text())
            receipt.update(role=role, provider=provider, model=model, effort=effort, research=False,
                           input_sha256=bridge.digest(prompt), session_id='synthetic-' + role,
                           orca_terminal='synthetic-terminal', started_at=2, finished_at=3,
                           output_schema_sha256=hashlib.sha256(output_schema.read_bytes()).hexdigest(),
                           instructions_sha256=hashlib.sha256((self.root / 'ops/agent-instructions.md').read_bytes()).hexdigest(),
                           argv=bridge.command(provider, model, effort, False, output_schema))
            self.write(stem + '.receipt.json', receipt)
            self.write(stem + '.events.jsonl', '\n'.join(map(json.dumps, [
                {'type': 'thread.started', 'thread_id': 'synthetic-' + role},
                {'type': 'item.completed', 'item': {'type': 'agent_message', 'text': output}},
                {'type': 'turn.completed'}])))
            return output, receipt

        with patch.object(runner, 'call', fake):
            report = runner.benchmark(PROOF)
        self.write(f'ops/evidence/{PROOF}/strategy-benchmark.json', {
            'origin': 'runner', 'exit_code': 0, 'orca_terminal': 'synthetic-terminal', 'started_at': 1, 'finished_at': 4,
            'command': ['python', str(self.root / 'ops/runner.py'), 'benchmark', '--run-id', PROOF],
            'stdout': json.dumps(report)})

    def refused(self, message):
        with self.assertRaisesRegex(GateError, message):
            import_proof.import_benchmark(self.root, BASE, PROOF)
        self.assertFalse((self.root / 'ops/evidence/acceptance.json').exists())

    def edit(self, name, **values):
        self.write(name, dict(json.loads((self.root / name).read_text()), **values))

    def test_compatible_proof_opens_gate_without_touching_original_verdicts(self):
        commit = self.pin()
        self.run_proof()
        original = (self.root / f'ops/evidence/{BASE}/acceptance.json').read_bytes()
        accepted = import_proof.import_benchmark(self.root, BASE, PROOF)
        self.assertEqual((accepted['installation_status'], accepted['tests']['T07'], accepted['installation_commit'],
                          accepted['evidence_commit']), ('READY_FOR_PILOT', 'PASS', commit, self.old))
        self.assertEqual((self.root / f'ops/evidence/{BASE}/acceptance.json').read_bytes(), original)

    def test_changed_pinned_file_is_incompatible(self):
        self.write('ops/runner.py', (self.root / 'ops/runner.py').read_text() + '\n# changed\n')
        self.pin()
        self.run_proof()
        self.refused('file incompatibili: ops/runner.py')

    def test_changed_gate_logic_is_incompatible(self):
        self.write('ops/gates.py', (self.root / 'ops/gates.py').read_text().replace('count >= 3', 'count >= 30'))
        self.pin()
        self.run_proof()
        self.refused('logica dei gate cambiata')

    def test_tampering_failed_grade_and_wrong_model_are_refused(self):
        self.pin()
        self.run_proof()
        folder = f'ops/runs/{PROOF}-benchmark/'
        self.edit(folder + 'review.receipt.json', model='other-model')
        self.refused('modello o effort')
        self.run_proof()
        self.write(folder + 'review.txt', json.dumps(self.grade, indent=1))
        self.refused('hash ricevuta errato')
        self.run_proof()
        self.edit(folder + 'result.json', total=11)
        self.refused('esito ricalcolato diverso')
        self.grade['scores'][0]['score'] = 0
        self.run_proof()
        self.refused('benchmark non superato')

    def test_graded_attempts_cannot_be_cherry_picked(self):
        self.pin()
        self.run_proof()
        first = json.loads((self.root / f'ops/runs/{PROOF}-benchmark/strategy.receipt.json').read_text())
        self.write('ops/runs/synthetic-other-benchmark/strategy.receipt.json', first)
        self.refused('altro tentativo')

    def test_graded_origin_failure_and_altered_base_proof_are_refused(self):
        self.pin()
        self.run_proof()
        self.edit(f'ops/evidence/{BASE}/strategy-benchmark.json', stderr='')
        self.refused('non interrotto dal limite')
        self.edit(f'ops/evidence/{BASE}/strategy-benchmark.json', stderr=import_proof.LIMIT_MESSAGE)
        self.write(f'ops/runs/{BASE}-web/proof.txt', 'ALTERED')
        self.refused('hash artefatti alterato')

    def test_newer_gate_and_tool_use_are_refused(self):
        self.pin()
        self.run_proof()
        gate = 'ops/evidence/acceptance.json'
        newer = {'run_id': 'synthetic-newer', 'technical': 'FAIL'}
        self.write(gate, newer)
        with self.assertRaisesRegex(GateError, 'altro collaudo'):
            import_proof.import_benchmark(self.root, BASE, PROOF)
        self.assertEqual(json.loads((self.root / gate).read_text()), newer)
        (self.root / gate).unlink()
        events = self.root / f'ops/runs/{PROOF}-benchmark/review.events.jsonl'
        events.write_text(events.read_text() + '\n' + json.dumps(
            {'type': 'item.completed', 'item': {'type': 'command_execution'}}))
        self.refused('uso di strumenti')

    def declare(self, name):
        self.write('ops/compatibility.json', {'files': {name: hashlib.sha256((self.root / name).read_bytes()).hexdigest()}})

    def test_declared_exact_hash_is_accepted_but_protected_definitions_are_not(self):
        runner_source = (self.root / 'ops/runner.py').read_text()
        self.write('ops/runner.py', runner_source + '\n# declared change\n')
        self.declare('ops/runner.py')
        self.pin()
        self.run_proof()
        self.assertEqual(import_proof.import_benchmark(self.root, BASE, PROOF)['installation_status'], 'READY_FOR_PILOT')
        (self.root / 'ops/evidence/acceptance.json').unlink()
        self.write('ops/runner.py', runner_source.replace("MODE = 'codex_explicit_fallback'", "MODE = 'altered'"))
        self.declare('ops/runner.py')
        self.pin()
        self.refused('definizioni protette cambiate')

    def test_policy_change_is_refused_even_when_declared(self):
        self.write('studio/policy.json', (self.root / 'studio/policy.json').read_text() + '\n')
        self.declare('studio/policy.json')
        self.pin()
        self.refused('mandato, policy')


if __name__ == '__main__':
    unittest.main()
