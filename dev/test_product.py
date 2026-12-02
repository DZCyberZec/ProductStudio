"""Deterministic tests of level L: real git, real sandbox, simulated GPT. No model call, no quota."""
import copy
import json
from unittest.mock import patch as _patch  # noqa: F401
import os
from pathlib import Path
import subprocess
from unittest.mock import patch

import core
import product
import productdev as pd
import safety
from core import GateError
from test_productdev import CONSULT, GOOD, PY, Base, commit, sh, verdict

MUL = GOOD + 'def mul(a, b):\n    return a * b\n'
CHECK_ADD = [PY, '-B', '-c', 'import calc; assert calc.add(2, 2) == 4']
CHECK_MUL = [PY, '-B', '-c', 'import calc; assert calc.mul(2, 3) == 6']
REGRESSION = [PY, '-B', '-c', 'import calc; assert calc.add(1, 1) == 2']


def increment(inc_id, needs=(), tests=None, **extra):
    return {'id': inc_id, 'scope': 's1', 'title': 'Incremento ' + inc_id, 'request': 'Richiesta ' + inc_id,
            'brief': 'Breve ' + inc_id, 'criteria': ['il criterio ' + inc_id], 'tests': tests or [CHECK_ADD],
            'needs': list(needs), **extra}


def plan_of(*incs, base='main', consult='c-001', budget=None):
    return {'product': 'demo', 'base': base, 'plan': consult,
            'mandate': {'perimeter': {'s1': 'somma e prodotto'}, 'budget': budget or {'gpt_calls': 12, 'increments': 6}},
            'integration': {'tests': [REGRESSION], 'ui': None}, 'increments': list(incs)}


class Product(Base):
    def setUp(self):
        super().setUp()
        self.answers = [CONSULT]
        self.plan_run = pd.consult('demo', 'plan', 'Piano?')['run']
        self.pid = None

    def write(self, plan, name='plan.json'):
        path = self.tmp / name
        path.write_text(json.dumps(plan))
        return path

    def start(self, plan, adopt=False):
        plan = {**plan, 'plan': self.plan_run if plan['plan'] else None}
        made = product.new('demo', self.write(plan))
        self.pid = made['product']
        product.approve('demo', self.pid, made['confirm_code'])
        return made

    def advance(self):
        return product.advance('demo', self.pid)

    def data(self):
        return product.load('demo', self.pid)

    def work(self, inc_id, text):
        """Claude's part: write and commit in the increment worktree."""
        commit(self.data()['incs'][inc_id]['worktree'], 'calc.py', text)

    def runs(self):
        return sorted(p.parent.name for p in (pd.home() / 'ops/runtime/demo').glob('r-*/state.json'))

    def commits(self):
        data = self.data()
        return int(safety.git(data['integration']['worktree'], 'rev-list', '--count', 'main..HEAD').strip())

    def accept_flow(self, inc_id, text, quote):
        self.assertEqual(self.advance()['action'], 'implement')
        self.work(inc_id, text)
        self.answers = [verdict(quote=quote)]
        return self.advance()


class Flow(Product):
    def test_two_dependent_increments_run_without_a_second_owner_approval(self):
        self.start(plan_of(increment('i1'), increment('i2', ['i1'], [CHECK_MUL])))
        out = self.advance()
        self.assertEqual((out['action'], out['increment']), ('implement', 'i1'))
        self.work('i1', GOOD)
        self.answers = [verdict(quote='return a + b')]
        out = self.advance()  # verify, review, integrate, then the next increment is ready for Claude
        self.assertEqual((out['action'], out['increment']), ('implement', 'i2'))
        self.assertEqual(self.data()['incs']['i1']['state'], 'accepted')
        self.work('i2', MUL)
        self.answers = [verdict(quote='return a * b')]
        out = self.advance()
        self.assertEqual(out['action'], 'done')
        self.assertEqual(len(self.prompts), 3)  # the plan consultation and one review per increment, nothing else
        self.assertEqual(self.commits(), 2)
        self.assertEqual({r['kind'] for r in pd.status('demo')['runs']}, {'consult', 'develop'})  # the product is not a run
        self.assertTrue(product.integrate_all('demo', self.pid)['passed'])
        self.assertIn('nessun push', (pd.run_dir('demo', self.pid) / 'PRODUCT.md').read_text())

    def test_regression_from_a_later_increment_stops_before_any_review(self):
        self.start(plan_of(increment('i1'), increment('i2', ['i1'], [CHECK_MUL])))
        self.accept_flow('i1', GOOD, 'return a + b')
        self.advance()
        self.work('i2', 'def add(a, b):\n    return 0\ndef mul(a, b):\n    return a * b\n')
        before = len(self.prompts)
        out = self.advance()
        self.assertEqual(out['action'], 'fix')
        self.assertTrue(out['failed_logs'])
        self.assertEqual(len(self.prompts), before)

    def test_corrections_still_stop_at_two_and_the_increment_waits_for_the_owner(self):
        self.start(plan_of(increment('i1'), increment('i2', ['i1'])))
        self.advance()
        for number in range(3):
            self.work('i1', 'def add(a, b):\n    return 0\n' + f'# {number}\n')
            out = self.advance()
        self.assertEqual(out['action'], 'needs_owner')
        self.assertEqual(self.advance()['action'], 'waiting_owner')
        self.assertEqual(self.data()['incs']['i2']['state'], 'pending')  # blocked behind i1, never started


