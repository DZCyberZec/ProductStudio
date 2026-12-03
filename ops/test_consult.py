"""Strategic consultation, with the fake CLI of the pipeline tests: no provider, network or Claude is contacted."""
import argparse
import json
import subprocess
import sys
import threading
import time
from pathlib import Path
from unittest.mock import patch

import bridge
import consult
import productlab
from gates import GateError
from test_pipeline import REPO, Engine

TOPIC = 'scelta-prezzo'


def reply(text='SYNTHETIC-ANSWER', recommendation='SYNTHETIC-REC'):
    return {'payload': {'answer': text, 'options': [{'label': 'A', 'tradeoff': 'costa'}],
                        'recommendation': recommendation, 'assumptions': [], 'open_questions': [],
                        'not_verified': ['tutto']}}


class Consult(Engine):
    def setUp(self):
        super().setUp()

        def fake_command(provider, model, effort, research=False, output_schema=None):
            self.assertEqual(Path(output_schema).stem, 'consult-role')
            self.assertEqual(provider, 'codex')
            return [sys.executable, str(self.box / 'cli.py'), 'strategy', provider, str(self.box),
                    '-c', 'web_search="disabled"']

        item = patch.object(bridge, 'command', side_effect=fake_command)
        item.start()
        self.addCleanup(item.stop)
        wait = patch.object(consult, 'LOCK_WAIT', 0)
        wait.start()
        self.addCleanup(wait.stop)
        self.queue = {'strategy': [reply('FIRST-ANSWER-TEXT'), reply('SECOND-ANSWER-TEXT')]}
        (self.root / 'ops/schemas/consult-role.json').write_text((REPO / 'ops/schemas/consult-role.json').read_text())
        (self.root / 'doc').mkdir()
        (self.root / 'doc/nota.txt').write_text('NOTA-ALLEGATA')

    def ask(self, question='Domanda?', **kwargs):
        (self.box / 'queue.json').write_text(json.dumps(self.queue))
        kwargs.setdefault('reason', 'serve un parere sul prezzo')
        return consult.consult(TOPIC, question, **kwargs)

    def test_creation_and_two_turns_send_only_context_and_decisions(self):
        first = self.ask('FIRST-QUESTION-TEXT', context='CTX-UNO', decisions=['Target: cantine piccole'])
        self.assertEqual((first['status'], first['budget']['gpt_calls']), ('completed', 3))
        data = json.loads((self.root / f'projects/{TOPIC}/consult/consult.json').read_text())
        self.assertEqual((data['context'], data['decisions'][0]['source']), ('CTX-UNO', 'owner'))
        self.ask('Seconda?', context='CTX-DUE')
        prompts = [item['prompt'] for item in self.log()]
        self.assertEqual(len(prompts), 2)
        self.assertIn('Target: cantine piccole', prompts[1])
        self.assertIn('CTX-UNO', prompts[0])
        self.assertIn('CTX-DUE', prompts[1])  # the context given with a turn reaches that turn
        for gone in ('CTX-UNO', 'FIRST-ANSWER-TEXT', 'FIRST-QUESTION-TEXT', 'SYNTHETIC-REC'):
            self.assertNotIn(gone, prompts[1])
        self.assertEqual([item['paid_keys'] for item in self.log()], [[], []])
        turn = consult.show(TOPIC)['turns'][0]
        self.assertEqual((turn['n'], turn['status'], turn['tokens'], turn['measured'], turn['contribution']),
                         (1, 'completed', 1100, True, 'SYNTHETIC-REC'))
        self.assertTrue(turn['reason'])

    def test_answer_file_and_output_declare_unverified_opinion(self):
        result = self.ask()
        self.assertEqual(result['status'], 'completed', result['turns'])
        text = (self.root / result['answer_file']).read_text()
        for out in (text, json.dumps(result, ensure_ascii=False), json.dumps(consult.show(TOPIC), ensure_ascii=False)):
            self.assertIn('Parere di GPT non verificato, nessuna fonte controllata dal motore', out)
            self.assertNotIn('memoria', out.lower())
        self.assertNotIn('memoria', consult.INSTRUCTION.lower())
        self.assertNotIn('claude', ''.join(self.roles()))

    def test_cap_blocks_next_turn_without_calling(self):
        self.ask(gpt_calls=1)
        before = len(self.log())
        with self.assertRaisesRegex(GateError, 'Tetto'):
            self.ask('Ancora?')
        with self.assertRaisesRegex(GateError, 'solo alla creazione'):
            self.ask('Ancora?', gpt_calls=5)
        self.assertEqual(len(self.log()), before)

    def test_reason_required_and_context_limit(self):
        with self.assertRaises(GateError):
            self.ask(reason=' ')
        with self.assertRaises(GateError):
            self.ask(context='x' * 12001)
        self.assertEqual(self.log(), [])

    def test_rate_limit_leaves_pending_and_retry_does_not_duplicate(self):
        self.queue['strategy'] = [{'mode': 'ratelimit'}, reply()]
        result = self.ask('Q1')
        self.assertEqual(result['status'], 'pending')
        shown = consult.show(TOPIC)
        self.assertEqual([(t['n'], t['status']) for t in shown['turns']], [(1, 'pending')])
        self.assertEqual(len(self.log()), 1)  # no automatic retry
        idle = self.ask('Q1')  # asking again is not a retry: the owner has to ask for it
        self.assertEqual((idle['status'], len(self.log())), ('pending', 1))
        again = self.ask('Q1', retry_quota=True)
        self.assertEqual((again['status'], len(again['turns'])), ('completed', 1))
        self.assertEqual(again['turns'][0]['attempts'], 2)
        self.assertEqual(again['budget']['used'], 1)

    def test_uncertain_outcome_stops_and_is_never_resent(self):
        self.queue['strategy'] = [{'mode': 'fail'}, reply()]
        result = self.ask('Q1')
        self.assertEqual(result['status'], 'stopped_uncertain')
        self.assertEqual(len(self.log()), 1)
        self.assertEqual(consult.show(TOPIC)['budget']['used'], 1)

    def test_attachments_confined_truncated_and_declared(self):
        for bad in ('../fuori.txt', '/etc/hosts', 'doc/.env'):
            with self.assertRaises(GateError):
                self.ask(attach=[bad])
        self.assertEqual(self.log(), [])
        (self.root / 'doc/grande.txt').write_text('Z' * 40000)
        self.ask(attach=['doc/nota.txt', 'doc/grande.txt'])
        prompt = self.log()[0]['prompt']
        self.assertIn('NOTA-ALLEGATA', prompt)
        self.assertIn('TRONCATO', prompt)
        self.assertLessEqual(prompt.count('Z'), 30000 - len('NOTA-ALLEGATA'))

    def test_question_and_context_files_are_confined_and_credentials_refused(self):
        (self.root / 'doc/.env').write_text('TOKEN=segreto')
        (self.root / 'doc/domanda.txt').write_text('DOMANDA-DA-FILE')
        self.assertEqual(consult.read_input('doc/domanda.txt'), 'DOMANDA-DA-FILE')
        for bad in ('/etc/hosts', '../fuori.txt', 'doc/.env', 'doc/chiave.pem'):
            with self.assertRaises(GateError):
                consult.read_input(bad)
        args = argparse.Namespace(topic=TOPIC, question=None, question_file='/etc/hosts', reason='motivo', attach=[],
                                  context_file=None, decision=[], gpt_calls=None, show=False)
        status = {'pin_ok': True, 'certified': True, 'reason': None}
        with patch.object(productlab, 'auth'), patch.object(productlab, 'engine_status', return_value=status):
            with self.assertRaises(GateError):
                productlab.consultation(args)
        self.assertEqual(self.log(), [])

    def test_unusable_answer_is_a_malformed_output_not_an_uncertain_one(self):
        self.queue = {'strategy': [{'payload': {'risposta': 'campo sbagliato'}}]}
        result = self.ask()
        self.assertEqual(result['status'], 'malformed_output')
        self.assertEqual(consult.show(TOPIC)['budget']['used'], 1)  # the call was made: it counts

    def test_cli_requires_terminal_pin_and_reports_certification(self):
        args = argparse.Namespace(topic=TOPIC, question='Q', question_file=None, reason='motivo', attach=[],
                                  context_file=None, decision=['Decisione X'], gpt_calls=None, show=False)
        (self.box / 'queue.json').write_text(json.dumps(self.queue))
        status = {'pin_ok': True, 'certified': False, 'reason': 'collaudo non eseguito'}
        with patch.object(productlab, 'auth') as auth, patch.object(productlab, 'engine_status', return_value=status):
            result = productlab.consultation(args)
        auth.assert_called_once_with(('codex',))
        self.assertEqual((result['status'], result['engine_certified']), ('completed', False))
        with patch.dict('os.environ', {'ORCA_TERMINAL_HANDLE': ''}):
            with self.assertRaises(GateError):
                productlab.consultation(args)
        with patch.object(productlab, 'engine_status', return_value=dict(status, pin_ok=False)):
            with self.assertRaises(GateError):
                productlab.consultation(args)
        args.show = True
        self.assertEqual(productlab.consultation(args)['decisions'][0]['text'], 'Decisione X')


