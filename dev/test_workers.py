import os
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

import workers as w

FAKE_OK = '#!/bin/sh\necho \'{"type":"system"}\'\necho \'{"type":"result","subtype":"success","is_error":false,"result":"fatto"}\'\n'
FAKE_FAIL = '#!/bin/sh\necho \'{"type":"result","subtype":"error_during_execution","is_error":true}\'\nexit 1\n'
FAKE_SLOW = '#!/bin/sh\necho \'{"type":"system"}\'\nsleep 30\n'
FAKE_STUBBORN = ('#!/usr/bin/env python3\nimport signal,time,sys\n'
                 'signal.signal(signal.SIGINT, lambda *a: open(sys.argv[1], "w").write("int"))\n'
                 'print(\'{"type":"system"}\', flush=True)\ntime.sleep(30)\n')
SECRET_ENV = {'PATH': '/usr/bin:/bin', 'HOME': '/h', 'LANG': 'C', 'TERM': 'x', 'TMPDIR': '/t', 'USER': 'u', 'LOGNAME': 'u',
              'ANTHROPIC_API_KEY': 'k', 'OPENAI_API_KEY': 'k', 'GH_TOKEN': 'k'}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.wt = self.tmp / 'proj' / 'wt'
        self.wt.mkdir(parents=True)
        self.folder = self.tmp / 'workers'
        self.procs = []
        self.addCleanup(self.cleanup)

    def cleanup(self):
        for p in self.procs:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except OSError:
                pass
            p.wait()
        subprocess.run(['rm', '-rf', str(self.tmp)])

    def brief(self, name='inc1'):
        return w.write_brief(self.folder, project='P', product='X', increment='inc1', title='T', request='fai X',
                             criteria=['a', 'b'], owns=['src/a/**'], contract='C', base='abc123', tests=['pytest -q'],
                             version=3, name=name)

    def script(self, body, name='fake'):
        p = self.tmp / name
        p.write_text(body)
        p.chmod(0o755)
        return str(p)

    def run_cmd(self, argv, name='inc1', **kw):
        """Start through the real Popen, remember it for cleanup and for reaping."""
        def popen(*a, **k):
            proc = subprocess.Popen(*a, **k)
            self.procs.append(proc)
            return proc
        return w.start('command-fake', self.wt, self.brief(name), self.folder, argv=argv, env=SECRET_ENV,
                       popen=popen, **kw)

    def wait_dead(self, rec, limit=3):
        end = time.time() + limit
        while time.time() < end and w.status(rec)['alive']:
            time.sleep(0.05)


class TestBackendsBrief(Base):
    def test_backends(self):
        found = w.backends(which=lambda n: self.script('#!/bin/sh\necho "1.2.3 (fake)"\n', n) if n == 'claude' else None)
        self.assertTrue(found['claude-cli']['available'])
        self.assertEqual(found['claude-cli']['verified'], 'solo help')
        self.assertIn('1.2.3', found['claude-cli']['note'])
        self.assertFalse(found['codex-cli']['available'])
        self.assertEqual(found['codex-cli']['verified'], 'non verificato')
        self.assertEqual(found['sequential']['verified'], 'fallback')

    def test_backends_never_raises(self):
        def boom(n):
            raise RuntimeError
        self.assertTrue(w.backends(which=boom)['sequential']['available'])

    def test_brief_content(self):
        t = self.brief().read_text()
        for s in ('- a\n- b', 'src/a/**', 'rifiutate', 'abc123', 'versione 3', 'pytest -q', 'Non fare push',
                  '~/.productdev', 'Non leggere file fuori dal worktree'):
            self.assertIn(s, t)
        self.assertEqual(self.brief().name, 'inc1.md')

    def test_brief_refuses_secret(self):
        with self.assertRaises(ValueError):
            w.write_brief(self.folder, project='P', product='X', increment='i', title='T',
                          request='usa sk-' + 'a' * 30, criteria=[], owns=[], contract='', base='b', tests=[], version=1)


