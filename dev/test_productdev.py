"""Deterministic tests: real git, real sandbox, simulated GPT. No model call, no quota."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import core
import productdev as pd
import safety
from core import GateError, RateLimitError

PY = '/usr/bin/python3'
GOOD = 'def add(a, b):\n    return a + b\n'


def sh(cwd, *args):
    subprocess.run(args, cwd=cwd, check=True, capture_output=True)


def commit(cwd, name, text):
    (Path(cwd) / name).parent.mkdir(parents=True, exist_ok=True)
    (Path(cwd) / name).write_text(text)
    sh(cwd, 'git', 'add', '-A')
    sh(cwd, 'git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', 'commit', '-qm', name)


def verdict(quote='return a + b', recommendation='ACCEPT', ok=True, findings=()):
    return {'recommendation': recommendation, 'findings': list(findings),
            'criteria': [{'id': i, 'pass': ok, 'quote': quote, 'reason': 'sintetico'} for i in ('C0', 'C1')]}


def finding(severity, blocking='none'):
    return {'criterion_id': 'C1', 'evidence': 'return a + b', 'severity': severity, 'remedy': 'r',
            'blocking_reason': blocking, 'source_urls': []}


CONSULT = {'answer': 'a', 'alternatives': [], 'recommendation': 'fare poco', 'risks': [], 'open_questions': ['q']}


class Base(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name).resolve()
        self.repo, self.tree = self.tmp / 'repo', self.tmp / 'tree'
        self.repo.mkdir()
        sh(self.repo, 'git', 'init', '-q', '-b', 'main')
        commit(self.repo, 'calc.py', 'def add(a, b):\n    return a - b\n')
        sh(self.repo, 'git', 'worktree', 'add', '-q', '-b', 'work', str(self.tree))
        self.answers, self.prompts = [], []
        for item in (patch.dict(os.environ, {'PRODUCTDEV_STATE': str(self.tmp / 'state')}),
                     patch.object(core, 'authenticate', return_value={'synthetic': True}),
                     patch.object(core, 'call', side_effect=self.fake_call),
                     patch.object(pd, 'verify_pin')):
            item.start()
            self.addCleanup(item.stop)
        pd.project('demo', self.repo, profile='STRICT')  # the certified behaviour: every change is reviewed
        for scope in ('consult', 'develop'):
            pd.authorize('demo', scope, pd.authorize('demo', scope)['confirm_code'])
        pd.note('demo', 'request', 'La somma deve sommare.')

    def set_profile(self, profile):
        """The owner's decision: lowering a project's rigor needs the owner's code."""
        out = pd.project('demo', profile=profile)
        if isinstance(out, dict) and out.get('needs_owner'):
            pd.project('demo', profile=profile, confirm=out['confirm_code'])

    def fake_call(self, folder, role, provider, prompt, model, effort, output_schema=None):
        self.prompts.append(prompt)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return json.dumps(answer), {'usage': {}, 'session_id': 's'}

    def new_run(self, level='S', plan=None, test='import calc; assert calc.add(2, 2) in (0, 4)'):
        spec = {'request': 'La somma deve sommare.', 'level': level, 'brief': 'Correggere add.',
                'criteria': ['add somma i due valori'], 'tests': [[PY, '-B', '-c', test]], 'setup': [],
                'setup_network': False, 'base': 'main', 'plan': plan, 'ui': None}
        (self.tmp / 'spec.json').write_text(json.dumps(spec))
        made = pd.new_dev('demo', self.tmp / 'spec.json')
        pd.approve('demo', made['run'], made['confirm_code'])
        return made['run']

    def verify(self, run):
        return pd.verify('demo', run, self.tree)

    def state(self, run):
        return pd.status('demo', run)