class Identity(Consult):
    """Identity, lock, liveness and recovery of a consultation: never a second send by accident."""

    def data(self):
        return json.loads((self.root / f'projects/{TOPIC}/consult/consult.json').read_text())

    def set_turn(self, **fields):
        data = self.data()
        data['turns'][-1].update(fields)
        (self.root / f'projects/{TOPIC}/consult/consult.json').write_text(json.dumps(data))

    def test_context_is_saved_before_the_call_and_reaches_the_current_turn(self):
        self.ask('Q1', context='CTX-NUOVO-DEL-TURNO')
        self.assertIn('CTX-NUOVO-DEL-TURNO', self.log()[0]['prompt'])

    def test_packet_has_the_strategic_fields_and_no_history(self):
        self.ask('DOMANDA-X', context='OBIETTIVO-REALE', alternatives='ALT-GIA-VALUTATE', reasoning='TESI-DI-CLAUDE',
                 open_points='DISACCORDO-APERTO', decisions=['DEC-APPROVATA'])
        prompt = self.log()[0]['prompt']
        for needle in ('OBIETTIVO-REALE', 'ALT-GIA-VALUTATE', 'TESI-DI-CLAUDE', 'DISACCORDO-APERTO', 'DEC-APPROVATA',
                       'DOMANDA-X', 'serve un parere sul prezzo', 'non sei d\'accordo'):
            self.assertIn(needle, prompt)
        self.ask('Seconda?')
        self.assertNotIn('TESI-DI-CLAUDE', self.log()[1]['prompt'])

    def test_identical_completed_request_returns_the_saved_answer_for_free(self):
        first = self.ask('Q1', context='C')
        again = self.ask('Q1', context='C', reason='altro motivo')
        self.assertEqual((again['status'], again['reused'], len(self.log())), ('completed', True, 1))
        self.assertEqual(again['answer'], first['answer'])
        self.assertEqual(again['budget']['used'], 1)
        wanted = self.ask('Q1', context='C', again=True)  # a deliberate new consultation
        self.assertEqual((wanted['status'], len(self.log()), wanted['budget']['used']), ('completed', 2, 2))
        self.assertEqual(self.data()['turns'][1]['repeat_of'], first['turn'])
        self.assertEqual(len({t['id'] for t in self.data()['turns']}), 2)

    def test_busy_lock_refuses_without_declaring_anything_uncertain(self):
        self.ask('Q1')
        self.set_turn(status='submitted')
        holder = consult.Lock(TOPIC)
        self.assertTrue(holder.take())
        try:
            result = self.ask('Q2')
            self.assertEqual(result['status'], 'in_progress')
            self.assertEqual(self.data()['turns'][-1]['status'], 'submitted')  # untouched
            self.assertEqual(consult.show(TOPIC)['running'], True)
        finally:
            holder.release()
        self.assertEqual(len(self.log()), 1)

    def test_a_submitted_turn_without_receipt_was_never_sent(self):
        self.ask('Q1')
        data = self.data()
        data['turns'][0].update(status='submitted', folder=data['turns'][0]['folder'] + '-ghost')
        (self.root / f'projects/{TOPIC}/consult/consult.json').write_text(json.dumps(data))
        again = self.ask('Q2')
        self.assertEqual(again['status'], 'completed')
        self.assertEqual([t['status'] for t in again['turns']], ['not_sent', 'completed'])
        self.assertEqual(again['budget']['used'], 1)

    def test_live_child_blocks_a_new_send_and_is_not_declared_uncertain(self):
        self.ask('Q1')
        child = subprocess.Popen(['sleep', '30'])
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        receipt = self.root / self.data()['turns'][0]['folder'] / 'strategy.receipt.json'
        done = json.loads(receipt.read_text())
        receipt.write_text(json.dumps(dict(done, status='submitted', pid=child.pid, argv=['sleep', '30'])))
        self.set_turn(status='submitted')
        result = self.ask('Q2')
        self.assertEqual(result['status'], 'in_progress')
        self.assertEqual((len(self.log()), self.data()['turns'][0]['status']), (1, 'submitted'))

    def test_dead_child_without_completion_is_uncertain_with_evidence_and_never_resent(self):
        self.ask('Q1')
        receipt = self.root / self.data()['turns'][0]['folder'] / 'strategy.receipt.json'
        done = json.loads(receipt.read_text())
        receipt.write_text(json.dumps({k: v for k, v in dict(done, status='submitted', pid=2 ** 22 + 7).items()
                                       if k not in ('output_sha256', 'finished_at')}))
        self.set_turn(status='submitted')
        shown = consult.show(TOPIC)
        turn = shown['turns'][0]
        self.assertEqual((turn['status'], turn['evidence']['child_alive'], turn['evidence']['lock']), ('stopped_uncertain', False, 'libero'))
        blocked = self.ask('Q1')
        self.assertEqual((blocked['status'], blocked['resend_blocked'], len(self.log())), ('stopped_uncertain', True, 1))
        forced = self.ask('Q1', again=True)
        self.assertEqual((forced['status'], len(self.log())), ('completed', 2))

    def test_completed_call_whose_state_was_lost_is_recovered_not_resent(self):
        first = self.ask('Q1')
        self.set_turn(status='submitted', contribution=None, answer_file=None)  # the process died before saving
        shown = consult.show(TOPIC)
        self.assertEqual((shown['turns'][0]['status'], shown['turns'][0]['recovered']), ('completed', True))
        self.assertEqual((len(self.log()), shown['budget']['used']), (1, 1))
        self.assertEqual(shown['turns'][0]['contribution'], 'SYNTHETIC-REC')
        self.assertTrue(first['turn'])

    def test_quota_pause_keeps_input_control(self):
        self.queue['strategy'] = [{'mode': 'ratelimit'}, reply('R2')]
        self.ask('Q1')
        other = self.ask('DOMANDA-DIVERSA')  # new inputs never resume the stopped request
        self.assertEqual(other['status'], 'completed')
        self.assertEqual([t['status'] for t in other['turns']], ['superseded', 'completed'])
        self.assertEqual(other['budget']['used'], 1)

    def test_credentials_are_refused_before_any_call(self):
        for field in ({'context': 'token ghp_' + 'a' * 30}, {'reasoning': 'AKIA' + 'B' * 16},
                      {'alternatives': '-----BEGIN RSA PRIVATE KEY-----'}):
            with self.assertRaisesRegex(GateError, 'credenziale'):
                self.ask(**field)
        self.assertEqual(self.log(), [])

    def test_brief_file_carries_the_whole_request_and_paths_stay_relative(self):
        (self.root / 'doc/brief.json').write_text(json.dumps({
            'question': 'Domanda dal brief', 'reason': 'motivo dal brief', 'context': 'CTX-BRIEF',
            'reasoning': 'TESI-BRIEF', 'decisions': ['DEC-BRIEF'], 'attach': ['doc/nota.txt']}))
        args = argparse.Namespace(topic=TOPIC, brief='doc/brief.json', question=None, question_file=None, reason=None,
                                  attach=[], context_file=None, decision=[], gpt_calls=None, show=False, wait=False,
                                  again=False, retry_quota=False)
        (self.box / 'queue.json').write_text(json.dumps(self.queue))
        status = {'pin_ok': True, 'certified': True, 'reason': None}
        with patch.object(productlab, 'auth'), patch.object(productlab, 'engine_status', return_value=status):
            result = productlab.consultation(args)
        self.assertEqual(result['status'], 'completed')
        prompt = self.log()[0]['prompt']
        for needle in ('CTX-BRIEF', 'TESI-BRIEF', 'DEC-BRIEF', 'NOTA-ALLEGATA', 'motivo dal brief'):
            self.assertIn(needle, prompt)
        absolute = str(self.root / 'doc/brief.json')
        with self.assertRaisesRegex(GateError, 'relativo alla radice'):
            consult.read_brief(absolute)
        (self.root / 'doc/storto.json').write_text(json.dumps({'question': 'q', 'extra': 1}))
        with self.assertRaisesRegex(GateError, 'chiavi ammesse'):
            consult.read_brief('doc/storto.json')
        (self.root / 'doc/liste.json').write_text(json.dumps({'question': 'q', 'open_points': ['uno', 'due'], 'alternatives': ['A']}))
        brief = consult.read_brief('doc/liste.json')  # lists of lines in text fields are kept, not rejected
        self.assertEqual((brief['open_points'], brief['alternatives']), ('- uno\n- due', '- A'))
        for name, body in (('vuota', {'question': 'q', 'context': []}), ('mista', {'question': 'q', 'open_points': ['a', 1]}),
                           ('contesto', {'question': 'q', 'context': ['a']}),
                           ('righe-vuote', {'question': 'q', 'open_points': ['', ' ']})):
            (self.root / f'doc/{name}.json').write_text(json.dumps(body))
            with self.assertRaisesRegex(GateError, 'deve essere un testo'):
                consult.read_brief(f'doc/{name}.json')  # only the three lightweight fields accept a non-empty list of lines
        (self.root / 'doc/numero.json').write_text(json.dumps({'question': 'q', 'reasoning': 3}))
        with self.assertRaisesRegex(GateError, 'deve essere un testo'):
            consult.read_brief('doc/numero.json')

    def test_wait_reads_engine_state_by_identity_and_a_timeout_is_not_a_failure(self):
        self.ask('Q1', context='C')
        data = self.data()
        turn = data['turns'][0]
        done = consult.wait(TOPIC, turn['id'], None, max_seconds=5, step=0.01)
        self.assertEqual((done['status'], done['turn']), ('completed', turn['id']))
        child = subprocess.Popen(['sleep', '30'])
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        receipt = self.root / turn['folder'] / 'strategy.receipt.json'
        receipt.write_text(json.dumps(dict(json.loads(receipt.read_text()), status='submitted', pid=child.pid,
                                           argv=['sleep', '30'])))
        self.set_turn(status='submitted')
        waiting = consult.wait(TOPIC, None, turn['key'], max_seconds=0.05, step=0.01)
        self.assertEqual((waiting['status'], waiting['turn']), ('in_progress', turn['id']))
        self.assertEqual(self.data()['turns'][0]['status'], 'submitted')
        with self.assertRaises(GateError):
            consult.wait(TOPIC, None, None)

    def test_submitted_turn_records_identity_timing_and_timeout(self):
        self.ask('Q1')
        turn = self.data()['turns'][0]
        for field in ('id', 'key', 'submitted_at', 'submitted_iso', 'timeout_seconds', 'engine_pid', 'terminal'):
            self.assertTrue(turn.get(field), field)
        self.assertEqual(turn['timeout_seconds'], 300)

    def test_wait_on_a_turn_that_was_never_sent_does_not_crash(self):
        self.ask('Q1')
        data = self.data()
        data['turns'][0].update(status='submitted', folder=data['turns'][0]['folder'] + '-ghost')
        (self.root / f'projects/{TOPIC}/consult/consult.json').write_text(json.dumps(data))
        done = consult.wait(TOPIC, data['turns'][0]['id'], None, max_seconds=2, step=0.01)
        self.assertEqual(done['status'], 'not_sent')

    def test_reused_pid_or_finished_receipt_never_blocks_the_topic(self):
        self.ask('Q1')
        child = subprocess.Popen(['sleep', '30'])
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        receipt = self.root / self.data()['turns'][0]['folder'] / 'strategy.receipt.json'
        done = json.loads(receipt.read_text())
        self.assertFalse(consult.alive(dict(done, pid=child.pid, argv=['codex', 'exec'])))  # another executable
        self.assertTrue(consult.alive(dict(done, pid=child.pid, argv=['sleep', '30'], started_at=time.time())))
        self.assertFalse(consult.alive(dict(done, pid=child.pid, argv=['sleep', '30'], started_at=time.time() - 3600)))
        receipt.write_text(json.dumps(dict(done, pid=child.pid, argv=['sleep', '30'])))  # completed receipt, live pid
        self.set_turn(status='submitted')
        self.assertEqual(self.ask('Q2')['status'], 'completed')
        self.assertEqual(self.data()['turns'][0]['status'], 'completed')

    def test_consult_waits_a_moment_for_a_lock_held_by_show(self):
        self.ask('Q1')
        holder = consult.Lock(TOPIC)
        self.assertTrue(holder.take())
        threading.Timer(0.3, holder.release).start()
        with patch.object(consult, 'LOCK_WAIT', 5):
            self.assertEqual(self.ask('Q2')['status'], 'completed')

    def test_receipt_without_pid_is_uncertain_but_declares_it_unknown(self):
        self.ask('Q1')
        receipt = self.root / self.data()['turns'][0]['folder'] / 'strategy.receipt.json'
        done = {k: v for k, v in json.loads(receipt.read_text()).items() if k not in ('pid', 'output_sha256')}
        receipt.write_text(json.dumps(dict(done, status='submitted')))
        self.set_turn(status='submitted')
        turn = consult.show(TOPIC)['turns'][0]
        self.assertEqual((turn['status'], turn['evidence']['child_alive']), ('stopped_uncertain', 'pid mai registrato'))

    def test_wait_by_brief_computes_the_same_key_as_the_send(self):
        (self.root / 'doc/brief.json').write_text(json.dumps({'question': 'Domanda', 'reason': 'motivo', 'context': 'C'}))
        args = argparse.Namespace(topic=TOPIC, brief='doc/brief.json', question=None, question_file=None, reason=None,
                                  attach=[], context_file=None, decision=[], gpt_calls=None, show=False, wait=True,
                                  turn=None, max_seconds=2, again=False, retry_quota=False)
        (self.box / 'queue.json').write_text(json.dumps(self.queue))
        status = {'pin_ok': True, 'certified': True, 'reason': None}
        with patch.object(productlab, 'auth'), patch.object(productlab, 'engine_status', return_value=status):
            sent = productlab.consultation(argparse.Namespace(**dict(vars(args), wait=False)))
            got = productlab.consultation(args)
        self.assertEqual((got['status'], got['turn']), ('completed', sent['turn']))

    def test_again_with_retry_quota_resumes_the_same_pending_turn(self):
        self.queue['strategy'] = [{'mode': 'ratelimit'}, reply()]
        self.ask('Q1')
        result = self.ask('Q1', again=True, retry_quota=True)
        self.assertEqual((result['status'], len(result['turns'])), ('completed', 1))


if __name__ == '__main__':
    import unittest
    unittest.main()