class TestStart(Base):
    FORBIDDEN = ('bypassPermissions', '--dangerously', '--bare', 'danger-full-access')

    def capture(self, backend, **kw):
        seen = {}

        def popen(cmd, **k):
            seen.update(cmd=cmd, **k)
            return type('P', (), {'pid': 4242})()
        rec = w.start(backend, self.wt, self.brief(), self.folder, env=SECRET_ENV, popen=popen, **kw)
        return rec, seen

    def test_argv_and_env(self):
        for backend in ('claude-cli', 'codex-cli'):
            rec, seen = self.capture(backend, model='m')
            self.assertEqual(rec['argv'], seen['cmd'])
            self.assertFalse([a for a in seen['cmd'] for f in self.FORBIDDEN if f in a])
            self.assertEqual(set(seen['env']), {'PATH', 'HOME', 'LANG', 'TERM', 'TMPDIR', 'USER', 'LOGNAME'})
            self.assertTrue(seen['start_new_session'])
            self.assertIs(seen['stdin'], subprocess.DEVNULL)
            self.assertEqual(seen['cwd'], str(self.wt.resolve()))
            self.assertTrue(rec['stream'].endswith('inc1.stream.jsonl'))
        self.assertIn('dontAsk', self.capture('claude-cli')[1]['cmd'])
        self.assertIn('workspace-write', self.capture('codex-cli')[1]['cmd'])
        cmd = self.capture('claude-cli', test_prefixes=['pytest'])[1]['cmd']
        self.assertIn('Bash(pytest*)', cmd[cmd.index('--allowedTools') + 1])

    def test_effort(self):
        self.assertRaises(ValueError, self.capture, 'claude-cli', effort='ultra')
        self.assertRaises(ValueError, self.capture, 'codex-cli', effort='max')
        self.capture('claude-cli', effort='max')
        self.capture('codex-cli', effort='max', supported_efforts=['max'])

    def test_tools(self):
        self.assertRaises(ValueError, self.capture, 'claude-cli', allowed_tools=['Read', 'Bash'])
        self.assertRaises(ValueError, self.capture, 'claude-cli', allowed_tools=['Bash(*)'])
        _, seen = self.capture('claude-cli', allowed_tools=['Read', 'WebFetch'])
        self.assertIn('Read,WebFetch', seen['cmd'])
        _, seen = self.capture('claude-cli')
        self.assertNotIn('WebFetch', ' '.join(seen['cmd']))

    def test_validation(self):
        with self.assertRaises(ValueError):
            w.start('claude-cli', self.tmp / 'nope', self.brief(), self.folder)
        outside = self.tmp / 'elsewhere'
        outside.mkdir()
        (outside / 'b.md').write_text('x')
        with self.assertRaises(ValueError):
            w.start('claude-cli', self.wt, outside / 'b.md', self.folder)
        with self.assertRaises(ValueError):
            w.start('command-x', self.wt, self.brief(), self.folder)  # no argv

    def test_sequential(self):
        rec = w.start('sequential', self.wt, 'x', self.folder)
        self.assertEqual(rec, {'backend': 'sequential', 'mode': 'coordinator'})
        self.assertEqual(w.status(rec), {'state': 'coordinator'})
        self.assertFalse(w.stop(rec)['stopped'])


class TestStatus(Base):
    def test_running(self):
        rec = self.run_cmd([self.script(FAKE_SLOW)])
        time.sleep(0.3)
        st = w.status(rec)
        self.assertEqual((st['state'], st['alive'], st['last_event_type']), ('running', True, 'system'))
        self.assertGreater(st['stream_bytes'], 0)

    def test_finished_ok_and_collect(self):
        rec = self.run_cmd([self.script(FAKE_OK)])
        self.wait_dead(rec)
        self.assertEqual(w.status(rec)['state'], 'finished_ok')
        (self.folder / 'inc1.stderr.txt').write_text('x' * 2000)
        c = w.collect(rec)
        self.assertEqual((c['outcome'], c['last_message']), ('finished_ok', 'fatto'))
        self.assertEqual(len(c['stderr_tail']), 800)

    def test_failed(self):
        rec = self.run_cmd([self.script(FAKE_FAIL)])
        self.wait_dead(rec)
        self.assertEqual(w.status(rec)['state'], 'failed')

    def test_gone_unknown(self):
        rec = self.run_cmd([self.script(FAKE_SLOW)])
        time.sleep(0.3)
        os.killpg(rec['pid'], signal.SIGKILL)
        self.wait_dead(rec)
        st = w.status(rec)
        self.assertEqual((st['state'], st['alive']), ('gone_unknown', False))

    def test_pid_reuse(self):
        rec = self.run_cmd([self.script(FAKE_SLOW)])
        time.sleep(0.3)
        self.assertEqual(w.status(rec, ps=lambda pid: ('S', 99999), group=lambda *a: False)['state'], 'gone_unknown')

    def test_missing_file_and_codex(self):
        rec = {'backend': 'codex-cli', 'pid': 99999999, 'started_at': time.time(), 'stream': str(self.tmp / 'no')}
        self.assertEqual(w.status(rec)['state'], 'gone_unknown')
        s = self.tmp / 's.jsonl'
        s.write_text('{"type":"turn.completed"}\n{"type":"x"}\n')
        self.assertEqual(w.status(dict(rec, stream=str(s)))['state'], 'finished_ok')
        self.assertIsNone(w.collect(dict(rec, stream=str(s), last_message=str(self.tmp / 'no')))['last_message'])
        (self.tmp / 'last.txt').write_text('ciao')
        self.assertEqual(w.collect(dict(rec, stream=str(s), last_message=str(self.tmp / 'last.txt')))['last_message'], 'ciao')