class Gates(Base):
    def test_good_delivery(self):
        run = self.new_run()
        self.assertTrue(self.verify(run)['baseline'])
        commit(self.tree, 'calc.py', GOOD)
        self.assertEqual(self.verify(run)['status'], 'verified')
        self.answers = [verdict()]
        self.assertEqual(pd.review('demo', run, self.tree)['status'], 'completed')
        self.assertIn('completed', (Path(self.state(run)['folder']) / 'DELIVERY.md').read_text())
        self.assertEqual(pd.close('demo', run, 'rejected')['status'], 'owner_rejected')

    def test_layout_measure_is_quotable_evidence_for_the_reviewer(self):
        run = self.new_run()
        self.verify(run)
        commit(self.tree, 'calc.py', GOOD)
        self.verify(run)
        steps = [{'action': 'expect', 'ok': True, 'detail': 'Ciao'},
                 {'action': 'fit', 'ok': True, 'detail': 'larghezza scorrevole 390 px, viewport 390 px'},
                 {'action': 'fit', 'ok': False, 'detail': 'Scorrimento orizzontale: larghezza 620 px'}]
        with pd.open_run('demo', run, 'develop') as state:
            state.data['verified'][-1]['ui'] = {'mode': 'app', 'steps': steps, 'console_errors': [], 'requests': [],
                                                'passed': False, 'screenshots': []}
            state.save()
            _, artifact, _ = pd.review_packet(state, pd.approved_spec(state), self.tree, 'HEAD')
        self.assertIn('BROWSER layout senza scorrimento orizzontale: larghezza scorrevole 390 px, viewport 390 px', artifact)
        self.assertNotIn('620', artifact)  # a failed measure is never evidence

    def test_low_notes_do_not_block_but_security_does(self):
        run = self.new_run()
        self.verify(run)
        commit(self.tree, 'calc.py', GOOD)
        self.verify(run)
        self.answers = [verdict(findings=[finding('low')])]
        self.assertEqual(pd.review('demo', run, self.tree)['status'], 'completed_with_notes')
        other = self.new_run()
        self.verify_other(other)
        self.answers = [verdict(findings=[finding('low', 'security')])]
        self.assertEqual(pd.review('demo', other, self.tree)['status'], 'changes_requested')

    def verify_other(self, run):
        head = safety.git(self.tree, 'rev-parse', 'HEAD').strip()
        sh(self.tree, 'git', 'checkout', '-q', '--detach', 'main')
        self.verify(run)
        sh(self.tree, 'git', 'checkout', '-q', head)
        self.verify(run)

    def test_red_tests_block_review_and_corrections_stop_at_two(self):
        run = self.new_run(test='import calc; assert calc.add(2, 2) == 99')
        self.verify(run)
        for number in range(3):
            commit(self.tree, 'calc.py', GOOD + f'# {number}\n')
            result = self.verify(run)
            self.assertEqual(result['corrections'], number)
            if number < 2:
                with self.assertRaisesRegex(GateError, 'test verdi'):
                    pd.review('demo', run, self.tree)
        self.assertEqual(result['status'], 'delivered_not_approved')
        commit(self.tree, 'calc.py', GOOD)
        with self.assertRaisesRegex(GateError, 'non ammessa'):
            self.verify(run)
        self.assertEqual(self.prompts, [])

    def test_rejected_reviews_stop_after_two_corrections(self):
        run = self.new_run()
        self.verify(run)
        self.answers = [verdict(recommendation='REVISE') for _ in range(3)]
        for number in range(3):
            commit(self.tree, 'calc.py', GOOD + f'# {number}\n')
            self.verify(run)
            status = pd.review('demo', run, self.tree)['status']
        self.assertEqual(status, 'delivered_not_approved')
        self.assertEqual(len(self.prompts), 3)

    def test_changed_spec_voids_approval(self):
        run = self.new_run()
        path = Path(self.state(run)['folder']) / 'spec.json'
        path.write_text(path.read_text().replace('add somma', 'qualsiasi cosa'))
        with self.assertRaisesRegex(GateError, 'cambiata'):
            self.verify(run)

    def test_quoting_the_requirement_is_not_evidence(self):
        run = self.new_run()
        self.verify(run)
        commit(self.tree, 'calc.py', GOOD)
        self.verify(run)
        self.answers = [verdict(quote='add somma i due valori')]
        with self.assertRaisesRegex(GateError, 'Citazione'):
            pd.review('demo', run, self.tree)
        self.assertEqual(self.state(run)['status'], 'verified')

    def test_same_commit_baseline_and_dirty_tree_are_refused(self):
        run = self.new_run(test='raise SystemExit(1)')
        commit(self.tree, 'calc.py', GOOD)
        with self.assertRaisesRegex(GateError, 'baseline'):
            self.verify(run)
        sh(self.tree, 'git', 'checkout', '-q', '--detach', 'main')
        self.verify(run)
        sh(self.tree, 'git', 'checkout', '-q', 'work')
        self.verify(run)
        with self.assertRaisesRegex(GateError, 'già verificato'):
            self.verify(run)
        (self.tree / 'stray.txt').write_text('x')
        with self.assertRaisesRegex(GateError, 'non pulito'):
            self.verify(run)
        with self.assertRaisesRegex(GateError, 'checkout principale'):
            pd.verify('demo', run, self.repo)

    def test_risky_path_forces_level_m_before_any_call(self):
        run = self.new_run()
        self.verify(run)
        commit(self.tree, 'auth/login.py', GOOD)
        self.verify(run)
        with self.assertRaisesRegex(GateError, 'run M'):
            pd.review('demo', run, self.tree)
        self.assertEqual(self.prompts, [])

    def test_level_m_needs_a_completed_plan(self):
        with self.assertRaisesRegex(GateError, 'plan'):
            self.new_run('M')
        self.answers = [CONSULT]
        plan = pd.consult('demo', 'plan', 'Piano?')['run']
        self.assertTrue(self.new_run('M', plan))