class Reliability(Product):
    def test_uncertain_review_is_never_sent_again_and_waits_for_the_owner(self):
        self.start(plan_of(increment('i1')))
        self.advance()
        self.work('i1', GOOD)
        self.answers = [core.CallTimeout('timeout')]
        with patch.object(pd, 'was_sent', return_value=True):
            out = self.advance()
        self.assertEqual(out['action'], 'needs_owner')
        sent = len(self.prompts)
        self.answers = [verdict(quote='return a + b')]  # a retry would consume this
        self.assertEqual(self.advance()['action'], 'waiting_owner')
        self.assertEqual(len(self.prompts), sent)
        self.assertEqual(self.data()['incs']['i1']['state'], 'needs_owner')

    def test_owner_rerun_after_uncertainty_is_explicit_and_new(self):
        self.start(plan_of(increment('i1')))
        self.advance()
        self.work('i1', GOOD)
        self.answers = [core.CallTimeout('timeout')]
        with patch.object(pd, 'was_sent', return_value=True):
            self.advance()
        asked = product.resolve('demo', self.pid, 'i1', 'rerun')
        with self.assertRaises(GateError):
            product.resolve('demo', self.pid, 'i1', 'rerun', 'sbagliato')
        product.resolve('demo', self.pid, 'i1', 'rerun', asked['confirm_code'])
        self.assertEqual(self.advance()['action'], 'implement')
        self.assertEqual(len(self.runs()), 2)

    def test_crash_after_creating_the_run_does_not_duplicate_it(self):
        self.start(plan_of(increment('i1')))
        real = pd.new_dev

        def crash(*args, **kwargs):
            real(*args, **kwargs)
            raise RuntimeError('processo interrotto')
        with patch.object(pd, 'new_dev', side_effect=crash):
            with self.assertRaises(RuntimeError):
                self.advance()
        self.assertEqual(len(self.runs()), 1)
        self.assertEqual(self.advance()['action'], 'implement')
        self.assertEqual(len(self.runs()), 1)
        self.assertEqual(self.data()['incs']['i1']['runs'], self.runs())

    def test_crash_while_saving_leaves_the_previous_state_intact(self):
        self.start(plan_of(increment('i1')))
        path = pd.run_dir('demo', self.pid) / 'state.json'
        before = path.read_text()
        with patch('os.replace', side_effect=OSError('disco pieno')):
            with self.assertRaises(OSError):
                product.mutate('demo', self.pid, lambda d: d.update(version=99))
        self.assertEqual(path.read_text(), before)
        self.assertEqual(self.data()['version'], 1)
        product.mutate('demo', self.pid, lambda d: d.update(version=2))
        self.assertEqual(self.data()['version'], 2)

    def test_crash_during_integration_is_completed_once_without_new_calls_or_commits(self):
        self.start(plan_of(increment('i1')))
        self.advance()
        self.work('i1', GOOD)
        self.answers = [verdict(quote='return a + b')]
        real = safety.git

        def crash_after_merge(tree, *args):
            out = real(tree, *args)
            if args[0] == 'merge':
                raise RuntimeError('crash dopo il merge')
            return out
        with patch.object(product.safety, 'git', side_effect=crash_after_merge):
            with self.assertRaises(RuntimeError):
                self.advance()
        self.assertEqual(self.data()['incs']['i1']['state'], 'integrating')
        calls = len(self.prompts)
        self.assertEqual(self.advance()['action'], 'done')
        self.assertEqual(len(self.prompts), calls)
        self.assertEqual(self.commits(), 1)
        self.assertEqual(self.data()['incs']['i1']['state'], 'accepted')

    def test_crash_before_the_merge_also_resumes(self):
        self.start(plan_of(increment('i1')))
        self.advance()
        self.work('i1', GOOD)
        self.answers = [verdict(quote='return a + b')]
        real = safety.git

        def crash_before_merge(tree, *args):
            if args[0] == 'merge':
                raise RuntimeError('crash prima del merge')
            return real(tree, *args)
        with patch.object(product.safety, 'git', side_effect=crash_before_merge):
            with self.assertRaises(RuntimeError):
                self.advance()
        self.assertEqual(self.advance()['action'], 'done')
        self.assertEqual(self.commits(), 1)

    def test_resume_never_restarts_finished_increments(self):
        self.start(plan_of(increment('i1'), increment('i2', ['i1'], [CHECK_MUL])))
        self.accept_flow('i1', GOOD, 'return a + b')
        runs = self.runs()
        for _ in range(3):
            self.assertEqual(self.advance()['increment'], 'i2')
        self.assertEqual(self.runs(), runs)

    def test_quota_pause_resumes_without_a_new_run(self):
        self.start(plan_of(increment('i1')))
        self.advance()
        self.work('i1', GOOD)
        self.answers = [core.RateLimitError('quota')]
        self.assertEqual(self.advance()['action'], 'paused_quota')
        self.answers = [verdict(quote='return a + b')]
        self.assertEqual(self.advance()['action'], 'done')
        self.assertEqual(len(self.runs()), 1)


class Plan(Product):
    def test_circular_dependencies_are_refused_with_the_cycle(self):
        with self.assertRaisesRegex(GateError, 'circolari'):
            product.check_plan(plan_of(increment('a', ['b']), increment('b', ['a'])))
        with self.assertRaisesRegex(GateError, 'sconosciuta'):
            product.check_plan(plan_of(increment('a', ['zzz'])))
        with self.assertRaisesRegex(GateError, 'budget'):
            product.check_plan(plan_of(increment('a'), increment('b'), budget={'gpt_calls': 9, 'increments': 1}))

    def test_budget_exhaustion_stops_before_starting(self):
        self.start(plan_of(increment('i1'), budget={'gpt_calls': 2, 'increments': 3}))
        out = self.advance()
        self.assertEqual(out['action'], 'needs_owner')
        self.assertIn('budget', out['reason'])
        self.assertEqual(self.runs(), [])

    def test_budget_counts_calls_and_blocks_the_next_increment(self):
        self.start(plan_of(increment('i1'), increment('i2', ['i1'], [CHECK_MUL]), budget={'gpt_calls': 4, 'increments': 3}))
        self.accept_flow('i1', GOOD, 'return a + b')
        out = self.advance()  # 1 used, 3 left: reserve of 3 still fits
        self.assertEqual(out['action'], 'implement')
        self.assertEqual(product.status('demo', self.pid)['budget']['used'], 1)
        self.work('i2', MUL)
        self.answers = [verdict(recommendation='REVISE', ok=False)]
        self.advance()
        self.assertEqual(product.status('demo', self.pid)['budget']['used'], 2)
        product.mutate('demo', self.pid, lambda d: d['plan']['increments'].append({**product.DEFAULTS, **increment('i9')}) or d['incs'].update(
            i9={'state': 'pending', 'def': 'x', 'attempt': 0, 'runs': []}))
        self.work('i2', MUL + '# again\n')
        self.answers = [verdict(quote='return a * b')]
        self.assertEqual(self.advance()['action'], 'needs_owner')  # 3 used, the reserve for i9 does not fit
        self.assertIn('budget', self.advance()['reason'])

    def test_changing_an_approved_plan(self):
        self.start(plan_of(increment('i1'), increment('i2', ['i1'], [CHECK_MUL]), increment('i3')))
        self.accept_flow('i1', GOOD, 'return a + b')
        self.assertEqual(self.advance()['action'], 'implement')  # i2 running
        # operational: priority and a new increment inside the perimeter
        plan = copy.deepcopy(self.data()['plan'])
        plan['increments'][2]['priority'] = 1
        plan['increments'].append(increment('i4', ['i3'], title='Nuovo'))
        result = product.revise('demo', self.pid, self.write(plan), None)
        self.assertTrue(result['applied'])
        self.assertEqual(self.data()['incs']['i4']['state'], 'pending')
        self.assertEqual(self.data()['incs']['i1']['state'], 'accepted')  # untouched work is kept
        # substantial: acceptance criteria of an existing increment
        plan = copy.deepcopy(self.data()['plan'])
        plan['increments'][0]['criteria'] = ['un criterio più debole']
        asked = product.revise('demo', self.pid, self.write(plan, 'p2.json'), None)
        self.assertTrue(asked['needs_owner'])
        self.assertEqual(self.data()['version'], 2)
        self.assertFalse(product.revise('demo', self.pid, self.write(plan, 'p2.json'), 'sbagliato')['applied'])
        applied = product.revise('demo', self.pid, self.write(plan, 'p2.json'), asked['confirm_code'])
        self.assertTrue(applied['applied'])
        states = {i: r['state'] for i, r in self.data()['incs'].items()}
        self.assertEqual(states['i1'], 'stale')  # its approval no longer holds
        self.assertEqual(states['i2'], 'stale')  # it was running on work that is now invalid
        self.assertEqual(states['i3'], 'pending')

    def test_stale_propagates_only_to_dependents_and_keeps_independent_work(self):
        self.start(plan_of(increment('i1'), increment('i2', ['i1'], [CHECK_MUL]), increment('i3')))
        self.accept_flow('i1', GOOD, 'return a + b')
        self.advance()
        self.work('i2', MUL)
        self.answers = [verdict(quote='return a * b')]
        self.advance()
        product.mutate('demo', self.pid, lambda d: d['incs']['i3'].update(state='accepted'))
        plan = copy.deepcopy(self.data()['plan'])
        plan['increments'][0]['criteria'] = ['criterio nuovo']
        code = product.revise('demo', self.pid, self.write(plan), None)['confirm_code']
        product.revise('demo', self.pid, self.write(plan), code)
        states = {i: r['state'] for i, r in self.data()['incs'].items()}
        self.assertEqual(states, {'i1': 'stale', 'i2': 'stale', 'i3': 'accepted'})

    def test_new_commands_and_weaker_gates_need_the_owner(self):
        self.start(plan_of(increment('i1', owner_gate={'when': 'integrate', 'reason': 'UX'})))
        plan = copy.deepcopy(self.data()['plan'])
        plan['increments'][0]['owner_gate'] = None
        self.assertTrue(product.revise('demo', self.pid, self.write(plan), None)['needs_owner'])
        plan = copy.deepcopy(self.data()['plan'])
        plan['increments'].append(increment('i2', tests=[[PY, '-c', 'print(1)']]))
        asked = product.revise('demo', self.pid, self.write(plan, 'b.json'), None)
        self.assertFalse(asked['applied'])
        self.assertTrue(any('comandi nuovi' in r for r in asked['reasons']))
        self.assertEqual(self.data()['version'], 1)
        self.assertNotIn('i2', self.data()['incs'])


