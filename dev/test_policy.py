"""Profiles, risk from the real change, triage with debt, reasoning levels and differential review. GPT simulated."""
import json
from pathlib import Path
from unittest.mock import patch

import core
import policy
import productdev as pd
from core import GateError
from test_productdev import CONSULT, GOOD, PY, Base, commit, sh, verdict

TEST = [PY, '-B', '-c', 'import calc; assert calc.add(2, 2) == 4']


def finding(severity='medium', reason='none', criterion='C1', evidence='return a + b', remedy='Aggiungere un controllo.'):
    return {'criterion_id': criterion, 'evidence': evidence, 'severity': severity, 'remedy': remedy, 'blocking_reason': reason,
            'source_urls': []}


def answer(findings=(), recommendation='REVISE', passed=True, quote='return a + b'):
    return {'recommendation': recommendation, 'findings': list(findings),
            'criteria': [{'id': i, 'pass': passed, 'quote': quote, 'reason': 'x'} for i in ('C0', 'C1')]}


class Pure(Base):
    def test_profiles_exist_and_a_profile_is_only_ever_raised(self):
        config = policy.load_profiles()
        self.assertEqual(config['default'], 'BALANCED')
        self.assertEqual({k: v['corrections'] for k, v in config['profiles'].items()}, {'FAST': 1, 'BALANCED': 2, 'STRICT': 2})
        self.assertEqual(policy.effective_profile(None), 'BALANCED')
        self.assertEqual(policy.effective_profile('FAST', 'STRICT'), 'STRICT')
        self.assertEqual(policy.effective_profile('STRICT', 'FAST'), 'STRICT')  # no lowering through a SPEC
        with self.assertRaises(GateError):
            policy.effective_profile('TURBO')

    def test_reasoning_levels_follow_the_agreed_defaults_and_only_what_the_model_declares(self):
        self.assertEqual([policy.effort_for('BALANCED', 'strategy'), policy.effort_for('BALANCED', 'plan'),
                          policy.effort_for('BALANCED', 'plan', 'complex'), policy.effort_for('BALANCED', 'review'),
                          policy.effort_for('FAST', 'review'), policy.effort_for('STRICT', 'review')],
                         ['high', 'medium', 'high', 'medium', 'medium', 'high'])
        with self.assertRaisesRegex(GateError, 'non dichiarato'):
            policy.effort_for('BALANCED', 'review', override='turbo')
        fake = Path(self.tmp / 'cache.json')
        fake.write_text(json.dumps({'models': [{'slug': core.GPT[1], 'supported_reasoning_levels': [{'effort': 'low'}, {'effort': 'medium'}]}]}))
        with self.assertRaisesRegex(GateError, 'non dichiarato'):
            policy.effort_for('STRICT', 'review', models_cache=fake)  # high is not offered by this (fake) model
        self.assertEqual(policy.supported_efforts(self.tmp / 'missing.json'), ['low', 'medium', 'high'])

    def test_risk_comes_from_the_change_not_from_the_worker(self):
        ordinary = policy.classify({'app/util.py': {'status': 'M', 'added': ['total = a + b']}})
        self.assertEqual(ordinary['level'], 'ordinary')
        login = policy.classify({'app/auth/login.py': {'status': 'M', 'added': ['x = 1']}})
        self.assertEqual(login['level'], 'critical')
        secret = policy.classify({'app/util.py': {'status': 'M', 'added': ['password = os.environ["P"]']}})
        self.assertEqual(secret['level'], 'critical')
        shell = policy.classify({'app/run.py': {'status': 'M', 'added': ['subprocess.run(cmd, shell=True)']}})
        self.assertEqual(shell['level'], 'elevated')
        benign = policy.classify({'db/migrations/001.sql': {'status': 'A', 'added': ['ALTER TABLE t ADD COLUMN c INT;']}})
        destructive = policy.classify({'db/migrations/002.sql': {'status': 'A', 'added': ['DROP TABLE t;']}})
        self.assertEqual((benign['level'], destructive['level']), ('elevated', 'critical'))  # not every migration is maximal risk
        dependency = policy.classify({'requirements.txt': {'status': 'M', 'added': ['rich==13.0']}})
        self.assertEqual(dependency['level'], 'elevated')  # nor every dependency change
        unknown = policy.classify({'logo.png': {'status': 'A', 'added': [], 'binary': True}})
        self.assertEqual((unknown['level'], unknown['determinable']), ('elevated', False))  # conservative default
        self.assertTrue(all(r for r in login['reasons']))

    def test_criteria_and_marks_raise_the_class_and_the_owner_may_only_correct_a_generic_one(self):
        quiet = {'app/util.py': {'status': 'M', 'added': ['x = 1']}}
        self.assertEqual(policy.classify(quiet, ['i dati personali non escono dal dispositivo'])['level'], 'critical')
        self.assertEqual(policy.classify(quiet, ['la migrazione è ripetibile'])['level'], 'elevated')
        self.assertEqual(policy.classify(quiet, [], declared='critical')['level'], 'critical')
        generic = {'requirements.txt': {'status': 'M', 'added': ['rich==13.0']}}
        self.assertEqual(policy.classify(generic, owner_class='ordinary')['level'], 'ordinary')
        critical = {'app/auth/login.py': {'status': 'M', 'added': ['x = 1']}}
        self.assertEqual(policy.classify(critical, owner_class='ordinary')['level'], 'critical')  # never lowered

    def test_when_an_independent_review_is_required(self):
        risk = lambda level, ok=True: {'level': level, 'reasons': [], 'determinable': ok}
        table = {(p, l): policy.review_required(p, risk(l))[0] for p in ('FAST', 'BALANCED', 'STRICT')
                 for l in ('ordinary', 'elevated', 'critical')}
        self.assertEqual(table, {('FAST', 'ordinary'): False, ('FAST', 'elevated'): False, ('FAST', 'critical'): True,
                                 ('BALANCED', 'ordinary'): False, ('BALANCED', 'elevated'): True, ('BALANCED', 'critical'): True,
                                 ('STRICT', 'ordinary'): True, ('STRICT', 'elevated'): True, ('STRICT', 'critical'): True})
        self.assertTrue(policy.review_required('FAST', risk('ordinary'), requested=True)[0])
        self.assertTrue(policy.review_required('BALANCED', risk('ordinary', ok=False))[0])  # unknown: conservative

    def test_triage_makes_debt_only_of_what_is_neither_a_defect_nor_a_requirement(self):
        outcome, blocking, debt = policy.triage(answer([finding()]), 'BALANCED', ['C0', 'C1'], None)
        self.assertEqual((outcome, len(blocking), len(debt)), ('COMPLETED_WITH_NOTES', 0, 1))
        for bad in (finding(reason='security'), finding(reason='mandatory_requirement'), finding(reason='insufficient_evidence'),
                    finding(severity='high'), finding(criterion='C0'), finding(remedy='Rischio di perdita di dati se due scritture si sovrappongono')):
            outcome, blocking, debt = policy.triage(answer([bad]), 'BALANCED', ['C0', 'C1'], None)
            self.assertEqual((outcome, len(blocking), len(debt)), (None, 1, 0), bad)
        self.assertIsNone(policy.triage(answer([finding()], passed=False), 'BALANCED', ['C0', 'C1'], None)[0])  # a criterion not met
        self.assertIsNone(policy.triage(answer([finding()]), 'STRICT', ['C0', 'C1'], None)[0])  # STRICT never makes debt
        self.assertEqual(policy.triage(answer([]), 'STRICT', ['C0', 'C1'], 'COMPLETED')[0], 'COMPLETED')
        self.assertEqual(policy.triage(answer([finding()]), 'FAST', ['C0', 'C1'], None)[0], 'COMPLETED_WITH_NOTES')


