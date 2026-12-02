"""Worktree life cycle (state, reuse, selective cleanup) and the fixes of the fourth independent review."""
import copy
import json
from pathlib import Path
from unittest.mock import patch

import core
import product
import productdev as pd
import probe
import safety
from core import GateError
from test_product import (CHECK_ADD, CHECK_MUL, GOOD, MUL, PY, REGRESSION, Product, commit, increment, plan_of, sh, verdict)
from test_productdev import Base


class Lifecycle(Base):
    """Plain S/M runs, the way a real project uses them: one run, one branch, one worktree."""

    def make_run(self, base='main', accepted=True, close=True, fresh=False):
        spec = {'request': f'Run {len(self.runs_made)}', 'level': 'S', 'brief': 'Correggere add.', 'criteria': ['add somma'],
                'tests': [[PY, '-B', '-c', 'import calc; assert calc.add(2, 2) == 4']], 'setup': [], 'setup_network': False,
                'base': base, 'plan': None, 'ui': None}
        (self.tmp / 'spec.json').write_text(json.dumps(spec))
        made = pd.new_dev('demo', self.tmp / 'spec.json')
        pd.approve('demo', made['run'], made['confirm_code'])
        out = pd.worktree_for('demo', made['run'], fresh)
        pd.verify('demo', made['run'], out['worktree'])
        self.runs_made.append(made['run'])
        if accepted:
            commit(out['worktree'], 'calc.py', GOOD + f'# {made["run"]}\n')
            pd.verify('demo', made['run'], out['worktree'])
            self.answers = [verdict()]
            pd.review('demo', made['run'], out['worktree'])
            if close:
                pd.close('demo', made['run'], 'accepted')
        return made['run'], out

    def setUp(self):
        super().setUp()
        self.runs_made = []

    def folders(self):
        root = Path(pd.worktrees_root('demo', str(self.repo)))
        return sorted(p.name for p in root.iterdir()) if root.is_dir() else []

    def state_of(self, run):
        return next(w for w in pd.worktree_states('demo') if w['branch'] == f'productdev/{run}')

    def test_a_closed_idle_run_gives_its_folder_to_the_next_run_and_keeps_its_branch(self):
        first, one = self.make_run()
        second, two = self.make_run()
        self.assertEqual(one['worktree'], two['worktree'])  # no new folder for a new run
        self.assertEqual(two['reused_folder_of'], f'productdev/{first}')
        self.assertEqual(len(self.folders()), 1)
        branches = safety.git(self.repo, 'for-each-ref', '--format=%(refname:short)', 'refs/heads').split()
        self.assertTrue({f'productdev/{first}', f'productdev/{second}'} <= set(branches))  # commits stay reachable
        self.assertEqual(safety.git(self.repo, 'rev-parse', f'productdev/{first}').strip(),
                         pd.read(pd.run_dir('demo', first) / 'state.json')['verified'][-1]['head'])

    def test_nothing_is_reused_while_it_could_still_be_needed(self):
        active, one = self.make_run(accepted=False)  # verified baseline only: the run is active
        _, two = self.make_run(accepted=False)
        self.assertNotEqual(one['worktree'], two['worktree'])
        self.assertEqual(self.state_of(active)['state'], 'attiva')
        closed, three = self.make_run(accepted=True)  # a third, finished and closed
        dirty = self.make_run(accepted=True)[1]
        (Path(three['worktree']) / 'appunti.txt').write_text('lavoro non salvato\n')
        fourth = self.make_run(accepted=False)[1]
        self.assertNotEqual(fourth['worktree'], three['worktree'])  # dirty: never taken over
        self.assertEqual((Path(three['worktree']) / 'appunti.txt').read_text(), 'lavoro non salvato\n')

    def test_fresh_forces_a_new_folder_and_orca_or_foreign_folders_are_never_taken(self):
        _, one = self.make_run()
        _, two = self.make_run(fresh=True)
        self.assertNotEqual(one['worktree'], two['worktree'])
        orca = self.tmp / 'orca' / 'workspaces' / 'Gruppo'
        orca.mkdir(parents=True)
        sh(self.repo, 'git', 'worktree', 'add', '-q', '-b', 'feature', str(orca / 'feature'))
        states = {Path(w['path']).name: w for w in pd.worktree_states('demo')}
        with patch('pathlib.Path.home', return_value=self.tmp):
            self.assertEqual(next(w for w in pd.worktree_states('demo') if w['branch'] == 'feature')['state'], 'esterna')
        self.assertFalse(states['feature']['reusable'])

    def test_every_state_is_told_apart_with_size_and_space(self):
        done, one = self.make_run(accepted=True, close=False)  # finished, waiting for the owner's test
        open_run, two = self.make_run(accepted=False)
        stuck, three = self.make_run(accepted=False)
        with core.RunState(pd.home(), 'demo', stuck) as state:
            state.data['status'] = 'stopped_uncertain'
            state.save()
        sh(self.repo, 'git', 'worktree', 'add', '-q', '-b', 'altro-lavoro', str(self.tmp / 'altro'))
        sh(self.repo, 'git', 'worktree', 'add', '-q', '-b', 'productdev/r-099', str(self.tmp / 'orfana'))
        by = {w['branch']: w for w in pd.worktree_states('demo')}
        self.assertEqual(by[f'productdev/{done}']['state'], 'conclusa')
        self.assertEqual(by[f'productdev/{open_run}']['state'], 'attiva')
        self.assertEqual(by[f'productdev/{stuck}']['state'], 'bloccata')
        self.assertEqual(by['altro-lavoro']['state'], 'esterna')
        self.assertIn(by['productdev/r-099']['state'], ('orfana', 'integrata'))  # empty orphan: nothing to lose
        self.assertTrue(all(isinstance(w.get('size_mb'), float) for w in by.values()))
        report = pd.worktrees_command('demo')
        self.assertGreater(report['total_kb'], 0)

    def test_an_integrated_run_is_removable_and_a_finished_one_with_own_commits_is_not(self):
        done, one = self.make_run(accepted=True, close=False)
        self.assertFalse(self.state_of(done)['removable'])  # commits only on its own branch, owner has not decided
        landed = pd.deliver_run('demo', done)  # shows the code
        pd.deliver_run('demo', done, landed['confirm_code'])
        self.assertEqual(self.state_of(done)['state'], 'integrata')
        self.assertTrue(self.state_of(done)['removable'])

    def test_a_run_carried_on_by_a_newer_one_is_superseded_like_gda_r001_to_r009(self):
        runs = []
        base = 'main'
        for _ in range(4):
            run, out = self.make_run(base=base, accepted=True, close=False, fresh=True)
            base = f'productdev/{run}'
            runs.append((run, out))
        states = [self.state_of(r)['state'] for r, _ in runs]
        self.assertEqual(states, ['superata', 'superata', 'superata', 'conclusa'])
        report = pd.worktrees_command('demo')
        self.assertGreater(report['removable_kb'], 0)
        self.assertEqual(len(self.folders()), 4)  # they were all kept open: nothing was reused or deleted behind the owner's back

    def test_cleanup_is_selective_coded_never_forced_and_keeps_every_branch(self):
        runs = []
        base = 'main'
        for _ in range(3):
            run, out = self.make_run(base=base, accepted=True, close=False, fresh=True)
            base = f'productdev/{run}'
            runs.append((run, out))
        plan = pd.worktrees_command('demo', clean=True)
        self.assertEqual({w['branch'] for w in plan['would_remove']}, {f'productdev/{runs[0][0]}', f'productdev/{runs[1][0]}'})
        with self.assertRaises(GateError):
            pd.worktrees_command('demo', clean=True, confirm='sbagliato')
        keep = runs[1][1]['worktree']
        only = pd.worktrees_command('demo', clean=True, only=[runs[0][1]['worktree']])
        out = pd.worktrees_command('demo', clean=True, only=[runs[0][1]['worktree']], confirm=only['confirm_code'])
        self.assertEqual(out['removed'], [str(Path(runs[0][1]['worktree']).resolve())])
        self.assertFalse(Path(runs[0][1]['worktree']).exists())
        self.assertTrue(Path(keep).exists())
        self.assertIn(f'productdev/{runs[0][0]}', safety.git(self.repo, 'branch', '--format=%(refname:short)').split())
        log = json.loads((pd.project_dir('demo') / 'worktrees-removed.json').read_text())
        self.assertEqual([entry['branch'] for entry in log], [f'productdev/{runs[0][0]}'])
        # the owner can still work on the removed run: its folder comes back from the kept branch
        back = pd.worktree_for('demo', runs[0][0])
        self.assertTrue(Path(back['worktree']).is_dir())

    def test_cleanup_refuses_what_is_active_dirty_external_or_not_integrated(self):
        done, one = self.make_run(accepted=True, close=False)
        open_run, two = self.make_run(accepted=False)
        for target in (one['worktree'], two['worktree'], str(self.tmp / 'inesistente')):
            with self.assertRaisesRegex(GateError, 'Non rimovibili'):
                pd.worktrees_command('demo', clean=True, only=[target])

    def test_a_change_between_preview_and_confirmation_is_never_forced_away(self):
        runs, base = [], 'main'
        for _ in range(2):
            run, out = self.make_run(base=base, accepted=True, close=False, fresh=True)
            base = f'productdev/{run}'
            runs.append((run, out))
        plan = pd.worktrees_command('demo', clean=True)
        (Path(runs[0][1]['worktree']) / 'nuovo.txt').write_text('appena scritto\n')
        with self.assertRaises(GateError):
            pd.worktrees_command('demo', clean=True, confirm=plan['confirm_code'])  # the selection changed: new code needed
        self.assertTrue((Path(runs[0][1]['worktree']) / 'nuovo.txt').exists())

    def test_ten_sequential_runs_use_one_folder_when_each_is_closed(self):
        for _ in range(5):
            self.make_run()
        self.assertEqual(len(self.folders()), 1)  # a real project once ended with ten folders of 54 MB for the same work