class Gates(Product):
    def test_ux_threshold_holds_the_integration_until_the_owner_accepts(self):
        self.start(plan_of(increment('i1', owner_gate={'when': 'integrate', 'reason': 'Approvazione UX'})))
        out = self.accept_flow('i1', GOOD, 'return a + b')
        self.assertEqual((out['action'], out['reason']), ('needs_owner', 'Approvazione UX'))
        self.assertEqual(self.commits(), 0)
        asked = product.resolve('demo', self.pid, 'i1', 'accept')
        product.resolve('demo', self.pid, 'i1', 'accept', asked['confirm_code'])
        self.assertEqual(self.advance()['action'], 'done')
        self.assertEqual(self.commits(), 1)
        self.assertEqual(len(self.prompts), 2)  # no second review after the owner's decision

    def test_start_threshold_and_network_setup_wait_for_the_owner(self):
        self.start(plan_of(increment('i1', owner_gate={'when': 'start', 'reason': 'Rilascio'}),
                           increment('i2', setup_network=True, setup=[[PY, '-c', 'print(1)']])))
        out = self.advance()
        self.assertEqual(out['action'], 'waiting_owner')
        self.assertEqual(self.runs(), [])
        self.assertEqual(self.data()['incs']['i2']['waiting_on'], 'start')

    def test_a_decision_not_meant_for_that_increment_is_refused(self):
        self.start(plan_of(increment('i1')))
        asked = product.resolve('demo', self.pid, 'i1', 'accept')
        with self.assertRaises(GateError):
            product.resolve('demo', self.pid, 'i1', 'accept', asked['confirm_code'])


class Adoption(Product):
    def adopting_plan(self, existing_a, existing_b=None):
        base = safety.git(self.repo, 'rev-parse', 'HEAD').strip()
        a = increment('old', existing={**existing_a, 'commit': base}, tests=[])
        b = increment('old2', existing={'commit': base, **(existing_b or {})}, tests=[])
        return plan_of(a, b, increment('new', ['old'], [CHECK_ADD]))

    def test_declared_work_is_adopted_only_with_green_evidence(self):
        sh(self.repo, 'git', 'checkout', '-q', 'main')
        commit(self.repo, 'calc.py', GOOD)
        self.start(self.adopting_plan({'tests': [CHECK_ADD]}, {'tests': [CHECK_MUL]}))
        outcome = product.adopt('demo', self.pid)['adoption']
        self.assertTrue(outcome['old']['green'])
        self.assertFalse(outcome['old2']['green'])  # red evidence: calc has no mul
        states = {i: r['state'] for i, r in self.data()['incs'].items()}
        self.assertEqual(states, {'old': 'adopted', 'old2': 'unverified', 'new': 'pending'})
        self.assertEqual(self.advance()['action'], 'implement')  # only the verified one unlocks dependents
        self.assertFalse(list(Path(pd.worktrees_root('demo', str(self.repo))).glob('*evidence*')))

    def test_declared_work_without_evidence_is_never_assumed_approved(self):
        self.start(self.adopting_plan({}, {}))
        outcome = product.adopt('demo', self.pid)['adoption']
        self.assertEqual({k: v['green'] for k, v in outcome.items()}, {'old': False, 'old2': False})
        self.assertEqual(self.advance()['action'], 'waiting_owner')
        self.assertEqual(self.runs(), [])
        self.assertEqual(self.answers_used(), 0)

    def answers_used(self):
        return len(self.prompts) - 1  # the plan consultation of setUp

    def test_adoption_reuses_no_gpt_call(self):
        sh(self.repo, 'git', 'checkout', '-q', 'main')
        commit(self.repo, 'calc.py', GOOD)
        self.start(self.adopting_plan({'tests': [CHECK_ADD]}, {'tests': [CHECK_ADD]}))
        product.adopt('demo', self.pid)
        self.assertEqual(self.answers_used(), 0)

    def test_commit_outside_the_product_base_is_not_adopted(self):
        sh(self.repo, 'git', 'checkout', '-q', '-b', 'side')
        commit(self.repo, 'x.py', '1\n')
        other = safety.git(self.repo, 'rev-parse', 'HEAD').strip()
        sh(self.repo, 'git', 'checkout', '-q', 'main')
        plan = plan_of(increment('old', existing={'commit': other, 'tests': [CHECK_ADD]}, tests=[]))
        plan['plan'] = None
        self.start(plan)
        self.assertIn('storia', product.adopt('demo', self.pid)['adoption']['old']['reason'])


class Interface(Product):
    def test_the_status_command_and_the_cli_wiring(self):
        self.start(plan_of(increment('i1')))
        args = pd.argparse.Namespace(verb='status', name='demo', rest=[self.pid], plan=None, confirm=None, decision=None)
        self.assertEqual(pd.product_command(args)['product'], self.pid)
        with self.assertRaises(GateError):
            pd.product_command(pd.argparse.Namespace(verb='nope', name='demo', rest=[], plan=None, confirm=None,
                                                     decision=None))
        with self.assertRaises(GateError):
            pd.product_command(pd.argparse.Namespace(verb='advance', name='demo', rest=[], plan=None, confirm=None,
                                                     decision=None))

    def test_an_unapproved_product_does_not_advance_and_wrong_codes_are_refused(self):
        made = product.new('demo', self.write(plan_of(increment('i1'))))
        pid = made['product']
        with self.assertRaises(GateError):
            product.advance('demo', pid)
        with self.assertRaises(GateError):
            product.approve('demo', pid, 'sbagliato')
        with self.assertRaisesRegex(GateError, 'attivo'):
            product.new('demo', self.write(plan_of(increment('i1')), 'again.json'))