class Privacy(Base):
    def test_secret_and_sensitive_files_never_leave(self):
        commit(self.repo, 'config.py', 'API_KEY = "abcd1234abcd1234abcd"\n')
        commit(self.repo, '.env', 'X=1\n')
        for files in (['config.py'], ['.env'], ['../outside']):
            with self.assertRaises(GateError):
                pd.consult('demo', 'audit', 'Controlla', files)
        self.assertEqual(self.prompts, [])

    def test_secret_in_diff_blocks_review(self):
        run = self.new_run()
        self.verify(run)
        commit(self.tree, 'calc.py', GOOD + 'TOKEN = "ghp_' + 'a' * 36 + '"\n')
        self.verify(run)
        with self.assertRaisesRegex(GateError, 'segreto'):
            pd.review('demo', run, self.tree)
        self.assertEqual(self.prompts, [])

    def test_no_consent_no_call_and_projects_are_isolated(self):
        pd.project('other')
        pd.note('other', 'request', 'Idea riservata ZZZ')
        with self.assertRaisesRegex(GateError, 'Autorizzazione'):
            pd.consult('other', 'strategy', 'Che ne pensi?')
        self.answers = [CONSULT]
        pd.consult('demo', 'strategy', 'Che ne pensi?')
        self.assertNotIn('ZZZ', self.prompts[0])
        with self.assertRaisesRegex(GateError, 'registrato'):
            pd.project('other', self.repo)

    def test_sandbox_blocks_network_secrets_state_and_outside_writes(self):
        secret = pd.home() / 'projects/demo/project.json'
        outside = self.tmp / 'outside.txt'
        probes = {
            'read_state': f'open({str(secret)!r}).read()',
            'write_outside': f'open({str(outside)!r}, "w").write("x")',
            'write_main_repo': f'open({str(self.repo / "calc.py")!r}, "w").write("x")',
            'network': 'import socket; socket.create_connection(("1.1.1.1", 443), 3)',
        }
        git_dir = self.repo / '.git'
        for name, code in probes.items():
            result = safety.run_command([PY, '-c', code], self.tree, git_dir, pd.home(), self.tmp / (name + '.log'))
            self.assertNotEqual(result['exit_code'], 0, name)
        self.assertFalse(outside.exists())
        os.environ['FAKE_TOKEN'] = 'do-not-pass'
        self.addCleanup(os.environ.pop, 'FAKE_TOKEN')
        ok = safety.run_command([PY, '-c', 'import os; assert "FAKE_TOKEN" not in os.environ; open("made.txt","w").write("x")'],
                                self.tree, git_dir, pd.home(), self.tmp / 'ok.log')
        self.assertEqual(ok['exit_code'], 0, (self.tmp / 'ok.log').read_text())