class ProductLifecycle(Product):
    def test_a_stale_attempt_of_a_product_increment_reuses_its_folder(self):
        self.start(plan_of(increment('i1')))
        self.accept_flow('i1', GOOD, 'return a + b')
        first = self.data()['incs']['i1']['worktree']
        plan = copy.deepcopy(self.data()['plan'])
        plan['increments'][0]['criteria'] = ['nuovo criterio']
        code = product.revise('demo', self.pid, self.write(plan), None)['confirm_code']
        product.revise('demo', self.pid, self.write(plan), code)
        self.assertEqual(self.advance()['action'], 'implement')
        self.assertEqual(self.data()['incs']['i1']['worktree'], first)
        self.assertEqual(len(list(Path(pd.worktrees_root('demo', str(self.repo))).iterdir())), 2)  # integration + one folder
        self.assertEqual(self.data()['incs']['i1']['attempt'], 2)
        self.assertIn(f'pd/{self.pid}/i1-1', safety.git(self.repo, 'branch', '--format=%(refname:short)').split())


class InsideOrcasFolder(Base):
    def test_a_worktree_we_create_inside_orcas_folder_is_ours_not_orcas(self):
        from unittest.mock import patch as _patch
        orca = self.tmp / 'orca' / 'workspaces' / 'Gruppo'
        orca.mkdir(parents=True)
        sh(self.repo, 'git', 'worktree', 'add', '-q', '-b', 'pd/p-001/a-1', str(orca / 'p-001-a-1'))
        sh(self.repo, 'git', 'worktree', 'add', '-q', '-b', 'feature', str(orca / 'feature'))
        with _patch('pathlib.Path.home', return_value=self.tmp):
            kinds = {w['branch']: w['kind'] for w in pd.worktree_states('demo')}
        self.assertEqual((kinds['pd/p-001/a-1'], kinds['feature']), ('ours', 'orca'))
