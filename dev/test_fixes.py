"""One test per finding of the targeted reviews of profiles, parallelism, workers and differential review."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from unittest.mock import patch

import core
import policy
import product
import productdev as pd
import safety
import workers
from core import GateError
from test_parallel import Balanced, EXISTS, RISKY, independent
from test_policy import Runs, TEST, finding, answer
from test_product import GOOD, PY, Product, commit, increment, plan_of, sh, verdict
from test_productdev import Base


class Classification(Base):
    def level(self, files, **kw):
        return policy.classify({p: {'status': 'M', 'added': a, 'removed': r, 'binary': False} for p, (a, r) in files.items()}, **kw)['level']

    def test_a_removed_check_counts_and_underscores_are_not_word_boundaries(self):
        self.assertEqual(self.level({'views.py': ([], ['@login_required'])}), 'critical')
        self.assertEqual(self.level({'v.py': (['if True:'], ['if user.is_admin:'])}), 'critical')
        for line in ('SECRET_KEY = x', 'STRIPE_API_KEY = x', 'check_password(p)', 'isAdmin = true', 'stripe.Charge.create(a=1)'):
            self.assertEqual(self.level({'v.py': ([line], [])}), 'critical', line)

    def test_paths_that_name_authentication_or_payments_anywhere_are_critical(self):
        for path in ('src/user_auth.py', 'accounts/login_view.py', 'api/admin.py', 'billing/utils.py', 'lib/passwords.py'):
            self.assertEqual(self.level({path: (['x = 1'], [])}), 'critical', path)
        self.assertNotEqual(self.level({'docs/author.md': (['x'], [])}), 'critical')  # "author" is not "auth"

    def test_sensitive_files_secrets_and_risk_paths_are_never_ordinary(self):
        key = {'id_ed25519': (['-----BEGIN OPENSSH PRIVATE KEY-----'], [])}
        self.assertEqual(self.level(key), 'critical')
        self.assertEqual(self.level({'yarn.lock': (['x'], [])}), 'elevated')
        self.assertEqual(self.level({'db/migrations/3.sql': (['UPDATE users SET email = NULL'], [])}), 'critical')

    def test_obfuscated_calls_are_at_least_elevated(self):
        for line in ('getattr(subprocess, "run")(c)', '__import__("os").system(c)', 'q = "DELETE " + "FROM t"', 'importlib.import_module(n)'):
            self.assertIn(self.level({'a.py': ([line], [])}), ('elevated', 'critical'), line)

    def test_the_definitions_of_the_three_profiles_cannot_be_overridden(self):
        (pd.home() / 'profiles.json').write_text(json.dumps({'profiles': {'STRICT': {'review': 'on_request_or_critical', 'corrections': 0,
                                                                                    'carry': True, 'debt': True, 'effort': {}}}}))
        config = policy.load_profiles()
        self.assertEqual((config['profiles']['STRICT']['review'], config['profiles']['STRICT']['debt']), ('always', False))

    def test_triage_never_turns_security_looking_findings_or_critical_work_into_debt(self):
        sql = finding(remedy='Costruisce la query con una stringa: SQL injection', evidence='x')
        self.assertEqual(policy.triage(answer([sql]), 'BALANCED', ['C0', 'C1'], None)[0], None)
        for word in ('password nei log', 'vulnerabilità XSS', 'token esposto', 'regressione sul calcolo', 'privacy'):
            self.assertIsNone(policy.triage(answer([finding(remedy=word)]), 'BALANCED', ['C0', 'C1'], None)[0], word)
        self.assertIsNone(policy.triage(answer([finding()]), 'BALANCED', ['C0', 'C1'], None, 'critical')[0])
        self.assertIsNone(policy.triage(answer([finding()]), 'BALANCED', ['C0', 'C1'], None, 'elevated', ['i dati personali restano locali'])[0])
        self.assertEqual(policy.triage(answer([finding()]), 'BALANCED', ['C0', 'C1'], None, 'elevated', ['il totale è corretto'])[0],
                         'COMPLETED_WITH_NOTES')


class Imports(Base):
    def test_dependents_are_found_through_from_imports_commas_and_chains_and_dynamic_imports_widen(self):
        texts = {'pkg/__init__.py': '', 'pkg/helper.py': 'x = 1\n', 'm.py': 'from pkg import helper\n', 'top.py': 'import m, os\n',
                 'a.py': 'import b\n', 'b.py': 'import c\n', 'c.py': 'y = 1\n', 'lone.py': 'z = 1\n'}
        self.assertEqual(policy.impact(['pkg/helper.py'], texts)[0], {'pkg/helper.py', 'm.py', 'top.py'})
        self.assertEqual(policy.impact(['c.py'], texts)[0], {'c.py', 'b.py', 'a.py'})  # two levels up
        self.assertNotIn('lone.py', policy.impact(['c.py'], texts)[0])
        dynamic = {**texts, 'lone.py': 'import importlib\nimportlib.import_module(name)\n'}
        self.assertTrue(policy.impact(['c.py'], dynamic)[1])
        self.assertTrue(policy.impact(['notes.md'], {**texts, 'notes.md': 'x'})[1])  # no resolver for this language


class RunsFixes(Runs):
    def test_a_sensitive_file_or_a_removed_check_is_reviewed_even_in_balanced(self):
        run, out = self.run_with(files={'id_ed25519': '-----BEGIN OPENSSH PRIVATE KEY-----\nabc\n'})
        self.assertEqual(out['status'], 'verified')
        self.assertEqual(pd.read(pd.run_dir('demo', run) / 'state.json')['verified'][-1]['risk']['level'], 'critical')

    def test_lowering_a_project_profile_needs_the_owners_code_and_raising_does_not(self):
        self.set_profile('STRICT')
        asked = pd.project('demo', profile='FAST')
        self.assertTrue(asked['needs_owner'])
        self.assertEqual(pd.read(pd.project_dir('demo') / 'project.json')['profile'], 'STRICT')
        with self.assertRaises(KeyError):
            pd.project('demo', profile='FAST', confirm='sbagliato')['applied'] or (_ for _ in ()).throw(KeyError)
        self.assertEqual(pd.read(pd.project_dir('demo') / 'project.json')['profile'], 'STRICT')
        pd.project('demo', profile='FAST', confirm=asked['confirm_code'])
        self.assertEqual(pd.read(pd.project_dir('demo') / 'project.json')['profile'], 'FAST')
        pd.project('demo', profile='STRICT')  # raising is free
        self.assertEqual(pd.read(pd.project_dir('demo') / 'project.json')['profile'], 'STRICT')

    def test_the_coordinator_cannot_lower_the_class_of_a_change_through_a_spec(self):
        spec = {'request': 'x', 'level': 'S', 'brief': 'y', 'criteria': ['c'], 'tests': [TEST], 'setup': [], 'setup_network': False,
                'base': 'main', 'plan': None, 'ui': None, 'owner_class': 'ordinary'}
        (self.tmp / 's.json').write_text(json.dumps(spec))
        with self.assertRaisesRegex(GateError, 'owner_class'):
            pd.new_dev('demo', self.tmp / 's.json')

    def test_a_locally_verified_run_can_be_closed_and_delivered_and_says_what_it_is(self):
        run, out = self.run_with()
        self.assertEqual(out['status'], 'locally_verified')
        tree = pd.worktree_for('demo', run)  # no worktree exists yet for the shared tree: only the delivery text matters
        sh(self.repo, 'git', 'checkout', '-q', 'main')
        asked = pd.deliver_run('demo', run)
        self.assertIn('NON approvata', asked['verification'])
        self.assertEqual(pd.close('demo', run, 'accepted')['owner_test']['result'], 'accepted')


class SupersedeFixes(Base):
    def spec(self, name, tests=None, criteria=('uno',), **extra):
        spec = {'request': 'M1', 'level': 'S', 'brief': 'y', 'criteria': list(criteria), 'tests': tests or [TEST], 'setup': [],
                'setup_network': False, 'base': 'main', 'plan': None, 'ui': None, **extra}
        (self.tmp / name).write_text(json.dumps(spec))
        return self.tmp / name

    def test_a_continuation_cannot_drop_tests_or_be_made_twice(self):
        first = pd.new_dev('demo', self.spec('a.json', tests=[TEST, [PY, '-c', 'print(1)']]))
        with self.assertRaisesRegex(GateError, 'più deboli'):
            pd.new_dev('demo', self.spec('b.json', tests=[TEST]), supersedes=first['run'])
        ok = pd.new_dev('demo', self.spec('c.json', tests=[TEST, [PY, '-c', 'print(1)']], criteria=('uno', 'due')), supersedes=first['run'])
        self.assertIn('run', ok)
        with self.assertRaisesRegex(GateError, 'già stata continuata'):
            pd.new_dev('demo', self.spec('d.json', tests=[TEST, [PY, '-c', 'print(1)']], criteria=('uno', 'tre')), supersedes=first['run'])


class Replays(Balanced):
    def start_two(self):
        self.start(self.plan(independent('i1', 'a'), independent('i2', 'b')))
        self.advance()

    def test_a_commit_message_cannot_make_the_engine_believe_work_was_integrated(self):
        self.start_two()
        self.put('i1', 'a/f.py', 'one = 1\n')
        self.put('i2', 'b/f.py', 'two = 2\n')
        theirs = safety.git(self.data()['incs']['i2']['worktree'], 'rev-parse', 'HEAD').strip()
        commit(self.data()['integration']['worktree'], 'e.py', 'import os\n')
        sh(self.data()['integration']['worktree'], 'git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', 'commit', '-q',
           '--amend', '-m', f'finto\n\n(cherry picked from commit {theirs})')
        with self.assertRaisesRegex(GateError, 'fuori dal piano'):
            self.advance()
        self.assertEqual({r['state'] for r in self.data()['incs'].values()} & {'accepted', 'provisional'}, set())

    def test_a_correction_after_a_late_review_is_integrated_on_top_of_work_that_moved_on(self):
        self.start_two()
        self.put('i1', 'a/f.py', RISKY)
        self.put('i2', 'b/f.py', 'two = 2\n')
        self.answers = [core.RateLimitError('quota')]
        self.advance()  # i1 provisional (review pending), i2 integrated by replay on top
        self.assertEqual(self.data()['incs']['i1']['state'], 'provisional')
        bad = {**verdict(quote='subprocess.run', recommendation='REVISE'), 'findings': [{
            'criterion_id': 'C1', 'evidence': 'subprocess.run', 'severity': 'high', 'remedy': 'Validare il comando',
            'blocking_reason': 'mandatory_requirement', 'source_urls': []}]}
        self.answers = [bad]
        self.assertEqual(self.advance()['action'], 'fix')
        self.put('i1', 'a/f.py', RISKY + '# validato\n')
        self.answers = [verdict(quote='subprocess.run')]
        self.advance()
        self.assertEqual(self.data()['incs']['i1']['state'], 'accepted')  # no "conflict": the integrated part is skipped
        tree = self.data()['integration']['worktree']
        self.assertIn('validato', (Path(tree) / 'a' / 'f.py').read_text())

    def test_a_critical_increment_two_levels_down_pulls_the_late_review_of_what_it_ultimately_needs(self):
        self.start(self.plan(increment('i1', tests=[EXISTS('a/f.py')]), increment('i2', ['i1'], [EXISTS('b/f.py')]),
                             increment('i3', ['i2'], [EXISTS('c/f.py')], critical=True)))
        self.advance()
        self.put('i1', 'a/f.py', 'x = 1\n')
        self.answers = [verdict(quote='x = 1')]
        self.advance()
        self.assertEqual(self.data()['incs']['i1']['state'], 'accepted')

    def test_an_interrupted_worker_start_is_never_started_twice(self):
        self.start_two()
        with patch.object(product.workers, 'start', side_effect=RuntimeError('crash dopo il lancio')):
            with self.assertRaises(RuntimeError):
                product.worker('demo', self.pid, 'i1', 'start', 'claude-cli')
        self.assertEqual(self.data()['incs']['i1']['worker']['state'], 'starting')
        with self.assertRaisesRegex(GateError, 'già avviato'):
            product.worker('demo', self.pid, 'i1', 'start', 'claude-cli')
        self.advance()
        self.assertEqual(self.data()['incs']['i1']['state'], 'needs_owner')
        self.assertIn('avvio del worker interrotto', self.data()['incs']['i1']['reason'])

    def test_only_backends_with_a_demonstrated_boundary_are_allowed_for_products(self):
        self.start_two()
        with self.assertRaisesRegex(GateError, 'Backend non ammesso'):
            product.worker('demo', self.pid, 'i1', 'start', 'codex-cli')

    def worker_script(self, body):
        script = self.tmp / 'w.sh'
        script.write_text('#!/bin/sh\n' + body)
        script.chmod(0o755)
        return script

    def run_worker(self, inc_id, body):
        tree = self.data()['incs'][inc_id]['worktree']
        record = workers.start('command-fake', tree, Path(self.data()['incs'][inc_id]['brief']), self.tmp, argv=[str(self.worker_script(body))])
        product.mutate('demo', self.pid, lambda d: d['incs'][inc_id].update(worker=record))
        time.sleep(0.8)

    def test_the_engine_commits_what_a_finished_worker_left_inside_its_ownership_only(self):
        self.start_two()
        self.run_worker('i1', 'mkdir -p a && echo "w = 1" > a/f.py\necho \'{"type":"result","subtype":"success","is_error":false}\'\n')
        self.advance()
        tree = self.data()['incs']['i1']['worktree']
        self.assertIn('lavoro del worker', safety.git(tree, 'log', '-1', '--format=%s'))
        self.assertEqual(self.data()['incs']['i1']['state'], 'provisional')

    def test_a_worker_that_leaves_changes_outside_its_ownership_is_stopped(self):
        self.start_two()
        self.run_worker('i1', 'mkdir -p b && echo "w = 1" > b/f.py\necho \'{"type":"result","subtype":"success","is_error":false}\'\n')
        self.advance()
        self.assertEqual(self.data()['incs']['i1']['state'], 'needs_owner')
        self.assertIn('fuori dalla proprietà', self.data()['incs']['i1']['reason'])

    def test_a_rename_out_of_the_ownership_is_seen(self):
        self.start_two()
        tree = self.data()['incs']['i1']['worktree']
        (Path(tree) / 'a').mkdir(exist_ok=True)
        sh(tree, 'git', 'mv', 'calc.py', 'a/calc.py')
        sh(tree, 'git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', 'commit', '-qm', 'rinomina')
        self.advance()
        self.assertEqual(self.data()['incs']['i1']['state'], 'needs_owner')
        self.assertIn('calc.py', self.data()['incs']['i1']['reason'])

    def test_the_wall_clock_limit_stops_new_work(self):
        self.assertIn('complessivo', product.over_budget({'remaining': 5, 'wall_minutes': 90, 'limit_wall_minutes': 60}))
        self.start(self.plan(increment('i1'), budget={'gpt_calls': 12, 'increments': 3, 'wall_minutes': 30}))
        self.assertIn('wall_minutes', product.budget('demo', self.data()))


class Ownership(Base):
    def test_one_star_never_crosses_a_directory_and_overlap_agrees(self):
        self.assertEqual(workers.within_owns(['src/x/y.py', 'src/a.py'], ['src/*.py']), ['src/x/y.py'])
        self.assertFalse(workers.owns_overlap(['src/*.py'], ['src/x/*']))
        self.assertEqual(workers.within_owns(['a/../b.py', '/etc/x', 'a/ok.py'], ['a/**']), ['a/../b.py', '/etc/x'])
        self.assertTrue(workers.owns_overlap(['SRC/**'], ['src/a.py']))  # case-insensitive file systems: conservative

    def test_a_worker_has_path_scoped_tools_no_git_and_explicit_denials(self):
        self.assertTrue(all(not t.startswith('Bash(git diff') and not t.startswith('Bash(git commit') and not t.startswith('Bash(git add')
                            for t in workers.DEFAULT_TOOLS))
        self.assertNotIn('Read', workers.DEFAULT_TOOLS)
        self.assertIn('Read(~/.productdev/**)', workers.DENIED)
        self.assertFalse([d for d in workers.DENIED if d in ('Write(~/**)', 'Edit(~/**)', 'Read(~/**)')])  # a deny beats an allow: worktrees live under ~ (live)
        folder = self.tmp / 'w'
        folder.mkdir()
        brief = folder / 'b.md'
        brief.write_text('# compito\n')
        calls = []
        workers.start('claude-cli', str(folder), brief, folder, popen=lambda argv, **kw: calls.append(argv) or type('P', (), {'pid': 1})())
        self.assertIn('--disallowedTools', calls[0])
        self.assertIn('Read(~/.ssh/**)', calls[0][calls[0].index('--disallowedTools') + 1])

    def test_children_that_outlive_the_leader_keep_the_worker_running(self):
        folder = self.tmp / 'g'
        folder.mkdir()
        script = folder / 'g.sh'
        script.write_text('#!/bin/sh\n(sleep 5) &\nexit 0\n')
        script.chmod(0o755)
        brief = folder / 'b.md'
        brief.write_text('# compito\n')
        record = workers.start('command-fake', str(folder), brief, folder, argv=[str(script)])
        self.addCleanup(lambda: subprocess.run(['pkill', '-g', str(record['pid'])], capture_output=True))
        time.sleep(0.8)
        self.assertEqual(workers.status(record)['state'], 'running')


class RealBackendPath(Replays):
    def test_a_claude_worker_is_started_from_the_brief_of_the_product_with_the_real_adapter(self):
        """Found live: the brief lives in briefs/ and the adapter only accepted its own folder."""
        fake = self.tmp / 'bin'
        fake.mkdir()
        claude = fake / 'claude'
        claude.write_text('#!/bin/sh\necho \'{"type":"result","subtype":"success","is_error":false}\'\n')
        claude.chmod(0o755)
        self.start_two()
        with patch.dict(os.environ, {'PATH': f'{fake}:{os.environ["PATH"]}'}):
            started = product.worker('demo', self.pid, 'i1', 'start', 'claude-cli')
        self.assertEqual(started['backend'], 'claude-cli')
        self.assertTrue(Path(started['stream']).parent.name == 'workers')
        time.sleep(0.8)
        self.assertEqual(product.worker('demo', self.pid, 'i1', 'status')['state'], 'finished_ok')


class SessionCeiling(Base):
    def test_the_owners_session_ceiling_stops_a_call_the_mandate_would_allow(self):
        figures = {'remaining': 5, 'used': 5}
        self.assertIsNone(product.over_budget(figures))
        with patch.dict(os.environ, {'PD_CALL_CEILING': '5'}):
            self.assertIn('proprietario', product.over_budget(figures))
            self.assertIsNone(product.over_budget({'remaining': 5, 'used': 4}))


class ReverifyBeforeReview(Runs):
    def test_a_newer_commit_is_measured_again_while_the_green_run_waits_for_its_review(self):
        run, out = self.run_with(files={'app/auth/login.py': 'x = 1\n'})
        self.assertEqual(out['status'], 'verified')
        with self.assertRaises(GateError):  # same commit: still refused
            pd.verify('demo', run, self.tree)
        commit(self.tree, 'notes.txt', 'ciao\n')
        again = pd.verify('demo', run, self.tree)
        self.assertEqual((again['status'], len(pd.read(pd.run_dir('demo', run) / 'state.json')['verified'])), ('verified', 2))