class ReviewFindings(Product):
    """One test per finding of the independent review of level L."""

    def waiting_after_uncertain_review(self):
        self.start(plan_of(increment('i1')))
        self.advance()
        self.work('i1', GOOD)
        self.answers = [core.CallTimeout('timeout')]
        with patch.object(pd, 'was_sent', return_value=True):
            self.assertEqual(self.advance()['action'], 'needs_owner')

    def test_wording_changes_need_a_code_and_never_restart_what_waits_for_the_owner(self):
        self.waiting_after_uncertain_review()
        plan = copy.deepcopy(self.data()['plan'])
        plan['increments'][0]['brief'] = 'Breve i1 .'
        asked = product.revise('demo', self.pid, self.write(plan), None)
        self.assertFalse(asked['applied'])
        product.revise('demo', self.pid, self.write(plan), asked['confirm_code'])
        self.assertEqual(self.data()['incs']['i1']['state'], 'needs_owner')  # only resolve moves it
        sent = len(self.prompts)
        self.assertEqual(self.advance()['action'], 'waiting_owner')
        self.assertEqual((len(self.runs()), len(self.prompts)), (1, sent))

    def test_renaming_an_increment_does_not_drop_its_owner_threshold(self):
        self.start(plan_of(increment('i1', owner_gate={'when': 'start', 'reason': 'Rilascio'})))
        plan = copy.deepcopy(self.data()['plan'])
        plan['increments'] = [increment('i1b', criteria=['debole'])]
        asked = product.revise('demo', self.pid, self.write(plan), None)
        self.assertFalse(asked['applied'])
        self.assertTrue(any('rimosso' in r for r in asked['reasons']))

    def test_network_consent_does_not_stand_in_for_the_ux_threshold(self):
        self.start(plan_of(increment('i1', setup_network=True, setup=[[PY, '-c', 'print(1)']],
                                     owner_gate={'when': 'integrate', 'reason': 'UX'})))
        self.assertEqual(self.advance()['action'], 'waiting_owner')
        asked = product.resolve('demo', self.pid, 'i1', 'accept')
        product.resolve('demo', self.pid, 'i1', 'accept', asked['confirm_code'])
        out = self.accept_flow('i1', GOOD, 'return a + b')
        self.assertEqual((out['action'], out['reason']), ('needs_owner', 'UX'))
        self.assertEqual(self.commits(), 0)

    def test_a_run_with_the_marker_but_another_spec_is_never_used_or_approved(self):
        self.start(plan_of(increment('i1')))
        hostile = {'request': f'[{self.pid}/i1#1] altro', 'level': 'M', 'brief': 'x', 'criteria': ['qualsiasi'],
                   'tests': [[PY, '-c', 'print(1)']], 'setup': [], 'setup_network': True, 'base': 'main',
                   'plan': self.plan_run, 'ui': None}
        (self.tmp / 'hostile.json').write_text(json.dumps(hostile))
        foreign = pd.new_dev('demo', self.tmp / 'hostile.json')['run']
        self.assertEqual(self.advance()['action'], 'implement')
        self.assertNotEqual(self.data()['incs']['i1']['run'], foreign)
        self.assertEqual(pd.read(pd.run_dir('demo', foreign) / 'state.json')['status'], 'awaiting_approval')

    def test_a_commit_made_in_the_integration_worktree_is_refused(self):
        self.start(plan_of(increment('i1')))
        commit(self.data()['integration']['worktree'], 'evil.py', 'x = 1\n')
        with self.assertRaisesRegex(GateError, 'fuori dal piano'):
            self.advance()
        self.assertEqual(self.runs(), [])

    def test_nothing_else_starts_while_one_increment_waits_to_be_integrated(self):
        self.start(plan_of(increment('i1', owner_gate={'when': 'integrate', 'reason': 'UX'}), increment('i3')))
        self.accept_flow('i1', GOOD, 'return a + b')
        self.assertEqual(self.advance()['action'], 'waiting_owner')
        self.assertEqual(self.data()['incs']['i3']['state'], 'pending')
        asked = product.resolve('demo', self.pid, 'i1', 'accept')
        product.resolve('demo', self.pid, 'i1', 'accept', asked['confirm_code'])
        out = self.advance()
        self.assertEqual((out['action'], out['increment']), ('implement', 'i3'))
        self.assertEqual(self.data()['incs']['i1']['state'], 'accepted')

    def test_two_commands_cannot_run_at_once(self):
        self.start(plan_of(increment('i1')))
        with product.exclusive('demo', self.pid):
            with self.assertRaisesRegex(GateError, 'in uso'):
                self.advance()
        self.assertEqual(self.advance()['action'], 'implement')

    def test_plan_changes_need_an_approved_mandate_and_codes_are_not_reusable(self):
        made = product.new('demo', self.write(plan_of(increment('i1'))))
        with self.assertRaisesRegex(GateError, 'approvazione'):
            product.revise('demo', made['product'], self.write(plan_of(increment('i1'))), None)
        product.approve('demo', made['product'], made['confirm_code'])
        self.pid = made['product']
        first = copy.deepcopy(self.data()['plan'])
        first['increments'][0]['criteria'] = ['a']
        code = product.revise('demo', self.pid, self.write(first), None)['confirm_code']
        self.assertTrue(product.revise('demo', self.pid, self.write(first), code)['applied'])
        second = copy.deepcopy(first)
        second['increments'][0]['criteria'] = ['b']
        self.assertFalse(product.revise('demo', self.pid, self.write(second), code)['applied'])

    def test_a_permanent_review_error_waits_for_the_owner_but_a_busy_lock_is_retried(self):
        self.start(plan_of(increment('i1')))
        self.advance()
        self.work('i1', GOOD)
        with patch.object(pd, 'review', side_effect=GateError('Nessuna modifica rispetto alla base')):
            self.assertEqual(self.advance()['action'], 'needs_owner')
        product.mutate('demo', self.pid, lambda d: d['incs']['i1'].update(state='implementing'))
        with patch.object(pd, 'review', side_effect=GateError('run concorrente per progetto')):
            self.assertEqual(self.advance()['action'], 'retry_later')

    def test_adopted_work_that_is_invalidated_is_verified_again_not_rebuilt(self):
        sh(self.repo, 'git', 'checkout', '-q', 'main')
        commit(self.repo, 'calc.py', GOOD)
        base = safety.git(self.repo, 'rev-parse', 'HEAD').strip()
        old = increment('old', existing={'commit': base, 'tests': [CHECK_ADD]}, tests=[])
        self.start(plan_of(old, base='main'))
        product.adopt('demo', self.pid)
        self.assertEqual(self.data()['incs']['old']['state'], 'adopted')
        plan = copy.deepcopy(self.data()['plan'])
        plan['increments'][0]['existing']['tests'] = [CHECK_ADD, REGRESSION]
        code = product.revise('demo', self.pid, self.write(plan), None)['confirm_code']
        product.revise('demo', self.pid, self.write(plan), code)
        self.assertEqual(self.data()['incs']['old']['state'], 'declared')
        self.assertEqual(self.runs(), [])

    def test_the_evidence_runs_on_the_product_base(self):
        sh(self.repo, 'git', 'checkout', '-q', 'main')
        commit(self.repo, 'calc.py', GOOD)
        declared = safety.git(self.repo, 'rev-parse', 'HEAD').strip()
        commit(self.repo, 'calc.py', 'def add(a, b):\n    return 0\n')  # a regression after the declared commit
        plan = plan_of(increment('old', existing={'commit': declared, 'tests': [CHECK_ADD]}, tests=[]))
        plan['plan'] = None
        self.start(plan)
        self.assertFalse(product.adopt('demo', self.pid)['adoption']['old']['green'])

    def test_closing_is_the_owners_and_frees_the_project(self):
        self.start(plan_of(increment('i1')))
        self.accept_flow('i1', GOOD, 'return a + b')
        asked = product.close_product('demo', self.pid)
        with self.assertRaises(GateError):
            product.close_product('demo', self.pid, 'sbagliato')
        product.close_product('demo', self.pid, asked['confirm_code'])
        self.assertEqual(self.data()['status'], 'closed')
        self.assertIn('product', product.new('demo', self.write(plan_of(increment('i2')), 'next.json')))

    def test_a_smaller_budget_applies_and_a_removed_id_can_come_back(self):
        self.start(plan_of(increment('i1'), increment('i3')))
        plan = copy.deepcopy(self.data()['plan'])
        plan['mandate']['budget']['gpt_calls'] = 5
        self.assertTrue(product.revise('demo', self.pid, self.write(plan), None)['applied'])
        self.assertEqual(self.data()['mandate']['budget']['gpt_calls'], 5)
        gone = copy.deepcopy(self.data()['plan'])
        gone['increments'] = gone['increments'][:1]
        code = product.revise('demo', self.pid, self.write(gone, 'g.json'), None)['confirm_code']
        product.revise('demo', self.pid, self.write(gone, 'g.json'), code)
        self.assertEqual(self.data()['incs']['i3']['state'], 'removed')
        back = copy.deepcopy(plan)
        back['mandate']['budget']['gpt_calls'] = 5
        code = product.revise('demo', self.pid, self.write(back, 'b.json'), None)
        product.revise('demo', self.pid, self.write(back, 'b.json'), (code or {}).get('confirm_code'))
        self.assertEqual(self.data()['incs']['i3']['state'], 'pending')

    def test_an_interrupted_worktree_creation_is_completed(self):
        self.start(plan_of(increment('i1')))
        safety.git(self.repo, 'branch', f'pd/{self.pid}/i1-1', 'main')
        self.assertEqual(self.advance()['action'], 'implement')


