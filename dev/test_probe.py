"""Deterministic tests: timeouts per call kind and the probe. No GPT call, no quota."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import core
import probe
import productdev as pd
from test_productdev import Base, GOOD, commit, verdict


class Timeouts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = patch.dict(os.environ, {'PRODUCTDEV_STATE': self.tmp.name})
        patcher.start()
        self.addCleanup(patcher.stop)

    def limit(self, key, role='strategy', research=False):
        with core.timeout_key(key):
            return core.bridge_module.timeout_for(role, research)

    def test_each_kind_has_its_own_documented_default(self):
        self.assertEqual([self.limit(k) for k in ('strategy', 'plan', 'briefing', 'audit')], [600] * 4)
        self.assertEqual(self.limit('review', 'review'), 900)

    def test_the_owner_overrides_per_kind_in_the_state_folder(self):
        Path(self.tmp.name, 'timeouts.json').write_text(json.dumps({'plan': 1200, 'review': 1500}))
        self.assertEqual((self.limit('plan'), self.limit('strategy'), self.limit('review', 'review')), (1200, 600, 1500))

    def test_values_are_validated_before_any_call_leaves(self):
        for bad in ({'plan': 10}, {'plan': 99999}, {'plan': '600'}, {'plan': 600.5}):
            Path(self.tmp.name, 'timeouts.json').write_text(json.dumps(bad))
            with self.assertRaises(ValueError):
                self.limit('plan')

    def test_research_calls_keep_the_shared_value_and_the_shared_file_is_untouched(self):
        self.assertEqual(self.limit('plan', 'strategy', research=True), 1800)
        before = (core.ENGINE / 'ops' / 'timeouts.json').read_text()
        json.loads(before)
        self.assertEqual(json.loads(before)['strategy'], 300)  # ops/ still says 300: only ProductDev's process differs

    def test_unknown_kinds_fall_back_to_the_role_then_to_the_shared_value(self):
        self.assertEqual(self.limit('altro', 'review'), 900)
        self.assertEqual(self.limit(None, 'execution'), 300)


class KeyPassedToTheCall(Base):
    def fake_call(self, folder, role, provider, prompt, model, effort, output_schema=None):
        self.kinds.append(core._current['key'])
        return super().fake_call(folder, role, provider, prompt, model, effort, output_schema)

    def test_consultations_and_reviews_are_called_with_their_own_kind(self):
        self.kinds = []
        from test_productdev import CONSULT
        self.answers = [CONSULT, CONSULT, verdict()]
        pd.consult('demo', 'strategy', 'Che ne pensi?')
        pd.consult('demo', 'plan', 'Piano?')
        spec = {'request': 'x', 'level': 'S', 'brief': 'y', 'criteria': ['c'], 'tests': [['/usr/bin/python3', '-B', '-c', 'import calc; assert calc.add(2, 2) == 4']],
                'setup': [], 'setup_network': False, 'base': 'main', 'plan': None, 'ui': None}
        (self.tmp / 'spec.json').write_text(json.dumps(spec))
        made = pd.new_dev('demo', self.tmp / 'spec.json')
        pd.approve('demo', made['run'], made['confirm_code'])
        pd.verify('demo', made['run'], self.tree)
        commit(self.tree, 'calc.py', GOOD)
        pd.verify('demo', made['run'], self.tree)
        pd.review('demo', made['run'], self.tree)
        self.assertEqual(self.kinds, ['strategy', 'plan', 'review'])
        self.assertIsNone(core._current['key'])  # the key never leaks to later calls


class Probe(Base):
    def open_call(self, pid, started_ago=100, limit=600, status='submitted', events=None, receipt_status='submitted'):
        run = pd.consult.__globals__['new_run_id']('demo', 'c')
        folder = pd.run_dir('demo', run)
        with core.RunState(pd.home(), 'demo', run) as state:
            state.data.update(kind='consult', mode='strategy', status='running',
                              calls=[{'n': 1, 'role': 'strategy', 'status': status}])
            state.save()
        call = folder / 'calls' / '01'
        call.mkdir(parents=True)
        core.save(call / 'strategy.receipt.json', {'role': 'strategy', 'status': receipt_status, 'pid': pid,
                                                   'started_at': time.time() - started_ago, 'timeout_seconds': limit})
        if events is not None:
            (call / 'strategy.events.jsonl').write_text(events)
        return run

    def alive(self):
        process = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])
        self.addCleanup(process.kill)
        return process

    def result(self, run, **patches):
        with patch.object(probe, 'connections', return_value=patches.get('link')):
            out = probe.probe('demo', run, sample=0)
        return out['open_calls'][0]

    def test_waiting_for_the_server_is_not_called_blocked_and_cpu_is_not_the_criterion(self):
        process = self.alive()
        run = self.open_call(process.pid, started_ago=3)  # the pid age (about 0 s) is consistent with a start 3 s ago
        out = self.result(run, link={'established': 1, 'hosts': ['104.18.0.1']})
        self.assertEqual(out['verdict'], 'in_attesa_della_risposta')
        self.assertIn('CPU ferma', out['meaning'])
        self.assertEqual(out['limit_seconds'], 600)
        self.assertLessEqual(out['remaining_seconds'], 597)
        self.assertIn('cpu_delta_info_only', out['process'])
        self.assertIn('non scrive eventi', out['events_note'])

    def test_no_connection_and_no_event_is_only_a_suspicion_after_the_grace_period(self):
        process = self.alive()
        run = self.open_call(process.pid, started_ago=3)
        with patch.object(probe, 'START_GRACE_SECONDS', 0):
            out = self.result(run, link={'established': 0, 'hosts': []})
        self.assertEqual(out['verdict'], 'nessun_segnale')
        self.assertIn('non provato', out['meaning'])
        self.assertIn('non reinviare', out['meaning'])

    def test_recent_events_mean_active(self):
        process = self.alive()
        run = self.open_call(process.pid, started_ago=3, events='{"type": "turn.started"}\n')
        out = self.result(run, link={'established': 0, 'hosts': []})
        self.assertEqual((out['verdict'], out['last_event']['type']), ('attivo', 'turn.started'))

    def test_a_vanished_process_without_an_answer_is_uncertain_and_never_resent(self):
        gone = subprocess.Popen([sys.executable, '-c', 'pass'])
        gone.wait()
        run = self.open_call(gone.pid)
        out = self.result(run)
        self.assertEqual(out['verdict'], 'scomparsa_senza_esito')
        self.assertIn('Nessun reinvio automatico', out['meaning'])
        self.assertEqual(self.prompts, [])

    def test_finished_and_timed_out_calls_are_told_apart(self):
        gone = subprocess.Popen([sys.executable, '-c', 'pass'])
        gone.wait()
        self.assertEqual(self.result(self.open_call(gone.pid, receipt_status='checkpoint'))['verdict'], 'interrotta')
        run = self.open_call(gone.pid, receipt_status='completed')
        out = probe.probe('demo', run, sample=0)['open_calls'][0]
        self.assertEqual(out['verdict'], 'conclusa')

    def test_a_reused_pid_is_not_taken_for_our_process(self):
        process = self.alive()
        run = self.open_call(process.pid, started_ago=5000)  # the real process is far younger than the call
        self.assertEqual(self.result(run)['verdict'], 'scomparsa_senza_esito')

    def test_beyond_the_limit_is_flagged_as_anomalous(self):
        process = self.alive()
        run = self.open_call(process.pid, started_ago=3, limit=60)
        with patch.object(probe.time, 'time', return_value=time.time() + 500):
            with patch.object(probe, 'ps_line', return_value={'stat': 'S', 'age_seconds': 503, 'cpu_seconds': 1}):
                out = probe.probe('demo', run, sample=0)['open_calls'][0]
        self.assertEqual(out['verdict'], 'oltre_il_limite')

    def test_a_call_that_never_left_consumed_nothing(self):
        run = self.open_call(None)
        (pd.run_dir('demo', run) / 'calls' / '01' / 'strategy.receipt.json').unlink()
        self.assertEqual(self.result(run)['verdict'], 'nessuna_ricevuta')

    def test_connections_are_read_from_the_real_process_table(self):
        server = socket.socket()
        server.bind(('127.0.0.1', 0))
        server.listen(1)
        self.addCleanup(server.close)
        port = server.getsockname()[1]
        child = subprocess.Popen([sys.executable, '-c',
                                  f'import socket,time; s=socket.create_connection(("127.0.0.1",{port})); time.sleep(30)'])
        self.addCleanup(child.kill)
        accepted, _ = server.accept()
        self.addCleanup(accepted.close)
        seen = probe.connections(child.pid)
        self.assertEqual((seen['established'], seen['hosts']), (1, ['127.0.0.1']))

    def test_the_cli_command_is_wired_and_read_only(self):
        process = self.alive()
        run = self.open_call(process.pid, started_ago=3)
        before = (pd.run_dir('demo', run) / 'state.json').read_text()
        out = probe.probe('demo', None, sample=0)
        self.assertEqual(out['open_calls'][0]['run'], run)
        self.assertEqual((pd.run_dir('demo', run) / 'state.json').read_text(), before)
        self.assertTrue(process.poll() is None)  # nothing was signalled