class Hardening(Base):
    def run_sandboxed(self, code, name):
        return safety.run_command([PY, '-c', code], self.tree, self.repo / '.git', pd.home(), self.tmp / (name + '.log'))

    def test_dot_git_cannot_be_replaced_by_a_test(self):
        original = (self.tree / '.git').read_text()
        for number, code in enumerate(('import os; os.remove(".git")', 'open(".git","w").write("x")',
                                       'import os; os.rename(".git","moved")')):
            self.assertNotEqual(self.run_sandboxed(code, f'git{number}')['exit_code'], 0)
        self.assertEqual((self.tree / '.git').read_text(), original)

    def test_localhost_works_and_home_is_closed(self):
        server = ('import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); s.listen(); '
                  'c=socket.create_connection(s.getsockname(),3); c.close()')
        result = self.run_sandboxed(server, 'local')
        self.assertEqual(result['exit_code'], 0, (self.tmp / 'local.log').read_text())
        self.assertNotEqual(self.run_sandboxed(f'import os; os.listdir({str(Path.home())!r})', 'home')['exit_code'], 0)

    def test_test_leftovers_are_tolerated_but_new_stray_files_are_not(self):
        run = self.new_run(test='open("report.xml", "w").write("x")')
        self.verify(run)
        commit_only = self.tree / 'calc.py'
        commit_only.write_text(GOOD)
        sh(self.tree, 'git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', 'commit', '-qm', 'fix', 'calc.py')
        self.assertEqual(self.verify(run)['status'], 'verified')
        (self.tree / 'forgotten.py').write_text('x')
        with self.assertRaisesRegex(GateError, 'forgotten.py'):
            pd.review('demo', run, self.tree)

    def test_a_call_that_never_left_is_free_and_leaves_the_run_usable(self):
        run = self.new_run()
        self.verify(run)
        commit(self.tree, 'calc.py', GOOD)
        self.verify(run)
        self.answers = [FileNotFoundError('codex'), verdict()]
        with patch.object(pd, 'was_sent', return_value=False):
            with self.assertRaises(FileNotFoundError):
                pd.review('demo', run, self.tree)
        self.assertEqual(self.state(run)['status'], 'verified')
        self.assertEqual(pd.used(self.state(run)), 0)

    def test_uncertain_review_still_delivers_a_report(self):
        run = self.new_run()
        self.verify(run)
        commit(self.tree, 'calc.py', GOOD)
        self.verify(run)
        self.answers = [core.CallTimeout('sintetico')]
        with patch.object(pd, 'was_sent', return_value=True), self.assertRaises(core.CallTimeout):
            pd.review('demo', run, self.tree)
        self.assertIn('NON APPROVATA', (Path(self.state(run)['folder']) / 'DELIVERY.md').read_text())

    def test_dependency_and_credential_files_are_recognised(self):
        self.assertEqual(len(safety.risks(['yarn.lock', 'a/go.sum', 'App.csproj'])), 3)
        for name in ('.aws/credentials', 'infra/prod.tfstate', '.htpasswd', '.git-credentials'):
            self.assertTrue(safety.SENSITIVE_NAME.search(name), name)

    def test_changed_prompt_is_not_resent(self):
        self.answers = [RateLimitError('sintetico')]
        with self.assertRaises(RateLimitError):
            pd.consult('demo', 'strategy', 'Domanda')
        (Path(self.state('c-001')['folder']) / 'prompt.txt').write_text('altro')
        with self.assertRaisesRegex(GateError, 'cambiato'):
            pd.resume('demo', 'c-001')
        self.assertEqual(len(self.prompts), 1)


class Calls(Base):
    def test_context_survives_between_consultations(self):
        self.answers = [CONSULT, CONSULT]
        pd.consult('demo', 'strategy', 'Prima domanda')
        pd.note('demo', 'decision', 'Niente app mobile')
        pd.consult('demo', 'briefing', 'Seconda domanda')
        for text in ('La somma deve sommare.', 'Niente app mobile', 'fare poco'):
            self.assertIn(text, self.prompts[1])
        self.assertNotIn('Prima domanda', self.prompts[1])

    def test_quota_pauses_and_resume_resends_once(self):
        self.answers = [RateLimitError('sintetico'), CONSULT]
        with self.assertRaises(RateLimitError):
            pd.consult('demo', 'strategy', 'Domanda')
        self.assertEqual(self.state('c-001')['status'], 'rate_limited')
        self.assertEqual(pd.resume('demo', 'c-001')['result'], CONSULT)
        self.assertEqual(self.prompts[0], self.prompts[1])

    def test_uncertain_call_is_never_resent(self):
        self.answers = [core.CallTimeout('sintetico')]
        with patch.object(pd, 'was_sent', return_value=True), self.assertRaises(core.CallTimeout):
            pd.consult('demo', 'strategy', 'Domanda')
        self.assertEqual(self.state('c-001')['status'], 'stopped_uncertain')
        with self.assertRaises(GateError):
            pd.resume('demo', 'c-001')


class Core(unittest.TestCase):
    def test_productlab_code_is_untouched(self):
        # Proof of no impact against the private certified install: the manifest names governance files that
        # are not published, so the comparison is only meaningful when they are present (skipped otherwise).
        if not (core.ENGINE / 'studio/policy.json').is_file():
            self.skipTest('governance files of the certified private install are not part of the public copy')
        self.assertLessEqual(set(pd.productlab_changes()), {'studio/DECISIONS.md', 'studio/policy.json'})

    def test_limits_match_the_canonical_policy(self):
        policy = json.loads((next(b for b in (core.ENGINE, core.ENGINE / 'tests/governance') if (b / 'studio/policy.json').is_file()) / 'studio/policy.json').read_text())
        self.assertEqual(policy['productdev']['max_corrections_per_increment'], pd.MAX_CORRECTIONS)
        self.assertEqual(policy['productdev']['max_review_calls_per_increment'], pd.MAX_REVIEW_CALLS)
        self.assertEqual(policy['max_corrections'], 2)

    def test_pin_detects_a_changed_file(self):
        with patch.object(pd, 'manifest', return_value={'x': 'y'}):
            with self.assertRaisesRegex(GateError, '(?i)pin'):
                pd.verify_pin()


if __name__ == '__main__':
    unittest.main()