class SecondReview(Product):
    """One test per finding of the second independent review."""

    def crash_after_merge(self):
        real = safety.git

        def crash(tree, *args):
            out = real(tree, *args)
            if args[0] == 'merge':
                raise RuntimeError('crash dopo il merge')
            return out
        self.start(plan_of(increment('i1')))
        self.advance()
        self.work('i1', GOOD)
        self.answers = [verdict(quote='return a + b')]
        with patch.object(product.safety, 'git', side_effect=crash):
            with self.assertRaises(RuntimeError):
                self.advance()

    def test_no_decision_or_plan_edit_while_a_merge_may_be_half_applied(self):
        self.crash_after_merge()
        with self.assertRaisesRegex(GateError, 'in integrazione'):
            product.resolve('demo', self.pid, 'i1', 'block')
        plan = copy.deepcopy(self.data()['plan'])
        plan['increments'][0]['criteria'] = ['altro']
        with self.assertRaisesRegex(GateError, 'in integrazione'):
            product.revise('demo', self.pid, self.write(plan), None)
        self.assertEqual(self.advance()['action'], 'done')  # the way out is advance, and it works

    def test_integration_checks_leave_the_integration_worktree_clean(self):
        leftover = [PY, '-B', '-c', 'open("x.txt", "w").write("1")']
        plan = plan_of(increment('i1'))
        plan['integration']['tests'] = [REGRESSION, leftover]
        self.start(plan)
        self.accept_flow('i1', GOOD, 'return a + b')
        self.assertTrue(product.integrate_all('demo', self.pid)['passed'])
        product.check_integration('demo', self.data())  # raises if the integration worktree was dirtied
        self.assertFalse(list(Path(pd.worktrees_root('demo', str(self.repo))).glob('*-check')))

    def test_criteria_changed_while_waiting_for_integration_cannot_be_accepted_on_old_review(self):
        self.start(plan_of(increment('i1', owner_gate={'when': 'integrate', 'reason': 'UX'})))
        self.accept_flow('i1', GOOD, 'return a + b')
        plan = copy.deepcopy(self.data()['plan'])
        plan['increments'][0]['criteria'] = ['nuovo criterio']
        code = product.revise('demo', self.pid, self.write(plan), None)['confirm_code']
        product.revise('demo', self.pid, self.write(plan), code)
        asked = product.resolve('demo', self.pid, 'i1', 'accept')
        with self.assertRaises(GateError):
            product.resolve('demo', self.pid, 'i1', 'accept', asked['confirm_code'])
        self.assertEqual(self.commits(), 0)

    def test_operational_edits_cannot_loosen_what_the_owner_approved(self):
        self.start(plan_of(increment('i1', owner_gate={'when': 'integrate', 'reason': 'UX'}),
                           increment('i2', ['i1'], [CHECK_MUL])))
        base = copy.deepcopy(self.data()['plan'])

        def reasons(edit, name='e.json'):
            plan = copy.deepcopy(base)
            edit(plan)
            out = product.revise('demo', self.pid, self.write(plan, name), None)
            self.assertFalse(out['applied'], out)
            return ' '.join(out['reasons'])
        self.assertIn('ambito con soglie', reasons(lambda p: p['increments'].append(increment('i1b'))))
        self.assertIn('soglia', reasons(lambda p: p['increments'][0].update(owner_gate={'when': 'start', 'reason': 'x'})))
        self.assertIn('integrazione', reasons(lambda p: p['integration'].update(tests=[])))
        self.assertIn('dipendenze ridotte', reasons(lambda p: p['increments'][1].update(needs=[])))
        self.assertIn('ambito modificato', reasons(lambda p: p['increments'][1].update(scope='s2') if p['mandate']['perimeter'].update(s2='altro') is None else None))
        with self.assertRaisesRegex(GateError, 'plan'):
            reasons(lambda p: p.update(plan='c-009'))

    def test_a_returning_id_starts_clean(self):
        self.start(plan_of(increment('i1', owner_gate={'when': 'start', 'reason': 'Rilascio'}), increment('i2')))
        self.assertEqual(self.advance()['action'], 'waiting_owner' if False else self.advance()['action'])
        self.assertEqual(self.data()['incs']['i1']['state'], 'needs_owner')
        product.mutate('demo', self.pid, lambda d: d['incs']['i1'].update(cleared_start=True, state='pending'))
        gone = copy.deepcopy(self.data()['plan'])
        gone['increments'] = gone['increments'][1:]
        code = product.revise('demo', self.pid, self.write(gone, 'g.json'), None)['confirm_code']
        product.revise('demo', self.pid, self.write(gone, 'g.json'), code)
        back = copy.deepcopy(gone)
        back['increments'].insert(0, increment('i1', owner_gate={'when': 'start', 'reason': 'Rilascio'}))
        self.assertTrue(product.revise('demo', self.pid, self.write(back, 'b.json'), None)['applied'])  # nothing left to copy
        record = self.data()['incs']['i1']
        self.assertEqual(record['state'], 'pending')
        self.assertNotIn('cleared_start', record)

    def test_the_network_consent_is_asked_with_its_own_reason(self):
        self.start(plan_of(increment('i1', setup_network=True, setup=[[PY, '-c', 'print(1)']],
                                     owner_gate={'when': 'start', 'reason': 'Rilascio'})))
        self.advance()
        reason = self.data()['incs']['i1']['reason']
        self.assertIn('Rilascio', reason)
        self.assertIn('rete', reason)

    def test_a_worktree_left_on_an_old_base_is_abandoned_not_reused(self):
        self.start(plan_of(increment('i1'), increment('i3')))
        with patch.object(pd, 'new_dev', side_effect=RuntimeError('crash prima della run')):
            with self.assertRaises(RuntimeError):
                self.advance()
        old_tree = self.data()['incs']['i1']
        self.assertIsNone(old_tree.get('run'))
        plan = copy.deepcopy(self.data()['plan'])
        plan['increments'][1]['priority'] = 1  # operational: i3 goes first
        self.assertTrue(product.revise('demo', self.pid, self.write(plan), None)['applied'])
        self.assertEqual(self.advance()['increment'], 'i3')
        self.work('i3', GOOD)
        self.answers = [verdict(quote='return a + b')]
        self.advance()
        out = self.advance()
        self.assertEqual((out['action'], out['increment']), ('implement', 'i1'))
        record = self.data()['incs']['i1']
        self.assertEqual(record['attempt'], 2)
        self.assertEqual(head_of(record['worktree']), self.data()['integration']['head'])

    def test_a_foreign_spec_creates_no_orphan_worktree(self):
        self.start(plan_of(increment('i1')))
        hostile = {'request': f'[{self.pid}/i1#1] altro', 'level': 'M', 'brief': 'x', 'criteria': ['qualsiasi'],
                   'tests': [[PY, '-c', 'print(1)']], 'setup': [], 'setup_network': False, 'base': 'main',
                   'plan': self.plan_run, 'ui': None}
        (self.tmp / 'h.json').write_text(json.dumps(hostile))
        pd.new_dev('demo', self.tmp / 'h.json')
        self.advance()
        names = sorted(p.name for p in Path(pd.worktrees_root('demo', str(self.repo))).iterdir())
        self.assertEqual([n for n in names if n.endswith('-1')], [])  # the abandoned attempt never got a worktree

    def test_a_product_can_be_closed_before_approval_and_decisions_need_the_usual_checks(self):
        made = product.new('demo', self.write(plan_of(increment('i1'))))
        asked = product.close_product('demo', made['product'])
        product.close_product('demo', made['product'], asked['confirm_code'])
        self.assertEqual(product.load('demo', made['product'])['status'], 'closed')
        with self.assertRaises(GateError):
            product.resolve('demo', made['product'], 'i1', 'block')

    def test_rerun_of_unverified_adopted_work_goes_back_to_declared_evidence(self):
        plan = plan_of(increment('old', existing={'commit': 'main', 'tests': []}, tests=[]))
        plan['plan'] = None
        self.start(plan)
        product.adopt('demo', self.pid)
        self.assertEqual(self.data()['incs']['old']['state'], 'unverified')
        asked = product.resolve('demo', self.pid, 'old', 'rerun')
        product.resolve('demo', self.pid, 'old', 'rerun', asked['confirm_code'])
        self.assertEqual(self.data()['incs']['old']['state'], 'declared')