class Runs(Base):
    """S/M runs with the profiles."""

    def setUp(self):
        super().setUp()
        self.set_profile('BALANCED')
        self.efforts = []

    def fake_call(self, folder, role, provider, prompt, model, effort, output_schema=None):
        self.efforts.append((role, effort))
        return super().fake_call(folder, role, provider, prompt, model, effort, output_schema)

    def run_with(self, spec_extra=None, files=None, tests=None, criteria=('add somma',)):
        spec = {'request': 'La somma deve sommare.', 'level': 'S', 'brief': 'Correggere add.', 'criteria': list(criteria),
                'tests': [tests or TEST], 'setup': [], 'setup_network': False, 'base': 'main', 'plan': None, 'ui': None,
                **(spec_extra or {})}
        (self.tmp / 'spec.json').write_text(json.dumps(spec))
        sh(self.tree, 'git', 'reset', '-q', '--hard', 'main')
        made = pd.new_dev('demo', self.tmp / 'spec.json')
        pd.approve('demo', made['run'], made['confirm_code'])
        pd.verify('demo', made['run'], self.tree)
        for name, text in (files or {}).items():
            (self.tree / name).parent.mkdir(parents=True, exist_ok=True)
            (self.tree / name).write_text(text)
        commit(self.tree, 'calc.py', GOOD)
        return made['run'], pd.verify('demo', made['run'], self.tree)

    def test_an_ordinary_change_is_only_locally_verified_and_says_so(self):
        run, out = self.run_with()
        self.assertEqual(out['status'], 'locally_verified')
        self.assertEqual(self.prompts, [])  # no GPT for an ordinary change
        text = (pd.run_dir('demo', run) / 'DELIVERY.md').read_text()
        self.assertIn('NON approvata da un revisore indipendente', text)
        self.assertNotIn('completed', pd.read(pd.run_dir('demo', run) / 'state.json')['status'])

    def test_a_risky_change_is_reviewed_whatever_the_profile_and_an_independent_review_can_still_be_requested(self):
        self.set_profile('FAST')
        run, out = self.run_with(files={'app/auth/login.py': 'x = 1\n'})
        self.assertEqual(out['status'], 'verified')  # critical path: the floor applies even in FAST
        self.assertEqual(pd.read(pd.run_dir('demo', run) / 'state.json')['verified'][-1]['review']['required'], True)
        self.set_profile('BALANCED')
        later, local = self.run_with()
        self.assertEqual(local['status'], 'locally_verified')
        self.answers = [verdict()]
        self.assertEqual(pd.review('demo', later, self.tree)['status'], 'completed')  # the owner asks for it afterwards

    def test_a_spec_may_raise_the_profile_but_never_lower_it(self):
        run, out = self.run_with({'profile': 'STRICT'})
        self.assertEqual(out['status'], 'verified')
        self.assertEqual(pd.read(pd.run_dir('demo', run) / 'state.json')['profile'], 'STRICT')
        self.set_profile('STRICT')
        run2, out2 = self.run_with({'profile': 'FAST'})
        self.assertEqual((pd.read(pd.run_dir('demo', run2) / 'state.json')['profile'], out2['status']), ('STRICT', 'verified'))

    def test_fast_allows_one_correction(self):
        self.set_profile('FAST')
        failing = [PY, '-B', '-c', 'import calc; assert calc.add(2, 2) == 99']
        spec = {'request': 'x', 'level': 'S', 'brief': 'y', 'criteria': ['c'], 'tests': [failing], 'setup': [], 'setup_network': False,
                'base': 'main', 'plan': None, 'ui': None}
        (self.tmp / 'spec.json').write_text(json.dumps(spec))
        made = pd.new_dev('demo', self.tmp / 'spec.json')
        pd.approve('demo', made['run'], made['confirm_code'])
        pd.verify('demo', made['run'], self.tree)
        statuses = []
        for number in range(2):
            commit(self.tree, 'calc.py', GOOD + f'# {number}\n')
            statuses.append(pd.verify('demo', made['run'], self.tree)['status'])
        self.assertEqual(statuses, ['tests_failed', 'delivered_not_approved'])

    def test_the_reasoning_level_of_every_call_comes_from_the_profile(self):
        self.answers = [CONSULT, CONSULT, CONSULT]
        pd.consult('demo', 'strategy', 'Che ne pensi?')
        pd.consult('demo', 'plan', 'Piano?')
        pd.consult('demo', 'plan', 'Architettura complessa?', complexity='complex')
        run, _ = self.run_with({'profile': 'STRICT'})
        self.answers = [verdict()]
        pd.review('demo', run, self.tree)
        self.assertEqual(self.efforts, [('strategy', 'high'), ('strategy', 'medium'), ('strategy', 'high'), ('review', 'high')])

    def test_a_medium_finding_becomes_debt_in_balanced_and_blocks_in_strict(self):
        run, _ = self.run_with({'review_requested': True})
        self.answers = [{**verdict(), 'recommendation': 'REVISE', 'findings': [finding()]}]
        out = pd.review('demo', run, self.tree)
        self.assertEqual(out['status'], 'completed_with_notes')
        ledger = json.loads((pd.project_dir('demo') / 'debt.json').read_text())
        self.assertEqual([(d['severity'], d['status'], d['run']) for d in ledger], [('medium', 'open', run)])
        self.set_profile('STRICT')
        strict, _ = self.run_with()
        self.answers = [{**verdict(), 'recommendation': 'REVISE', 'findings': [finding()]}]
        self.assertEqual(pd.review('demo', strict, self.tree)['status'], 'changes_requested')

    def test_a_requirement_or_security_finding_is_never_debt(self):
        run, _ = self.run_with({'review_requested': True})
        self.answers = [{**verdict(), 'recommendation': 'REVISE', 'findings': [finding(reason='mandatory_requirement')]}]
        self.assertEqual(pd.review('demo', run, self.tree)['status'], 'changes_requested')
        self.assertFalse((pd.project_dir('demo') / 'debt.json').exists())

    def test_the_certified_default_is_unchanged_for_a_strict_project(self):
        self.set_profile('STRICT')
        run, out = self.run_with()
        self.assertEqual(out['status'], 'verified')  # every change reviewed, as in the certified engine