class TestStop(Base):
    def test_sigint_then_sigterm(self):
        marker = self.tmp / 'marker'
        rec = self.run_cmd([self.script(FAKE_STUBBORN), str(marker)])
        time.sleep(2.0)  # the child must have installed its SIGINT handler even when the machine is busy
        sent = []

        def kill(pid, sig):
            sent.append(sig)
            os.killpg(pid, sig)
        res = w.stop(rec, grace=1, kill=kill)
        self.wait_dead(rec)
        self.assertEqual(sent, [signal.SIGINT, signal.SIGTERM])
        self.assertEqual((res['stopped'], res['signal']), (True, 'SIGTERM'))
        self.assertEqual(marker.read_text(), 'int')

    def test_sigint_enough(self):
        rec = self.run_cmd([self.script(FAKE_SLOW)])
        time.sleep(0.3)
        res = w.stop(rec, grace=6)  # generous: the machine may be busy
        self.assertEqual((res['stopped'], res['signal']), (True, 'SIGINT'))

    def test_not_ours(self):
        other = subprocess.Popen(['sleep', '5'], start_new_session=True)
        self.procs.append(other)
        rec = {'backend': 'command-x', 'pid': other.pid, 'started_at': time.time() - 100000, 'stream': str(self.tmp / 'no')}
        calls = []
        res = w.stop(rec, grace=0.2, kill=lambda *a: calls.append(a))
        self.assertEqual((res['stopped'], res['signal'], calls), (False, 'none', []))
        self.assertIsNone(other.poll())

    def test_gone(self):
        rec = self.run_cmd([self.script(FAKE_OK)])
        self.wait_dead(rec)
        self.assertEqual(w.stop(rec)['signal'], 'none')


class TestOwns(unittest.TestCase):
    def test_overlap(self):
        cases = [(['src/a/**'], ['src/a/*'], True), (['src/a'], ['src/a/b/c.py'], True),
                 (['src/a/**'], ['src/b/**'], False), (['src/a/**'], ['src/ab/**'], False),
                 (['src/*.py'], ['src/x.py'], True), (['src/*.py'], ['src/b/*.js'], False),
                 (['src/*/x'], ['src/a/x/y'], True), ([], ['src/a'], True), (None, [], True),
                 (['a', 'b'], ['c', 'b/z'], True), (['a'], ['b'], False), (['**'], ['x/y'], True)]
        for a, b, exp in cases:
            self.assertEqual(w.owns_overlap(a, b), exp, (a, b))
            self.assertEqual(w.owns_overlap(b, a), exp, (b, a))

    def test_disjoint_all(self):
        self.assertTrue(w.disjoint_all([['a/**'], ['b/**'], ['c']]))
        self.assertFalse(w.disjoint_all([['a/**'], ['b/**'], ['a/x']]))
        self.assertFalse(w.disjoint_all([['a'], []]))
        self.assertTrue(w.disjoint_all([['a']]))

    def test_within(self):
        paths = ['src/a/x.py', 'src/a/b/y.py', 'src/b/z.py', 'README.md', '.env']
        self.assertEqual(w.within_owns(paths, ['src/a/**']), ['src/b/z.py', 'README.md', '.env'])
        self.assertEqual(w.within_owns(paths, ['src/a', '*.md']), ['src/b/z.py', '.env'])
        self.assertEqual(w.within_owns(paths, ['src/*']), ['README.md', '.env'])
        self.assertEqual(w.within_owns(paths, []), paths)
        self.assertEqual(w.within_owns(paths, None), paths)


if __name__ == '__main__':
    unittest.main()