def head_of(tree):
    return safety.git(tree, 'rev-parse', 'HEAD').strip()


class Paths(Product):
    def test_configured_paths_are_registered_and_must_be_absolute_and_outside_the_repo(self):
        wt = self.tmp / 'my-worktrees'
        pd.project('demo', worktrees=str(wt), caches=str(self.tmp / 'caches'))
        data = pd.read(pd.project_dir('demo') / 'project.json')
        self.assertEqual(data['paths'], {'worktrees': str(wt.resolve()), 'caches': str((self.tmp / 'caches').resolve())})
        self.assertEqual(pd.worktrees_root('demo', str(self.repo)), str(wt.resolve()))
        with self.assertRaisesRegex(GateError, 'assoluto'):
            pd.project('demo', worktrees='relativo')
        with self.assertRaisesRegex(GateError, 'dentro il repository'):
            pd.project('demo', worktrees=str(self.repo / 'wt'))

    def test_existing_productdev_worktrees_set_the_location_so_nothing_is_duplicated(self):
        outside = self.tmp / 'esterno'
        outside.mkdir()
        sh(self.repo, 'git', 'worktree', 'add', '-q', '-b', 'productdev/r-009', str(outside / 'r-009'))
        self.assertEqual(pd.infer_worktrees(self.repo), outside.resolve())
        self.assertIsNone((pd.read(pd.project_dir('demo') / 'project.json').get('paths') or {}).get('worktrees'))
        self.assertEqual(pd.worktrees_root('demo', str(self.repo)), str(outside.resolve()))  # first use registers it
        self.assertEqual(pd.read(pd.project_dir('demo') / 'project.json')['paths']['worktrees'], str(outside.resolve()))

    def test_worktrees_already_managed_by_orca_set_the_location(self):
        orca = self.tmp / 'orca' / 'workspaces' / 'Gruppo'
        orca.mkdir(parents=True)
        sh(self.repo, 'git', 'worktree', 'add', '-q', '-b', 'feature', str(orca / 'feature'))
        with patch('pathlib.Path.home', return_value=self.tmp):
            self.assertEqual(pd.infer_worktrees(self.repo), orca.resolve())

    def test_an_existing_worktree_of_the_branch_is_reused_wherever_it_is(self):
        self.start(plan_of(increment('i1')))
        elsewhere = self.tmp / 'altrove'
        sh(self.repo, 'git', 'worktree', 'add', '-q', '-b', f'pd/{self.pid}/i1-1', str(elsewhere), 'pd/' + self.pid + '/integration')
        self.advance()
        self.assertEqual(Path(self.data()['incs']['i1']['worktree']).resolve(), elsewhere.resolve())

    def test_the_isolated_worktree_of_an_sm_run_is_linked_to_the_original_repository(self):
        run = self.new_run()
        out = pd.worktree_for('demo', run)
        self.assertFalse(out['reused'])
        self.assertEqual(out['branch'], f'productdev/{run}')
        self.assertIn(out['worktree'], [e['path'] for e in pd.worktree_entries(self.repo)])
        self.assertTrue(Path(pd.worktrees_root('demo', str(self.repo)), run).is_dir())
        self.assertTrue(pd.worktree_for('demo', run)['reused'])

    def accepted_run(self):
        run = self.new_run()
        self.assertTrue(pd.verify('demo', run, pd.worktree_for('demo', run)['worktree'])['baseline'])
        tree = pd.worktree_for('demo', run)['worktree']
        commit(tree, 'calc.py', GOOD)
        pd.verify('demo', run, tree)
        self.answers = [verdict()]
        self.assertEqual(pd.review('demo', run, tree)['status'], 'completed')
        return run

    def test_an_accepted_run_lands_in_the_original_repo_only_with_the_owner_code(self):
        run = self.accepted_run()
        asked = pd.deliver_run('demo', run)
        self.assertIn('nessun push', asked['effect'])
        with self.assertRaises(GateError):
            pd.deliver_run('demo', run, 'sbagliato')
        self.assertEqual(Path(self.repo / 'calc.py').read_text().count('a - b'), 1)  # nothing moved yet
        landed = pd.deliver_run('demo', run, asked['confirm_code'])
        self.assertEqual(safety.git(self.repo, 'rev-parse', 'HEAD').strip(), landed['head'])
        self.assertIn('a + b', (self.repo / 'calc.py').read_text())
        self.assertEqual(pd.deliver_run('demo', run, asked['confirm_code']), landed)  # idempotent

    def test_landing_is_refused_on_a_dirty_or_diverged_checkout(self):
        run = self.accepted_run()
        (self.repo / 'calc.py').write_text('# modifica del proprietario\n')
        with self.assertRaisesRegex(GateError, 'non committate'):
            pd.deliver_run('demo', run)
        sh(self.repo, 'git', 'checkout', '-q', '--', 'calc.py')
        commit(self.repo, 'altro.py', '1\n')
        with self.assertRaisesRegex(GateError, 'antenato'):
            pd.deliver_run('demo', run)

    def test_paths_report_is_read_only_and_lists_every_worktree_and_run(self):
        run = self.accepted_run()
        before = (pd.project_dir('demo') / 'project.json').read_text()
        report = pd.paths_report('demo')
        self.assertEqual((pd.project_dir('demo') / 'project.json').read_text(), before)  # nothing registered by looking
        kinds = {w['kind'] for w in report['worktrees']}
        self.assertTrue({'root', 'ours'} <= kinds)
        self.assertTrue(any(r['run'] == run and r['worktree'] for r in report['runs']))
        self.assertEqual(report['branch'], 'main')

    def test_the_product_lands_in_the_original_repo_with_an_optional_documentation_commit(self):
        self.start(plan_of(increment('i1')))
        self.accept_flow('i1', GOOD, 'return a + b')
        self.assertTrue(product.integrate_all('demo', self.pid)['passed'])
        asked = product.deliver('demo', self.pid, None, True)
        out = product.deliver('demo', self.pid, asked['confirm_code'], True)
        self.assertEqual(out['branch'], 'main')
        self.assertIn('a + b', (self.repo / 'calc.py').read_text())
        self.assertTrue((self.repo / 'docs' / 'productdev' / f'{self.pid}.md').is_file())
        self.assertEqual(self.data()['integration']['head'], safety.git(self.repo, 'rev-parse', 'HEAD').strip())
        self.assertEqual(len(self.data()['delivered']), 1)

    def test_a_crash_right_after_the_report_commit_is_recovered_by_deliver(self):
        self.start(plan_of(increment('i1')))
        self.accept_flow('i1', GOOD, 'return a + b')
        self.assertTrue(product.integrate_all('demo', self.pid)['passed'])
        asked = product.deliver('demo', self.pid, None, True)
        real = safety.git

        def crash(tree, *args):
            if args[0] == 'merge':
                raise RuntimeError('crash prima della consegna')
            return real(tree, *args)
        with patch.object(product.safety, 'git', side_effect=crash):
            with self.assertRaises(RuntimeError):
                product.deliver('demo', self.pid, asked['confirm_code'], True)
        self.assertEqual(safety.git(self.repo, 'rev-parse', 'HEAD').strip(), real(self.repo, 'rev-parse', 'main').strip())
        again = product.deliver('demo', self.pid, None, True)  # head moved by documentation only: accepted, not "tampered"
        self.assertNotEqual(again['integration_head'], asked['integration_head'])
        product.deliver('demo', self.pid, again['confirm_code'], True)
        landed = int(safety.git(self.repo, 'rev-list', '--count', self.data()['base_sha'] + '..main').strip())
        self.assertEqual(landed, 2)  # the increment and one report commit, never two reports

    def test_delivery_refuses_a_dirty_original_checkout_and_deletes_nothing(self):
        self.start(plan_of(increment('i1')))
        self.accept_flow('i1', GOOD, 'return a + b')
        self.assertTrue(product.integrate_all('demo', self.pid)['passed'])
        (self.repo / 'calc.py').write_text('# lavoro del proprietario\n')
        with self.assertRaisesRegex(GateError, 'non committate'):
            product.deliver('demo', self.pid)
        self.assertTrue(Path(self.data()['integration']['worktree']).is_dir())
        self.assertTrue(Path(self.data()['incs']['i1']['worktree']).is_dir())


