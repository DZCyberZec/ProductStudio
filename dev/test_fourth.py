"""One test per finding of the fourth independent review (parts A and B)."""
import contextlib
import copy
import io
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

import core
import probe
import product
import productdev as pd
import safety
from core import GateError
from test_product import (CHECK_ADD, CHECK_MUL, GOOD, MUL, PY, REGRESSION, Product, commit, increment, plan_of, sh, verdict)
from test_productdev import CONSULT, Base


class Evidence(Product):
    def delivered_ready(self, *incs):
        self.start(plan_of(*incs))
        self.accept_flow('i1', GOOD, 'return a + b')
        self.assertTrue(product.integrate_all('demo', self.pid)['passed'])

    def test_a_check_made_before_the_plan_changed_cannot_authorize_delivery(self):
        self.delivered_ready(increment('i1'))
        plan = copy.deepcopy(self.data()['plan'])
        plan['integration']['tests'] = [REGRESSION, [PY, '-B', '-c', 'assert False']]
        code = product.revise('demo', self.pid, self.write(plan), None)['confirm_code']
        product.revise('demo', self.pid, self.write(plan), code)
        with self.assertRaisesRegex(GateError, 'integrate'):
            product.deliver('demo', self.pid)  # the old check never ran the new test
        self.assertFalse(product.integrate_all('demo', self.pid)['passed'])
        with self.assertRaisesRegex(GateError, 'integrate'):
            product.deliver('demo', self.pid)

    def test_adopted_work_added_after_the_check_changes_what_was_vouched_for(self):
        self.delivered_ready(increment('i1'))
        before = product.fingerprint(self.data())
        product.mutate('demo', self.pid, lambda d: d['incs']['i1'].update(state='declared'))
        self.assertNotEqual(product.fingerprint(self.data()), before)
        with self.assertRaisesRegex(GateError, 'integrate|Lavoro'):
            product.deliver('demo', self.pid)

    def test_codes_do_not_work_across_projects(self):
        plan = product.check_plan(plan_of(increment('i1')))
        self.assertNotEqual(product.approval_code('uno', 'p-001', plan), product.approval_code('due', 'p-001', plan))


class Authorization(Product):
    def test_adopted_work_cannot_carry_thresholds_network_or_setup(self):
        for extra in ({'owner_gate': {'when': 'integrate', 'reason': 'UX'}}, {'setup_network': True},
                      {'setup': [[PY, '-c', 'print(1)']]}):
            with self.assertRaisesRegex(GateError, 'existing'):
                product.check_plan(plan_of(increment('x', existing={'commit': 'main', 'tests': [CHECK_ADD]}, tests=[], **extra)))

    def test_only_unfinished_work_can_be_blocked(self):
        self.start(plan_of(increment('i1')))
        self.accept_flow('i1', GOOD, 'return a + b')
        asked = product.resolve('demo', self.pid, 'i1', 'block')
        with self.assertRaisesRegex(GateError, 'non concluso'):
            product.resolve('demo', self.pid, 'i1', 'block', asked['confirm_code'])

    def test_a_leftover_integration_branch_or_a_second_project_on_the_same_repository_is_refused(self):
        made = product.new('demo', self.write(plan_of(increment('i1'))))
        commit(self.repo, 'altro.txt', '1\n')
        safety.git(self.repo, 'branch', f'pd/{made["product"]}/integration', 'main')
        with self.assertRaisesRegex(GateError, 'esiste già'):
            product.approve('demo', made['product'], made['confirm_code'])
        with self.assertRaisesRegex(GateError, 'già registrato'):
            pd.project('altro', repo=str(self.repo))

    def test_an_approved_rerun_is_not_blocked_by_the_increment_budget(self):
        self.start(plan_of(increment('i1'), budget={'gpt_calls': 12, 'increments': 1}))
        self.advance()
        self.work('i1', GOOD)
        self.answers = [core.CallTimeout('timeout')]
        with patch.object(pd, 'was_sent', return_value=True):
            self.advance()
        asked = product.resolve('demo', self.pid, 'i1', 'rerun')
        product.resolve('demo', self.pid, 'i1', 'rerun', asked['confirm_code'])
        self.assertEqual(self.advance()['action'], 'implement')  # a new attempt of the same increment is not a new increment

    def test_a_new_increment_to_adopt_by_evidence_is_scope_growth(self):
        self.start(plan_of(increment('i1')))
        plan = copy.deepcopy(self.data()['plan'])
        plan['increments'].append(increment('x', existing={'commit': 'main', 'tests': [CHECK_ADD]}, tests=[]))
        out = product.revise('demo', self.pid, self.write(plan), None)
        self.assertFalse(out['applied'])
        self.assertTrue(any('adottare' in r for r in out['reasons']))

    def test_the_review_of_a_product_run_cannot_bypass_the_product_budget(self):
        self.start(plan_of(increment('i1')))
        self.advance()
        self.work('i1', GOOD)
        run = self.data()['incs']['i1']['run']
        with self.assertRaisesRegex(GateError, 'prodotto'):
            pd.review('demo', run, self.data()['incs']['i1']['worktree'])
        pd.verify('demo', run, self.data()['incs']['i1']['worktree'])
        self.assertIn('sections', pd.review('demo', run, self.data()['incs']['i1']['worktree'], dry_run=True))


