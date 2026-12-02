"""Timeouts use a real local child process; agents are synthetic. No provider is contacted."""
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import bridge
import research
from bridge import CallTimeout, TIMEOUT_REASON


class Terminal(io.StringIO):
    def __init__(self, tty):
        super().__init__()
        self.tty = tty

    def isatty(self):
        return self.tty


class CallTimeoutTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    def test_limits_per_role_and_activity(self):
        self.assertEqual([bridge.timeout_for(*args) for args in
                          (('strategy', False), ('execution', True), ('review', False), ('execution', False))],
                         [300, 1800, 600, 300])

    def test_real_child_is_stopped_keeps_partial_events_and_is_never_resent(self):
        child = [sys.executable, '-c', 'import time; print(\'{"type":"system"}\', flush=True); time.sleep(30)']
        with patch.object(bridge, 'command', return_value=child), patch.object(bridge, 'timeout_for', return_value=1):
            with self.assertRaisesRegex(CallTimeout, 'Timeout'):
                bridge.call(self.folder, 'execution', 'claude', 'SYNTHETIC', 'm', 'low', research=True)
            receipt = json.loads((self.folder / 'execution.receipt.json').read_text())
            self.assertEqual((receipt['status'], receipt['reason'], receipt['timed_out'], receipt['timeout_seconds']),
                             ('checkpoint', TIMEOUT_REASON, True, 1))
            self.assertIn('system', (self.folder / 'execution.events.jsonl').read_text())
            self.assertFalse(research.process_alive(receipt['pid']))
            with patch.object(bridge.subprocess, 'Popen') as popen:
                with self.assertRaisesRegex(RuntimeError, 'nessun reinvio'):
                    bridge.call(self.folder, 'execution', 'claude', 'SYNTHETIC', 'm', 'low', research=True)
                popen.assert_not_called()

    def test_watcher_survives_a_half_written_character_and_never_leaves_the_child_running(self):
        child = ('import sys,time; o=sys.stdout.buffer; o.write(b"caff\\xc3"); o.flush(); time.sleep(0.5); '
                 'o.write(b"\\xa8"); o.flush()')

        def start(script):
            out, err = self.folder / 'out', self.folder / 'err'
            for path in (out, err):
                path.unlink(missing_ok=True)
            with out.open('x') as o, err.open('x') as e:
                process = subprocess.Popen([sys.executable, '-c', script], stdin=subprocess.PIPE,
                                           stdout=o, stderr=e, text=True)
            return process, out, err

        with patch.object(bridge, 'WATCH_SECONDS', 0.05):
            process, out, err = start(child)
            self.assertEqual(bridge.watched(process, 'x', 10, out, err, 5)[::2], ('caff\u00e8', None))
            process, out, err = start('import time; time.sleep(30)')
            with patch.object(bridge, 'web_calls', side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
                bridge.watched(process, 'x', 10, out, err, 5)
            self.assertIsNotNone(process.poll())

    def test_progress_only_on_a_terminal(self):
        for tty in (True, False):
            stream = Terminal(tty)
            with patch.object(bridge.sys, 'stderr', stream), patch.object(bridge, 'HEARTBEAT_SECONDS', 0.02):
                with bridge.progress('execution', True, 1800):
                    time.sleep(0.1)
            text = stream.getvalue()
            self.assertEqual('ruolo execution, fase ricerca web, trascorso 00:00 / 30:00' in text, tty)
            self.assertEqual(bool(text), tty)


if __name__ == '__main__':
    unittest.main()