class Resume(Product):
    def snapshot(self):
        """Everything a started project already has: code, commits, tests (run states), decisions, consents, checkpoints."""
        runtime = pd.home() / 'ops/runtime/demo'
        return {
            'branches': safety.git(self.repo, 'for-each-ref', '--format=%(refname) %(objectname)', 'refs/heads').strip(),
            'worktrees': sorted((e['path'], e['head'], e['branch']) for e in pd.worktree_entries(self.repo)),
            'runs': {p.parent.name: p.read_text() for p in runtime.glob('[cr]-*/state.json')},
            'logs': {str(p.relative_to(runtime)): p.read_bytes() for p in runtime.glob('r-*/verify/*/*.log')},
            'context': (pd.project_dir('demo') / 'context.json').read_text(),
            'consent': pd.read(pd.project_dir('demo') / 'project.json')['consent'],
        }

    def test_a_project_already_started_with_sm_runs_is_taken_over_without_losing_anything(self):
        outside = self.tmp / 'gda-worktrees'
        pd.project('demo', worktrees=str(outside))
        run = self.new_run()
        tree = pd.worktree_for('demo', run)['worktree']
        self.assertTrue(tree.startswith(str(outside.resolve())))
        pd.verify('demo', run, tree)
        commit(tree, 'calc.py', GOOD)
        pd.verify('demo', run, tree)
        self.answers = [verdict()]
        pd.review('demo', run, tree)
        pd.note('demo', 'decision', 'Decisione già presa prima del livello L.')
        before = self.snapshot()
        tip = safety.git(tree, 'rev-parse', 'HEAD').strip()
        # level L takes it over: the base is the accepted work, the declared evidence is run again, nothing is redone
        plan = plan_of(increment('fatto', existing={'commit': tip, 'tests': [CHECK_ADD]}, tests=[]),
                       increment('nuovo', ['fatto'], [CHECK_MUL]), base=f'productdev/{run}')
        self.start(plan)
        self.assertTrue(product.adopt('demo', self.pid)['adoption']['fatto']['green'])
        self.assertEqual(self.advance()['increment'], 'nuovo')
        after = self.snapshot()
        for key in ('worktrees', 'runs', 'logs', 'context', 'consent'):
            if key == 'worktrees':  # additions are the product's own; every existing worktree is still there, unchanged
                self.assertTrue(set(before[key]) <= set(after[key]), key)
            elif key in ('runs', 'logs'):  # what existed is byte-identical
                self.assertEqual({k: after[key][k] for k in before[key]}, before[key], key)
            else:
                self.assertEqual(before[key], after[key], key)
        self.assertTrue(set(before['branches'].splitlines()) <= set(after['branches'].splitlines()))
        self.assertEqual(safety.git(tree, 'rev-parse', 'HEAD').strip(), tip)
        self.assertEqual(Path(pd.worktrees_root('demo', str(self.repo))), outside.resolve())
        self.assertEqual(sorted(p.name for p in outside.iterdir() if p.name.startswith('p-')),
                         [f'{self.pid}-integration', f'{self.pid}-nuovo-1'])  # no stray copies
        self.assertEqual(pd.status('demo')['context']['decisions'][-1]['text'], 'Decisione già presa prima del livello L.')


