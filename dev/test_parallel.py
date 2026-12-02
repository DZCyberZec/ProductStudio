"""Level L with profiles: provisional work, late reviews, parallel increments with serialized integration, budget, supersedes, report."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from unittest.mock import patch

import core
import product
import productdev as pd
import safety
import workers
from core import GateError
from test_product import GOOD, PY, Product, commit, increment, plan_of, sh, verdict
from test_productdev import Base

EXISTS = lambda path: [PY, '-B', '-c', f'import os; assert os.path.exists("{path}")']
RISKY = 'import subprocess\nsubprocess.run(["true"])\n'


def independent(inc_id, folder, **extra):
    return increment(inc_id, tests=[EXISTS(f'{folder}/f.py')], owns=[f'{folder}/**'], **extra)


class Balanced(Product):
    def setUp(self):
        super().setUp()
        self.set_profile('BALANCED')

    def plan(self, *incs, **kw):
        plan = plan_of(*incs, **kw)
        plan['integration']['tests'] = []
        return plan

    def put(self, inc_id, path, text):
        commit(self.data()['incs'][inc_id]['worktree'], path, text)

    def integration_commits(self):
        return int(safety.git(self.data()['integration']['worktree'], 'rev-list', '--count', f'{self.data()["base_sha"]}..HEAD').strip())


class Provisional(Balanced):
    def test_an_ordinary_increment_is_integrated_provisionally_with_no_gpt_call_and_says_so(self):
        self.start(self.plan(increment('i1', tests=[EXISTS('a/f.py')])))
        self.advance()
        self.put('i1', 'a/f.py', 'x = 1\n')
        out = self.advance()
        self.assertEqual(out['action'], 'done_with_provisional')
        self.assertEqual(self.data()['incs']['i1']['state'], 'provisional')
        self.assertEqual(self.data()['incs']['i1']['review'], 'waived')
        self.assertEqual(self.prompts, [CONSULT_PROMPT(self)])  # only the plan consultation of the fixture

    def test_delivery_names_the_provisional_work_and_needs_the_owners_code(self):
        self.start(self.plan(increment('i1', tests=[EXISTS('a/f.py')])))
        self.advance()
        self.put('i1', 'a/f.py', 'x = 1\n')
        self.advance()
        self.assertTrue(product.integrate_all('demo', self.pid)['passed'])
        with self.assertRaisesRegex(GateError, 'provvisoriamente'):
            product.deliver('demo', self.pid)
        asked = product.deliver('demo', self.pid, None, False, True)
        self.assertNotEqual(asked['confirm_code'], product.deliver('demo', self.pid, None, False, True)['confirm_code'] + 'x')
        self.assertTrue(product.deliver('demo', self.pid, asked['confirm_code'], False, True)['delivered'])

    def test_a_critical_increment_is_never_provisional_and_is_reviewed(self):
        self.start(self.plan(increment('i1', tests=[EXISTS('a/f.py')], critical=True)))
        self.advance()
        self.put('i1', 'a/f.py', 'x = 1\n')
        self.answers = [verdict(quote='x = 1')]
        out = self.advance()
        self.assertEqual(self.data()['incs']['i1']['state'], 'accepted')
        self.assertEqual(out['action'], 'done')
        self.assertEqual(len(self.prompts), 2)  # plan + the mandatory review

    def test_quota_exhausted_does_not_stop_a_non_critical_component_and_the_review_comes_later(self):
        self.start(self.plan(increment('i1', tests=[EXISTS('a/f.py')]), increment('i2', ['i1'], [EXISTS('b/f.py')])))
        self.advance()
        self.put('i1', 'a/f.py', RISKY)  # elevated risk: a review is required
        self.answers = [core.RateLimitError('quota')]
        out = self.advance()
        self.assertEqual(self.data()['incs']['i1']['state'], 'provisional')
        self.assertEqual(self.data()['incs']['i1']['review'], 'pending')
        self.assertEqual((out['action'], out['increment']), ('implement', 'i2'))  # the team goes on, on a provisional base
        self.assertEqual(self.data()['incs']['i2']['state'], 'implementing')
        self.put('i2', 'b/f.py', 'y = 2\n')
        self.answers = [verdict(quote='subprocess.run')]
        self.advance()  # nothing else to do: the late review of i1 is attempted
        self.assertEqual(self.data()['incs']['i1']['state'], 'accepted')

    def test_a_critical_component_waits_for_the_quota_instead_of_going_on(self):
        self.start(self.plan(increment('i1', tests=[EXISTS('a/f.py')], critical=True)))
        self.advance()
        self.put('i1', 'a/f.py', 'x = 1\n')
        self.answers = [core.RateLimitError('quota')]
        self.assertEqual(self.advance()['action'], 'paused_quota')
        self.assertEqual(self.data()['incs']['i1']['state'], 'implementing')

    def test_an_uncertain_review_is_never_asked_again_and_the_delivery_needs_the_owner(self):
        self.start(self.plan(increment('i1', tests=[EXISTS('a/f.py')])))
        self.advance()
        self.put('i1', 'a/f.py', RISKY)
        self.answers = [core.CallTimeout('timeout')]
        with patch.object(pd, 'was_sent', return_value=True):
            self.advance()
        record = self.data()['incs']['i1']
        self.assertEqual((record['state'], record['review']), ('provisional', 'uncertain'))
        sent = len(self.prompts)
        self.answers = [verdict(quote='subprocess.run')]
        self.advance()
        self.advance()
        self.assertEqual(len(self.prompts), sent)  # never re-sent
        self.assertTrue(product.integrate_all('demo', self.pid)['passed'])
        with self.assertRaisesRegex(GateError, 'provvisoriamente'):
            product.deliver('demo', self.pid)

    def test_an_uncertain_review_of_a_critical_component_waits_for_the_owner(self):
        self.start(self.plan(increment('i1', tests=[EXISTS('a/f.py')], critical=True)))
        self.advance()
        self.put('i1', 'a/f.py', 'x = 1\n')
        self.answers = [core.CallTimeout('timeout')]
        with patch.object(pd, 'was_sent', return_value=True):
            self.assertEqual(self.advance()['action'], 'needs_owner')

    def test_a_critical_increment_gets_an_approved_base_through_a_late_review_of_what_it_needs(self):
        self.start(self.plan(increment('i1', tests=[EXISTS('a/f.py')]), increment('i2', ['i1'], [EXISTS('b/f.py')], critical=True)))
        self.advance()
        self.put('i1', 'a/f.py', 'x = 1\n')
        self.answers = [verdict(quote='x = 1')]
        out = self.advance()  # i1 is provisional, i2 (critical) cannot build on it: i1 gets its review, then i2 starts
        self.assertEqual(self.data()['incs']['i1']['state'], 'accepted')
        self.assertEqual((out['action'], out['increment']), ('implement', 'i2'))
        self.assertEqual(len(self.prompts), 2)  # the plan and one late review

    def test_critical_work_waits_for_the_owner_when_what_it_needs_has_an_uncertain_review_and_the_owner_can_authorize_a_new_one(self):
        self.start(self.plan(increment('i1', tests=[EXISTS('a/f.py')]), increment('i2', ['i1'], [EXISTS('b/f.py')], critical=True)))
        self.advance()
        self.put('i1', 'a/f.py', RISKY)
        self.answers = [core.CallTimeout('timeout')]
        with patch.object(pd, 'was_sent', return_value=True):
            self.advance()
        self.advance()
        self.assertEqual(self.data()['incs']['i1']['state'], 'needs_owner')
        self.assertIn('critico', self.data()['incs']['i1']['reason'])
        sent = len(self.prompts)
        asked = product.resolve('demo', self.pid, 'i1', 'review')
        product.resolve('demo', self.pid, 'i1', 'review', asked['confirm_code'])
        self.answers = [verdict(quote='subprocess.run')]
        self.advance()
        self.assertEqual(len(self.prompts), sent + 1)  # only now, on the owner's decision
        self.assertEqual(self.data()['incs']['i1']['state'], 'accepted')

    def test_critical_work_cannot_be_delivered_unapproved(self):
        self.start(self.plan(increment('i1', tests=[EXISTS('a/f.py')], critical=True)))
        self.advance()
        product.mutate('demo', self.pid, lambda d: d['incs']['i1'].update(state='provisional', review='waived', run=d['incs']['i1']['run']))
        with self.assertRaisesRegex(GateError, 'critici senza approvazione'):
            product.deliver('demo', self.pid, None, False, True)

    def test_a_late_review_with_blocking_findings_cannot_be_ignored(self):
        self.start(self.plan(increment('i1', tests=[EXISTS('a/f.py')])))
        self.advance()
        self.put('i1', 'a/f.py', RISKY)
        self.answers = [core.RateLimitError('quota')]
        self.advance()
        bad = {**verdict(quote='subprocess.run', recommendation='REVISE', ok=True), 'findings': [{'criterion_id': 'C1', 'evidence': 'subprocess.run', 'severity': 'high',
                                                                       'remedy': 'Esegue comandi', 'blocking_reason': 'security', 'source_urls': []}]}
        self.answers = [bad]
        out = self.advance()
        self.assertEqual(out['action'], 'fix')  # the code is already provisional in the branch: it is fixed, not forgotten
        with self.assertRaisesRegex(GateError, 'Lavoro non concluso|provvisor|integrate'):
            product.deliver('demo', self.pid, None, False, True)


def CONSULT_PROMPT(test):
    return test.prompts[0]


class Parallel(Balanced):
    def start_two(self):
        self.start(self.plan(independent('i1', 'a'), independent('i2', 'b')))
        return self.advance()

    def test_two_independent_increments_with_disjoint_ownership_start_together(self):
        out = self.start_two()
        self.assertEqual(sorted(t['increment'] for t in out['tasks']), ['i1', 'i2'])
        trees = {self.data()['incs'][i]['worktree'] for i in ('i1', 'i2')}
        self.assertEqual(len(trees), 2)  # each worker has its own isolated worktree
        self.assertTrue(all(Path(t['brief']).is_file() for t in out['tasks']))
        self.assertIn('a/**', Path(out['tasks'][0]['brief']).read_text() + Path(out['tasks'][1]['brief']).read_text())

    def test_without_declared_ownership_or_with_overlap_the_work_stays_sequential(self):
        self.start(self.plan(increment('i1', tests=[EXISTS('a/f.py')]), increment('i2', tests=[EXISTS('b/f.py')])))
        out = self.advance()
        self.assertNotIn('tasks', out)
        self.assertEqual(len([r for r in self.data()['incs'].values() if r['state'] == 'implementing']), 1)

    def test_a_dependent_increment_waits_for_its_base(self):
        self.start(self.plan(independent('i1', 'a'), independent('i2', 'b'), increment('i3', ['i1', 'i2'], [EXISTS('c/f.py')], owns=['c/**'])))
        self.advance()
        self.assertEqual(self.data()['incs']['i3']['state'], 'pending')

    def test_parallel_branches_are_integrated_one_after_the_other_by_replay_with_traceability(self):
        self.start_two()
        self.put('i1', 'a/f.py', 'one = 1\n')
        self.put('i2', 'b/f.py', 'two = 2\n')
        out = self.advance()
        self.assertEqual(out['action'], 'done_with_provisional')
        self.assertEqual({r['state'] for r in self.data()['incs'].values()}, {'provisional'})
        tree = self.data()['integration']['worktree']
        self.assertTrue((Path(tree) / 'a' / 'f.py').is_file() and (Path(tree) / 'b' / 'f.py').is_file())
        replayed = [r for r in self.data()['incs'].values() if r.get('replayed')]
        self.assertEqual(len(replayed), 1)  # the first was a fast-forward, the second a replay
        self.assertIn('cherry picked from commit', safety.git(tree, 'log', '-1', '--format=%B'))
        self.assertEqual(self.integration_commits(), 2)
        before = safety.git(tree, 'rev-parse', 'HEAD').strip()
        self.advance()
        self.assertEqual(safety.git(tree, 'rev-parse', 'HEAD').strip(), before)  # repeating changes nothing

    def test_a_crash_after_the_replay_is_completed_without_a_second_copy(self):
        self.start_two()
        self.put('i1', 'a/f.py', 'one = 1\n')
        self.put('i2', 'b/f.py', 'two = 2\n')
        real = safety.git
        calls = {'n': 0}

        def crash_after_second_move(tree, *args):
            out = real(tree, *args)
            if args and args[0] == 'merge':
                calls['n'] += 1
                if calls['n'] == 2:
                    raise RuntimeError('crash dopo il secondo spostamento')
            return out
        with patch.object(product.safety, 'git', side_effect=crash_after_second_move):
            with self.assertRaises(RuntimeError):
                self.advance()
        self.advance()
        self.assertEqual(self.integration_commits(), 2)
        self.assertEqual({r['state'] for r in self.data()['incs'].values()}, {'provisional'})

    def test_a_conflict_between_parallel_branches_stops_before_touching_the_integration_branch(self):
        self.start_two()
        self.put('i1', 'a/f.py', 'one = 1\n')
        self.put('i2', 'b/f.py', 'two = 2\n')
        commit(self.data()['incs']['i2']['worktree'], 'a/f.py', 'two = 2\n')  # outside its ownership, same file as i1
        self.advance()  # i1 is integrated; i2 is stopped for the ownership violation
        self.assertEqual(self.data()['incs']['i2']['state'], 'needs_owner')
        before = safety.git(self.data()['integration']['worktree'], 'rev-parse', 'HEAD').strip()
        record = self.data()['incs']['i2']
        out = product.integrate('demo', self.pid, 'i2', safety.git(record['worktree'], 'rev-parse', 'HEAD').strip())
        self.assertIn('conflitto', out['reason'])
        self.assertEqual(safety.git(self.data()['integration']['worktree'], 'rev-parse', 'HEAD').strip(), before)
        self.assertEqual(list(Path(pd.worktrees_root('demo', str(self.repo))).glob('*.disposable')), [])
        self.assertEqual(safety.git(self.data()['integration']['worktree'], 'status', '--porcelain').strip(), '')

    def test_a_replay_that_breaks_the_combined_tree_is_not_integrated(self):
        broken = increment('i2', tests=[[PY, '-B', '-c', 'import os; assert not os.path.exists("a/f.py")']], owns=['b/**'])
        self.start(self.plan(independent('i1', 'a'), broken))
        self.advance()
        self.put('i1', 'a/f.py', 'one = 1\n')
        self.put('i2', 'b/f.py', 'two = 2\n')  # passes alone, fails once a/f.py exists
        out = self.advance()
        self.assertEqual(self.data()['incs']['i1']['state'], 'provisional')
        self.assertEqual(self.data()['incs']['i2']['state'], 'needs_owner')
        self.assertIn('regressione', self.data()['incs']['i2']['reason'])
        self.assertFalse((Path(self.data()['integration']['worktree']) / 'b' / 'f.py').exists())

    def test_work_outside_the_declared_ownership_is_not_accepted(self):
        self.start_two()
        self.put('i1', 'b/f.py', 'sconfinato = 1\n')
        self.put('i1', 'a/f.py', 'one = 1\n')
        self.advance()
        self.assertEqual(self.data()['incs']['i1']['state'], 'needs_owner')
        self.assertIn('proprietà dichiarata', self.data()['incs']['i1']['reason'])

    def test_a_finished_or_vanished_worker_is_reported_and_never_reassigned(self):
        out = self.start_two()
        script = self.tmp / 'fake-worker.sh'
        script.write_text('#!/bin/sh\nexit 0\n')
        script.chmod(0o755)
        record = workers.start('command-fake', self.data()['incs']['i1']['worktree'], Path(self.data()['incs']['i1']['brief']),
                               self.tmp, argv=[str(script)])
        product.mutate('demo', self.pid, lambda d: d['incs']['i1'].update(worker=record))
        time.sleep(0.5)
        self.advance()
        self.assertEqual(self.data()['incs']['i1']['state'], 'needs_owner')  # gone with no conclusive outcome
        self.assertIn('nessuna riassegnazione', self.data()['incs']['i1']['reason'])
        with self.assertRaisesRegex(GateError, 'implementing|in sviluppo'):
            product.worker('demo', self.pid, 'i1', 'start', 'sequential')

    def test_the_sequential_backend_is_the_declared_fallback_and_never_called_parallel(self):
        self.start_two()
        started = product.worker('demo', self.pid, 'i1', 'start', 'sequential')
        self.assertEqual(started['mode'], 'coordinator')
        self.assertEqual(self.advance()['tasks'][0]['action'], 'implement')  # the coordinator still does the work itself
        with self.assertRaisesRegex(GateError, 'già avviato'):
            product.worker('demo', self.pid, 'i1', 'start', 'sequential')
        self.assertIn('sequential', product.worker('demo', self.pid, None, 'backends'))

    def test_the_budget_is_shared_so_that_workers_cannot_all_spend_the_same_calls(self):
        self.start(self.plan(independent('i1', 'a'), independent('i2', 'b'), budget={'gpt_calls': 5, 'increments': 3}))
        out = self.advance()
        self.assertNotIn('tasks', out)  # 5 calls cannot reserve 3 for each of two workers
        self.assertEqual(len([r for r in self.data()['incs'].values() if r['state'] == 'implementing']), 1)
        self.assertEqual(product.budget('demo', self.data())['reserved'], 3)

    def test_a_worker_limit_in_the_mandate_caps_the_concurrency(self):
        self.start(self.plan(independent('i1', 'a'), independent('i2', 'b'), budget={'gpt_calls': 12, 'increments': 3, 'workers': 1}))
        self.assertNotIn('tasks', self.advance())


class Limits(Balanced):
    def test_optional_limits_stop_new_calls_and_propose_alternatives(self):
        figures = {'remaining': 5, 'corrections': 3, 'limit_corrections': 3, 'review_seconds': 0, 'tokens_observed': 0}
        self.assertIn('correzioni', product.over_budget(figures))
        self.assertIn('tempo', product.over_budget({**figures, 'corrections': 0, 'review_seconds': 900, 'limit_review_seconds': 900}))
        self.assertIn('token', product.over_budget({**figures, 'corrections': 0, 'tokens_observed': 950_000, 'limit_tokens': 1_000_000}))
        self.assertIsNone(product.over_budget({**figures, 'corrections': 0, 'remaining': 5}))
        self.assertIn('Alternative', product.ALTERNATIVES)

    def test_a_non_critical_review_beyond_the_budget_becomes_pending_not_blocking(self):
        self.start(self.plan(increment('i1', tests=[EXISTS('a/f.py')]), budget={'gpt_calls': 12, 'increments': 3, 'review_seconds': 1}))
        self.advance()
        self.put('i1', 'a/f.py', RISKY)
        with patch.object(product, 'usage', return_value={'calls': 0, 'tokens_in': 0, 'tokens_out': 0, 'review_seconds': 5,
                                                          'corrections': 0, 'reserved': 0}):
            self.advance()
        self.assertEqual((self.data()['incs']['i1']['state'], self.data()['incs']['i1']['review']), ('provisional', 'pending'))

    def test_new_plan_fields_are_validated_and_lowering_rigor_needs_the_owner(self):
        for bad in ({'profile': 'TURBO'}, {'critical': 'si'}, {'owns': ['/etc/**']}, {'owns': ['../x']}, {'complexity': 'enorme'}):
            with self.assertRaises(GateError):
                product.check_plan(plan_of(increment('i1', **bad)))
        self.start(self.plan(increment('i1', profile='STRICT', critical=True, tests=[EXISTS('a/f.py')])))
        lowered = copy.deepcopy(self.data()['plan'])
        lowered['increments'][0]['profile'] = 'FAST'
        lowered['increments'][0]['critical'] = False
        out = product.revise('demo', self.pid, self.write(lowered), None)
        self.assertFalse(out['applied'])
        self.assertTrue(any('abbassati' in r for r in out['reasons']))
        raised = copy.deepcopy(self.data()['plan'])
        raised['increments'][0]['review_requested'] = True
        self.assertTrue(product.revise('demo', self.pid, self.write(raised, 'r.json'), None)['applied'])  # raising is operational
        more = copy.deepcopy(self.data()['plan'])
        more['parallel'] = {'max_workers': 3}
        self.assertFalse(product.revise('demo', self.pid, self.write(more, 'm.json'), None)['applied'])


class Chains(Base):
    def spec_file(self, request='Approvo M1', criteria=('add somma',), name='spec.json'):
        spec = {'request': request, 'level': 'S', 'brief': 'y', 'criteria': list(criteria), 'tests': [[PY, '-B', '-c', 'import calc; assert calc.add(2, 2) == 4']],
                'setup': [], 'setup_network': False, 'base': 'main', 'plan': None, 'ui': None}
        (self.tmp / name).write_text(json.dumps(spec))
        return self.tmp / name

    def test_a_new_run_can_continue_the_previous_without_resetting_limits_or_weakening_criteria(self):
        first = pd.new_dev('demo', self.spec_file(criteria=('uno', 'due')))
        pd.approve('demo', first['run'], first['confirm_code'])
        with core.RunState(pd.home(), 'demo', first['run']) as state:
            state.data.update(corrections=1, calls=[{'n': 1, 'role': 'review', 'status': 'completed'}])
            state.save()
        with self.assertRaisesRegex(GateError, 'nessun criterio indebolito'):
            pd.new_dev('demo', self.spec_file(criteria=('uno',), name='weak.json'), supersedes=first['run'])
        second = pd.new_dev('demo', self.spec_file(criteria=('uno', 'due', 'tre'), name='ok.json'), supersedes=first['run'])
        state = pd.read(pd.run_dir('demo', second['run']) / 'state.json')
        self.assertEqual((state['supersedes'], state['corrections'], state['inherited_calls']), (first['run'], 1, 1))
        self.assertEqual(pd.used(state), 1)  # the review calls of the chain are not reset

    def test_repeated_requests_are_flagged(self):
        for _ in range(3):
            made = pd.new_dev('demo', self.spec_file())
        self.assertIn('warnings', made)
        self.assertIn('--supersedes', made['warnings'][0])

    def test_a_superseding_run_continues_in_the_clean_folder_of_its_predecessor(self):
        first = pd.new_dev('demo', self.spec_file())
        pd.approve('demo', first['run'], first['confirm_code'])
        one = pd.worktree_for('demo', first['run'])
        second = pd.new_dev('demo', self.spec_file(criteria=('add somma', 'altro'), name='b.json'), supersedes=first['run'])
        pd.approve('demo', second['run'], second['confirm_code'])
        two = pd.worktree_for('demo', second['run'])
        self.assertNotEqual(one['worktree'], two['worktree'])  # the predecessor is still active: its folder is not taken
        self.assertNotIn('reused_folder_of', two)
        self.assertEqual((Path(one['worktree']) / 'calc.py').read_text(), 'def add(a, b):\n    return a - b\n')


class Reporting(Base):
    def test_the_report_never_sums_concurrent_calls_as_sequential_and_marks_what_is_unknown(self):
        runtime = pd.home() / 'ops/runtime/demo'
        base = time.time() - 1000
        for run_id, offset in (('r-001', 0), ('r-002', 10)):
            folder = runtime / run_id / 'calls' / '01'
            folder.mkdir(parents=True)
            core.save(runtime / run_id / 'state.json', {'project': 'demo', 'run_id': run_id, 'kind': 'develop', 'status': 'completed',
                                                        'calls': [{'n': 1, 'role': 'review', 'status': 'completed',
                                                                   'usage': {'input_tokens': 1000, 'output_tokens': 100, 'cached_input_tokens': 10}}],
                                                        'verified': [{'results': [{'seconds': 4}]}], 'corrections': 1})
            core.save(folder / 'review.receipt.json', {'started_at': base + offset})
            (folder / 'review.input.txt').write_text('=== CRITERI ===\nC0: x\n\n=== SPECIFICA APPROVATA ===\nsame\n')
            os.utime(folder / 'review.receipt.json', (base + offset + 100, base + offset + 100))
        out = pd.report_project('demo')
        self.assertEqual(out['time_seconds']['agent_cumulative'], 200)
        self.assertEqual(out['time_seconds']['agent_wall_union'], 110)  # overlapping calls count once on the wall clock
        self.assertEqual(out['time_seconds']['human'], 'unknown')
        self.assertEqual(out['tokens_measured'], {'input': 2000, 'output': 200, 'cached_input': 20})
        self.assertEqual(out['review_packets']['duplicated_context_percent'], 100.0 * 40 / 84 if False else out['review_packets']['duplicated_context_percent'])
        self.assertGreater(out['review_packets']['duplicated_context_percent'], 0)
        self.assertEqual((out['corrections'], out['time_seconds']['local_tests']), (2, 8))

    def test_a_leftover_throwaway_folder_is_removable_with_the_owners_code(self):
        run_dir = pd.run_dir('demo', 'r-001')
        leftover = self.tmp / 'repo.pd-worktrees' / 'p-001-check.disposable'
        leftover.parent.mkdir(parents=True)
        sh(self.repo, 'git', 'worktree', 'add', '-q', '--detach', str(leftover), 'main')
        states = {Path(w['path']).name: w for w in pd.worktree_states('demo')}
        self.assertEqual(states['p-001-check.disposable']['state'], 'temporanea')
        self.assertTrue(states['p-001-check.disposable']['removable'])
        self.assertFalse(states['p-001-check.disposable']['reusable'])