class Differential(Base):
    """Re-reviews in BALANCED send only what a correction can have affected, and widen when that cannot be known."""

    def setUp(self):
        super().setUp()
        self.set_profile('BALANCED')

    def first_review(self, files, answer_obj, tests=None):
        spec = {'request': 'x', 'level': 'S', 'brief': 'y', 'criteria': ['crit uno', 'crit due'], 'tests': [tests or TEST], 'setup': [],
                'setup_network': False, 'base': 'main', 'plan': None, 'ui': None, 'review_requested': True}
        (self.tmp / 'spec.json').write_text(json.dumps(spec))
        made = pd.new_dev('demo', self.tmp / 'spec.json')
        pd.approve('demo', made['run'], made['confirm_code'])
        pd.verify('demo', made['run'], self.tree)
        for name, text in files.items():
            (self.tree / name).parent.mkdir(parents=True, exist_ok=True)
            (self.tree / name).write_text(text)
        commit(self.tree, 'calc.py', GOOD)
        pd.verify('demo', made['run'], self.tree)
        self.answers = [answer_obj]
        pd.review('demo', made['run'], self.tree)
        return made['run']

    def two_criteria(self, c1_pass=True, c2_pass=False, findings=()):
        return {'recommendation': 'REVISE', 'findings': list(findings), 'criteria': [
            {'id': 'C0', 'pass': True, 'quote': 'return a + b', 'reason': 'ok'},
            {'id': 'C1', 'pass': c1_pass, 'quote': 'GRANDE-RIGA-1' if c1_pass else '', 'reason': 'ok'},
            {'id': 'C2', 'pass': c2_pass, 'quote': 'def helper' if c2_pass else '', 'reason': 'ko'}]}

    def big(self):
        return ''.join(f'GRANDE-RIGA-{i}\n' for i in range(1, 400))

    def test_unaffected_verdicts_are_carried_and_the_files_behind_them_are_not_resent(self):
        run = self.first_review({'other.py': self.big(), 'util.py': 'x = helper()\n'},
                                self.two_criteria(findings=[{'criterion_id': 'C2', 'evidence': 'x = helper()', 'severity': 'medium',
                                                             'remedy': 'Gestire il caso vuoto', 'blocking_reason': 'mandatory_requirement', 'source_urls': []}]))
        commit(self.tree, 'util.py', 'x = helper() or 0\n')
        pd.verify('demo', run, self.tree)
        self.answers = [{'recommendation': 'ACCEPT', 'findings': [], 'criteria': [
            {'id': 'C0', 'pass': True, 'quote': 'return a + b', 'reason': 'ok'}, {'id': 'C2', 'pass': True, 'quote': 'x = helper() or 0', 'reason': 'ok'}]}]
        out = pd.review('demo', run, self.tree)
        prompt = self.prompts[-1]
        self.assertEqual(out['status'], 'completed')
        self.assertIn('AMBITO DELLA REVISIONE (differenziale)', prompt)
        self.assertNotIn('GRANDE-RIGA-7\n', prompt)  # other.py is not sent again
        self.assertIn('FILE NON REINVIATO', prompt)
        self.assertIn('Criteri già superati', prompt)
        criteria_section = prompt.split('=== CRITERI ===')[1].split('=== ')[0]
        self.assertNotIn('C1:', criteria_section)
        self.assertEqual({c['id'] for c in pd.read(pd.run_dir('demo', run) / 'state.json')['last_review']['criteria']}, {'C0', 'C1', 'C2'})
        merged = {c['id']: c for c in pd.read(pd.run_dir('demo', run) / 'state.json')['last_review']['criteria']}
        self.assertEqual({k: v.get('carried_from') is not None for k, v in merged.items()}, {'C0': False, 'C1': True, 'C2': False})

    def test_a_dependent_of_a_changed_file_is_included_and_its_verdict_is_judged_again(self):
        flaw = {'criterion_id': 'C2', 'evidence': 'def helper', 'severity': 'medium', 'remedy': 'Il caso zero manca',
                'blocking_reason': 'mandatory_requirement', 'source_urls': []}
        run = self.first_review({'other.py': 'from util import helper\n' + self.big(), 'util.py': 'def helper():\n    return 1\n'},
                                self.two_criteria(findings=[flaw]))
        commit(self.tree, 'util.py', 'def helper():\n    return 2\n')
        pd.verify('demo', run, self.tree)
        self.answers = [{'recommendation': 'ACCEPT', 'findings': [], 'criteria': [
            {'id': 'C0', 'pass': True, 'quote': 'return a + b', 'reason': 'ok'}, {'id': 'C1', 'pass': True, 'quote': 'GRANDE-RIGA-1', 'reason': 'ok'},
            {'id': 'C2', 'pass': True, 'quote': 'return 2', 'reason': 'ok'}]}]
        self.assertEqual(pd.review('demo', run, self.tree)['status'], 'completed')
        prompt = self.prompts[-1]
        self.assertIn('GRANDE-RIGA-7\n', prompt)  # other.py imports util.py: sent again, C1 judged again
        self.assertNotIn('già superati', prompt)

    def test_a_changed_test_configuration_or_manifest_widens_the_review_to_everything(self):
        run = self.first_review({'other.py': self.big(), 'util.py': 'x = 1\n'}, self.two_criteria())
        commit(self.tree, 'pyproject.toml', '[tool]\nx = 1\n')
        pd.verify('demo', run, self.tree)
        self.answers = [verdict()]
        try:
            pd.review('demo', run, self.tree)
        except GateError:
            pass
        self.assertIn('GRANDE-RIGA-7\n', self.prompts[-1])
        self.assertNotIn('differenziale', self.prompts[-1])

    def test_strict_always_rereads_everything(self):
        self.set_profile('STRICT')
        run = self.first_review({'other.py': self.big(), 'util.py': 'x = helper()\n'}, self.two_criteria())
        commit(self.tree, 'util.py', 'x = helper() or 0\n')
        pd.verify('demo', run, self.tree)
        self.answers = [verdict()]
        try:
            pd.review('demo', run, self.tree)
        except GateError:
            pass
        self.assertIn('GRANDE-RIGA-7\n', self.prompts[-1])
        self.assertNotIn('differenziale', self.prompts[-1])