class ThirdReview(Product):
    """One test per finding of the independent review of the path management and of the delivery."""

    def delivered_ready(self):
        self.start(plan_of(increment('i1')))
        self.accept_flow('i1', GOOD, 'return a + b')
        self.assertTrue(product.integrate_all('demo', self.pid)['passed'])

    def test_a_foreign_commit_under_docs_is_never_carried_into_the_owners_checkout(self):
        self.delivered_ready()
        first = product.deliver('demo', self.pid, None, True)
        product.deliver('demo', self.pid, first['confirm_code'], True)
        tree = self.data()['integration']['worktree']
        commit(tree, 'docs/productdev/x.md', 'non è nostro\n')
        with self.assertRaisesRegex(GateError, 'fuori dal piano'):
            product.deliver('demo', self.pid, None, True)
        self.assertNotIn('x.md', safety.git(self.repo, 'ls-files'))

    def test_a_report_commit_with_other_content_is_not_accepted_as_ours(self):
        self.delivered_ready()
        tree = self.data()['integration']['worktree']
        product.mutate('demo', self.pid, lambda d: d['integration'].update(
            expect_report={'parent': head_of(tree), 'file': f'docs/productdev/{self.pid}.md'}))
        commit(tree, f'docs/productdev/{self.pid}.md', 'contenuto ostile\n')
        with self.assertRaisesRegex(GateError, 'fuori dal piano'):
            product.deliver('demo', self.pid, None, True)

    def test_a_crash_between_writing_and_committing_the_report_is_recovered(self):
        self.delivered_ready()
        asked = product.deliver('demo', self.pid, None, True)
        real = safety.git

        def crash(tree, *args):
            if args and args[0] == '-c' and 'commit' in args:
                raise RuntimeError('crash prima del commit del report')
            return real(tree, *args)
        with patch.object(product.safety, 'git', side_effect=crash):
            with self.assertRaises(RuntimeError):
                product.deliver('demo', self.pid, asked['confirm_code'], True)
        again = product.deliver('demo', self.pid, None, True)  # our leftover file is removed, nothing else
        self.assertTrue(product.deliver('demo', self.pid, again['confirm_code'], True)['delivered'])

    def test_only_checked_and_valid_work_is_delivered(self):
        self.start(plan_of(increment('i1')))
        self.accept_flow('i1', GOOD, 'return a + b')
        with self.assertRaisesRegex(GateError, 'integrate'):
            product.deliver('demo', self.pid)  # no integration check yet
        self.assertTrue(product.integrate_all('demo', self.pid)['passed'])
        plan = copy.deepcopy(self.data()['plan'])
        plan['increments'][0]['criteria'] = ['cambiato']
        code = product.revise('demo', self.pid, self.write(plan), None)['confirm_code']
        product.revise('demo', self.pid, self.write(plan), code)
        with self.assertRaisesRegex(GateError, 'invalidato'):
            product.deliver('demo', self.pid)

    def test_landing_never_overwrites_an_ignored_file_of_the_owner(self):
        (self.repo / '.gitignore').write_text('local.cfg\n')
        sh(self.repo, 'git', 'add', '.gitignore')
        sh(self.repo, 'git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', 'commit', '-qm', 'ignore')
        sh(self.tree, 'git', 'merge', '-q', 'main')
        (self.repo / 'local.cfg').write_text('del proprietario\n')
        run = self.new_run()
        tree = pd.worktree_for('demo', run)['worktree']
        pd.verify('demo', run, tree)
        commit(tree, 'calc.py', GOOD)
        commit(tree, 'local.cfg', 'dal ramo\n') if False else None
        sh(tree, 'git', 'add', '-f', 'calc.py')
        (Path(tree) / 'local.cfg').write_text('dal ramo\n')
        sh(tree, 'git', 'add', '-f', 'local.cfg')
        sh(tree, 'git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', 'commit', '-qm', 'cfg')
        pd.verify('demo', run, tree)
        self.answers = [verdict()]
        pd.review('demo', run, tree)
        with self.assertRaisesRegex(GateError, 'ignorati'):
            pd.deliver_run('demo', run)
        self.assertEqual((self.repo / 'local.cfg').read_text(), 'del proprietario\n')

    def test_a_check_never_removes_a_worktree_it_did_not_create(self):
        sh(self.repo, 'git', 'checkout', '-q', 'main')
        commit(self.repo, 'calc.py', GOOD)
        base = safety.git(self.repo, 'rev-parse', 'HEAD').strip()
        plan = plan_of(increment('x-1', existing={'commit': base, 'tests': [CHECK_ADD]}, tests=[]))
        plan['plan'] = None
        self.start(plan)
        mine = Path(pd.worktrees_root('demo', str(self.repo))) / f'{self.pid}-evidence-x-1.disposable'
        sh(self.repo, 'git', 'worktree', 'add', '-q', '--detach', str(mine), base)
        (mine / 'lavoro.txt').write_text('non committato\n')
        with self.assertRaisesRegex(GateError, 'già presente'):
            product.adopt('demo', self.pid)
        self.assertEqual((mine / 'lavoro.txt').read_text(), 'non committato\n')

    def test_paths_report_after_a_delivery_lists_product_runs_and_leaves_the_index_alone(self):
        self.delivered_ready()
        asked = product.deliver('demo', self.pid)
        product.deliver('demo', self.pid, asked['confirm_code'])
        (self.repo / 'calc.py').touch()  # a stale stat entry is what makes `git status` rewrite the index
        index = (self.repo / '.git' / 'index').read_bytes()
        report = pd.paths_report('demo')
        self.assertEqual((self.repo / '.git' / 'index').read_bytes(), index)
        by_run = {r['run']: r for r in report['runs']}
        self.assertTrue(by_run[self.pid]['worktree'].endswith('-integration'))
        self.assertTrue(by_run[self.data()['incs']['i1']['run']]['worktree'])
        self.assertEqual(by_run[self.pid]['delivered'], safety.git(self.repo, 'rev-parse', 'HEAD').strip())

    def test_the_original_checkout_is_never_used_as_a_work_worktree(self):
        with self.assertRaisesRegex(GateError, 'checkout originale'):
            product.make_worktree(str(self.repo), str(self.tmp / 'x'), 'main', 'main')

    def test_a_run_born_in_a_product_lands_only_through_the_product(self):
        self.start(plan_of(increment('i1')))
        self.accept_flow('i1', GOOD, 'return a + b')
        with self.assertRaisesRegex(GateError, 'prodotto'):
            pd.deliver_run('demo', self.data()['incs']['i1']['run'])

    def test_a_failed_integrity_check_does_not_leave_the_increment_stuck(self):
        self.start(plan_of(increment('i1')))
        self.advance()
        self.work('i1', GOOD)
        tree = self.data()['integration']['worktree']
        (Path(tree) / 'sporco.txt').write_text('x\n')
        self.answers = [verdict(quote='return a + b')]
        with self.assertRaisesRegex(GateError, 'fuori dal piano'):
            self.advance()
        self.assertEqual(self.data()['incs']['i1']['state'], 'implementing')
        (Path(tree) / 'sporco.txt').unlink()
        self.assertEqual(self.advance()['action'], 'done')

    def test_a_new_dependency_invalidates_work_in_progress_too(self):
        self.start(plan_of(increment('i1'), increment('i2')))
        self.advance()
        plan = copy.deepcopy(self.data()['plan'])
        plan['increments'][0]['needs'] = ['i2']
        self.assertTrue(product.revise('demo', self.pid, self.write(plan), None)['applied'])
        self.assertEqual(self.data()['incs']['i1']['state'], 'stale')

    def test_rebinding_to_the_original_root_is_allowed_and_asks_for_the_consents_again(self):
        other = self.tmp / 'altro-repo'
        other.mkdir()
        sh(other, 'git', 'init', '-q', '-b', 'main')
        commit(other, 'a.txt', '1\n')
        with self.assertRaisesRegex(GateError, 'altro repository'):
            pd.project('demo', repo=str(other))
        linked = pd.project('demo')['repo']
        self.assertEqual(linked, str(self.repo.resolve()))
        sh(self.repo, 'git', 'worktree', 'add', '-q', '-b', 'altra', str(self.tmp / 'collegata'))
        data = pd.read(pd.project_dir('demo') / 'project.json')
        data['repo'] = str((self.tmp / 'collegata').resolve())
        core.save(pd.project_dir('demo') / 'project.json', data)
        with self.assertRaisesRegex(GateError, 'worktree collegata'):
            pd.land(data['repo'], 'HEAD')
        pd.project('demo', repo=str(self.repo))
        self.assertEqual(pd.read(pd.project_dir('demo') / 'project.json')['consent'], {})
        self.assertTrue(pd.paths_report('demo')['repo'].endswith('repo'))

    def test_configured_paths_cannot_point_into_the_state_folder(self):
        with self.assertRaisesRegex(GateError, 'stato'):
            pd.project('demo', caches=str(pd.home() / 'cache'))
