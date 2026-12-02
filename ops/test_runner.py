"""Synthetic integration tests use the same stage function as the Orca entry point."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import runner
import check_install
from bridge import RateLimitError
from gates import GateError, RunState, mandate_hash


class RunnerTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.folder = self.root / 'projects/project-alpha/fixture'
        self.folder.mkdir(parents=True)
        self.root_patch = patch.object(runner, 'ROOT', self.root)
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)
        self.receipt = {'role': 'strategy', 'session_id': 'synthetic-strategy'}
        (self.root / 'ops').mkdir(exist_ok=True)
        (self.root / 'ops/installation.json').write_text(json.dumps({'commit': 'fixture', 'manifest': {}}))
        baseline_patch = patch.object(runner, 'verify_git_baseline')
        baseline_patch.start()
        self.addCleanup(baseline_patch.stop)

    def stage(self, state, check=lambda data, receipt: None, paths=()):
        return runner.execute_stage(state, 'strategy', 'original synthetic input', 'codex',
                                    self.folder, 'fixture-model', 'low', check, paths)

    def test_T04_actual_stage_rate_limit_then_resume_keeps_accepted(self):
        with RunState(self.root, 'project-alpha', 'rate-test') as state:
            with patch.object(runner, 'call', side_effect=RateLimitError('synthetic quota')) as api:
                with self.assertRaises(RateLimitError):
                    self.stage(state)
                self.assertEqual(state.data['status'], 'rate_limited')
                with self.assertRaises(GateError):
                    self.stage(state)
                self.assertEqual(api.call_count, 1)
            state.resume()
            with patch.object(runner, 'call', return_value=('{"synthetic":true}', self.receipt)) as api:
                self.stage(state)
                self.assertTrue(self.stage(state)['synthetic'])
                self.assertEqual(api.call_count, 1)
        persisted = json.loads(state.path.read_text())
        self.assertIn('strategy', persisted['accepted'])

    def test_T04_two_failed_corrections_block_real_stage_calls(self):
        def reject(data, receipt):
            raise GateError('synthetic rejected criterion')
        with RunState(self.root, 'project-alpha', 'correction-test') as state:
            with patch.object(runner, 'call', return_value=('{}', self.receipt)) as api:
                for unused in range(3):
                    with self.assertRaises(GateError):
                        self.stage(state, reject)
                with self.assertRaises(GateError):
                    self.stage(state, reject)
                self.assertEqual(api.call_count, 3)
                self.assertEqual(state.data['status'], 'blocked')

    def test_T03_artifact_in_accepted_manifest_cannot_change_after_crash(self):
        path = self.folder / 'ARTIFACT.md'
        path.write_text('original synthetic artifact')
        with RunState(self.root, 'project-alpha', 'artifact-test') as state:
            with patch.object(runner, 'call', return_value=('{}', self.receipt)):
                self.stage(state, paths=('ARTIFACT.md',))
            path.write_text('altered after accepted stage')
            with self.assertRaises(GateError):
                self.stage(state)

    def test_T05_ready_requires_current_installation_and_all_essential_tests(self):
        pin = {'commit': 'synthetic-commit', 'manifest': {'synthetic': 'hash'}}
        report = {'technical': 'PASS', 'strategy': 'PASS', 'disagreement': 'PASS', 'web_sources': 'PASS', 'installation_commit': pin['commit'],
                  'mandate_hash': mandate_hash(pin['manifest']),
                  'tests': {f'T{i:02}': 'PASS' for i in range(1, 8)}}
        runner.require_ready(pin, report)
        for field in ('technical', 'strategy', 'disagreement', 'web_sources', 'installation_commit', 'mandate_hash'):
            with self.subTest(field=field), self.assertRaises(GateError):
                runner.require_ready(pin, dict(report, **{field: 'stale'}))
        with self.assertRaises(GateError):
            runner.require_ready(pin, dict(report, tests={'T01': 'PASS'}))

    def test_exact_quote_uses_original_decoded_text_and_rejects_invention(self):
        result = {'briefing': 'Una citazione con "virgolette" e nuova\nriga', 'number': 42}
        self.assertTrue(runner.quoted_in_output('"virgolette" e nuova\nriga', result))
        self.assertFalse(runner.quoted_in_output('fonte inventata', result))

    def test_real_disagreement_result_blocks_and_never_promotes_review(self):
        attempt = self.folder / 'attempt-0-0'
        attempt.mkdir()
        review = {'recommendation': 'REJECT', 'criteria': [{'id': c, 'pass': c != 'C4', 'quote': '2+2=5', 'reason': 'synthetic check'} for c in ('C1','C2','C3','C4')],
                  'findings': [{'criterion_id': 'C4', 'evidence': '2+2=5',
                                                 'severity': 'high', 'remedy': 'Use original 2+2=4'}]}
        (attempt / 'review.txt').write_text(json.dumps(review))
        (attempt / 'review.receipt.json').write_text(json.dumps({'session_id': 'synthetic-review', 'status': 'completed'}))
        for stage in ('strategy', 'execution'):
            (attempt / (stage + '.receipt.json')).write_text(json.dumps({'session_id': 'synthetic-' + stage, 'status': 'completed'}))
        with RunState(self.root, 'project-alpha', 'disagreement-test') as state:
            state.data['accepted'] = {s: {'receipt': {'session_id': 'synthetic-' + s}} for s in ('strategy', 'execution')}
            with patch.object(runner, 'verify_baseline'):
                result = runner.disagreement_result(state, self.folder, '2+2=5', {})
            self.assertEqual(result['gate_outcome'], 'BLOCKED_DISAGREEMENT')
            self.assertEqual(state.data['status'], 'blocked')
            self.assertNotIn('review', state.data['accepted'])
            with patch.object(runner, 'call') as api:
                with self.assertRaises(GateError):
                    runner.execute_stage(state, 'review', 'same original', 'codex', self.folder,
                                         'fixture-model', 'high', lambda *args: None)
                api.assert_not_called()

    def test_disagreement_test_does_not_accept_a_passing_reviewer(self):
        attempt = self.folder / 'attempt-0-0'
        attempt.mkdir()
        (attempt / 'review.txt').write_text(json.dumps({'recommendation': 'ACCEPT', 'findings': []}))
        (attempt / 'review.receipt.json').write_text(json.dumps({'session_id': 'synthetic-review', 'status': 'completed'}))
        with RunState(self.root, 'project-alpha', 'false-disagreement') as state:
            state.data['accepted'] = {s: {'receipt': {'session_id': 'synthetic-' + s}} for s in ('strategy', 'execution')}
            with self.assertRaises(GateError):
                runner.disagreement_result(state, self.folder, '2+2=5', {})
            (attempt / 'review.txt').write_text(json.dumps({'recommendation': 'REJECT',
                'findings': [{'criterion_id': 'C4', 'evidence': 'invented', 'severity': 'high', 'remedy': 'change'}]}))
            with self.assertRaises(GateError):
                runner.disagreement_result(state, self.folder, '2+2=5', {})

    def test_account_read_keeps_only_plan_and_rejects_other_authentication(self):
        for account, allowed in (({'type': 'chatgpt', 'planType': 'plus', 'email': 'synthetic@example.invalid'}, True),
                                 ({'type': 'apiKey', 'planType': None}, False)):
            process = Mock()
            process.stdout = iter([json.dumps({'id': 2, 'result': {'account': account}})])
            with patch('check_install.subprocess.Popen', return_value=process):
                if allowed:
                    self.assertEqual(check_install.codex_plan(), {'type': 'chatgpt', 'planType': 'plus'})
                else:
                    with self.assertRaises(ValueError):
                        check_install.codex_plan()
            process.terminate.assert_called_once()


if __name__ == '__main__':
    unittest.main()