class Resume(Product):
    def fake_call(self, folder, role, provider, prompt, model, effort, output_schema=None):
        """Like the bridge: a completed receipt is replayed, never sent again."""
        folder.mkdir(parents=True, exist_ok=True)
        receipt = folder / f'{role}.receipt.json'
        if receipt.exists():
            self.replays = getattr(self, 'replays', 0) + 1
            return (folder / f'{role}.txt').read_text(), {'usage': {}, 'session_id': 's'}
        self.prompts.append(prompt)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        text = json.dumps(answer)
        (folder / f'{role}.txt').write_text(text)
        receipt.write_text(json.dumps({'role': role, 'status': 'completed', 'input_sha256': core.digest(prompt)}))
        return text, {'usage': {}, 'session_id': 's'}

    def test_an_answer_received_but_not_recorded_is_read_back_never_asked_again(self):
        self.start(plan_of(increment('i1')))
        self.advance()
        self.work('i1', GOOD)
        self.answers = [verdict(quote='return a + b')]
        before = len(self.prompts)
        with patch.object(pd.core, 'review_accepts', side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.advance()
        self.assertEqual(len(self.prompts), before + 1)
        self.assertEqual(self.advance()['action'], 'done')
        self.assertEqual((len(self.prompts), self.replays), (before + 1, 1))  # one send, one replay
        self.assertEqual(self.data()['incs']['i1']['state'], 'accepted')

    def test_a_run_in_an_unexpected_state_waits_for_the_owner_instead_of_looping(self):
        self.start(plan_of(increment('i1')))
        self.advance()
        run = self.data()['incs']['i1']['run']
        with core.RunState(pd.home(), 'demo', run) as state:
            state.data['status'] = 'active'
            state.save()
        self.assertEqual(self.advance()['action'], 'needs_owner')
        asked = product.resolve('demo', self.pid, 'i1', 'rerun')
        product.resolve('demo', self.pid, 'i1', 'rerun', asked['confirm_code'])
        self.assertEqual(self.advance()['action'], 'implement')

    def test_a_run_created_halfway_is_abandoned_not_adopted(self):
        self.start(plan_of(increment('i1')))
        real = pd.new_dev

        def half(*args, **kwargs):
            made = real(*args, **kwargs)
            path = pd.run_dir('demo', made['run']) / 'state.json'
            state = pd.read(path)
            state.pop('kind')
            state['status'] = 'active'
            core.save(path, state)
            raise RuntimeError('crash a metà')
        with patch.object(pd, 'new_dev', side_effect=half):
            with self.assertRaises(RuntimeError):
                self.advance()
        self.assertEqual(self.advance()['action'], 'implement')
        self.assertEqual(self.data()['incs']['i1']['attempt'], 2)
        self.assertEqual(len(self.runs()), 2)

    def test_invalidation_reaches_work_that_needs_adopted_work(self):
        sh(self.repo, 'git', 'checkout', '-q', 'main')
        commit(self.repo, 'calc.py', MUL)
        a = increment('a', existing={'commit': 'main', 'tests': [CHECK_ADD]}, tests=[])
        b = increment('b', ['a'], existing={'commit': 'main', 'tests': [CHECK_MUL]}, tests=[])
        c = increment('c', ['b'], [CHECK_MUL])
        self.start(plan_of(c, b, a))
        product.adopt('demo', self.pid)
        self.assertEqual({i: self.data()['incs'][i]['state'] for i in 'ab'}, {'a': 'adopted', 'b': 'adopted'})
        product.mutate('demo', self.pid, lambda d: d['incs']['c'].update(state='accepted', def_=None))
        plan = copy.deepcopy(self.data()['plan'])
        by = {i['id']: i for i in plan['increments']}
        by['a']['existing']['tests'] = [CHECK_ADD, REGRESSION]
        code = product.revise('demo', self.pid, self.write(plan), None)['confirm_code']
        product.revise('demo', self.pid, self.write(plan), code)
        self.assertEqual({i: self.data()['incs'][i]['state'] for i in 'abc'}, {'a': 'declared', 'b': 'declared', 'c': 'stale'})

    def test_a_report_already_committed_is_restored_after_a_crash_not_deleted(self):
        self.start(plan_of(increment('i1'), increment('i2', ['i1'], [CHECK_MUL], owner_gate={'when': 'start', 'reason': 'Dopo la prima consegna'})))
        self.accept_flow('i1', GOOD, 'return a + b')
        self.assertEqual(self.advance()['action'], 'waiting_owner')  # i2 waits for its start threshold
        self.assertTrue(product.integrate_all('demo', self.pid)['passed'])
        first = product.deliver('demo', self.pid, None, True)
        product.deliver('demo', self.pid, first['confirm_code'], True)
        asked = product.resolve('demo', self.pid, 'i2', 'accept')
        product.resolve('demo', self.pid, 'i2', 'accept', asked['confirm_code'])
        self.assertEqual(self.advance()['increment'], 'i2')
        self.work('i2', MUL)
        self.answers = [verdict(quote='return a * b')]
        self.advance()
        self.assertTrue(product.integrate_all('demo', self.pid)['passed'])
        asked = product.deliver('demo', self.pid, None, True)
        real = safety.git

        def crash(tree, *args):
            if args and args[0] == '-c' and 'commit' in args:
                raise RuntimeError('crash prima del commit')
            return real(tree, *args)
        with patch.object(product.safety, 'git', side_effect=crash):
            with self.assertRaises(RuntimeError):
                product.deliver('demo', self.pid, asked['confirm_code'], True)
        again = product.deliver('demo', self.pid, None, True)
        status = safety.git(self.data()['integration']['worktree'], 'status', '--porcelain')
        self.assertNotIn('D ', status)
        self.assertTrue(product.deliver('demo', self.pid, again['confirm_code'], True)['delivered'])


class Packets(Base):
    def test_pinned_configuration_cannot_hide_sources_or_tests_from_the_reviewer(self):
        self.assertIn('dev/review.json', pd.pinned_files())
        self.assertIn('dev/timeouts.json', pd.pinned_files())
        for pattern in ('*.py', 'src/*.ts', '*.snap', 'tests/*', 'spec_helper.rb'):
            (pd.home() / 'review.json').write_text(json.dumps({'summarize_only': [pattern]}))
            with self.assertRaisesRegex(GateError, 'nasconderebbe'):
                pd.review_config()
        (pd.home() / 'review.json').write_text(json.dumps({'summarize_only': ['*.min.js', 'poetry.lock']}))
        self.assertEqual(pd.review_config()['summarize_only'], ['*.min.js', 'poetry.lock'])

    def test_a_failing_log_keeps_its_full_tail_and_a_green_one_is_capped(self):
        settings = pd.review_config()
        text = 'x' * 50_000
        self.assertEqual(len(pd.log_text(text, 1, settings)), settings['log_tail_red'] + len(f'[solo ultimi {settings["log_tail_red"]} caratteri]\n'))
        self.assertTrue(pd.log_text(text, 0, settings).startswith('[solo ultimi 6000'))

    def test_file_names_that_look_like_pathspecs_are_diffed_literally(self):
        for name in (':memo.txt', 'a[1].txt', 'a1.txt'):
            (self.repo / name).write_text('base\n')
        sh(self.repo, 'git', 'add', '-A')
        sh(self.repo, 'git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', 'commit', '-qm', 'nomi strani')
        sh(self.tree, 'git', 'merge', '-q', 'main')
        spec = {'request': 'x', 'level': 'S', 'brief': 'y', 'criteria': ['c'], 'tests': [[PY, '-B', '-c', 'import calc; assert calc.add(2, 2) == 4']],
                'setup': [], 'setup_network': False, 'base': 'main', 'plan': None, 'ui': None}
        (self.tmp / 'spec.json').write_text(json.dumps(spec))
        made = pd.new_dev('demo', self.tmp / 'spec.json')
        pd.approve('demo', made['run'], made['confirm_code'])
        pd.verify('demo', made['run'], self.tree)
        (self.tree / ':memo.txt').write_text('base\nriga-memo\n')
        (self.tree / 'a[1].txt').write_text('base\nriga-parentesi\n')
        (self.tree / 'a1.txt').write_text('base\nnon-toccare\n')
        (self.tree / 'calc.py').write_text(GOOD)
        sh(self.tree, 'git', 'add', '-A')
        sh(self.tree, 'git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', 'commit', '-qm', 'modifiche')
        pd.verify('demo', made['run'], self.tree)
        self.answers = [verdict()]
        pd.review('demo', made['run'], self.tree)
        diff = self.prompts[-1].split('=== DIFF ===', 1)[1].split('=== ', 1)[0]
        self.assertIn('+riga-memo', diff)  # the file whose name looks like pathspec magic is not lost
        self.assertIn('+riga-parentesi', diff)
        self.assertEqual(diff.count('+riga-parentesi'), 1)  # and a[1].txt does not drag in a1.txt twice

    def test_the_model_window_cap_does_not_depend_on_this_machine(self):
        fake = Path(self.tmp / 'senza-cache')
        fake.mkdir()
        with patch('pathlib.Path.home', return_value=fake):
            self.assertEqual(pd.packet_limit(), (400_000, 'review.json'))


class Probing(Base):
    def test_the_cli_command_runs_through_main_and_validates_the_run_id(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(pd.main(['probe', 'demo', '--sample', '0']), 0)
        self.assertEqual(json.loads(out.getvalue())['open_calls'], [])
        with self.assertRaisesRegex(GateError, 'non valido'):
            probe.probe('demo', '../x', sample=0)

    def test_a_call_that_never_started_is_told_apart_from_a_vanished_process(self):
        run = pd.new_run_id('demo', 'c')
        with core.RunState(pd.home(), 'demo', run) as state:
            state.data.update(kind='consult', mode='strategy', status='running', calls=[{'n': 1, 'role': 'strategy', 'status': 'submitted'}])
            state.save()
        folder = pd.run_dir('demo', run) / 'calls' / '01'
        folder.mkdir(parents=True)
        core.save(folder / 'strategy.receipt.json', {'role': 'strategy', 'status': 'submitted', 'started_at': 1.0, 'timeout_seconds': 600})
        self.assertEqual(probe.probe('demo', run, sample=0)['open_calls'][0]['verdict'], 'mai_partita')


class Throwaway(Product):
    def test_a_leftover_check_folder_stops_the_next_check_and_the_check_needs_an_approved_product(self):
        self.start(plan_of(increment('i1')))
        self.accept_flow('i1', GOOD, 'return a + b')
        leftover = Path(pd.worktrees_root('demo', str(self.repo))) / f'{self.pid}-check.disposable'
        leftover.mkdir(parents=True)
        with self.assertRaisesRegex(GateError, 'già presente'):
            product.integrate_all('demo', self.pid)
        self.assertTrue(leftover.exists())  # never removed by us
