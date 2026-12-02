"""Deterministic tests of the review packet: no duplicated content, selective inclusion, configurable limits."""
import json
import os
from pathlib import Path
from unittest.mock import patch

import core
import productdev as pd
from core import GateError
from test_productdev import CONSULT, GOOD, PY, Base, commit, sh, verdict

TEST = [PY, '-B', '-c', 'import calc; assert calc.add(2, 2) == 4']


class Packets(Base):
    def run_with(self, files, tests=None, level='S', plan=None, extra_commit=GOOD):
        spec = {'request': 'La somma deve sommare.', 'level': level, 'brief': 'Correggere add.', 'criteria': ['add somma'],
                'tests': [tests or TEST], 'setup': [], 'setup_network': False, 'base': 'main', 'plan': plan, 'ui': None}
        (self.tmp / 'spec.json').write_text(json.dumps(spec))
        made = pd.new_dev('demo', self.tmp / 'spec.json')
        pd.approve('demo', made['run'], made['confirm_code'])
        pd.verify('demo', made['run'], self.tree)
        for name, text in files.items():
            (self.tree / name).parent.mkdir(parents=True, exist_ok=True)
            (self.tree / name).write_text(text)
        commit(self.tree, 'calc.py', extra_commit)
        pd.verify('demo', made['run'], self.tree)
        return made['run']

    def packet(self, run):
        return pd.review('demo', run, self.tree, dry_run=True)

    def sent(self, run):
        self.answers = [verdict()]
        pd.review('demo', run, self.tree)
        return self.prompts[-1]

    def test_a_new_file_appears_once_and_modified_files_keep_their_hunks(self):
        run = self.run_with({'notes.txt': ''.join(f'riga-unica-{i}\n' for i in range(400))})
        prompt = self.sent(run)
        self.assertEqual(prompt.count('riga-unica-7\n'), 1)  # in FILE FINALE only
        self.assertIn('[file nuovo notes.txt', prompt)
        self.assertIn('+    return a + b', prompt)  # the hunk of the modified file is the diff to judge
        self.assertIn('=== FILE FINALE notes.txt ===', prompt)

    def test_the_packet_is_much_smaller_than_diff_plus_final_files(self):
        run = self.run_with({f'm{i}.txt': ('x' * 99 + '\n') * 300 for i in range(3)})  # 90 KB of new files
        out = self.packet(run)
        self.assertLess(out['chars'], 100_000)  # it used to be about 180 KB: every new file twice

    def test_generated_files_are_listed_but_not_sent(self):
        run = self.run_with({'static/app.min.js': 'var a=1;' * 20000})
        prompt = self.sent(run)
        self.assertNotIn('var a=1;var a=1;', prompt)
        self.assertIn('FILE NON INCLUSO', prompt)
        self.assertIn('static/app.min.js', prompt)

    def test_the_plan_is_sent_as_an_extract(self):
        self.answers = [{'answer': 'RISPOSTA', 'alternatives': [{'name': 'ALT-XYZ', 'tradeoffs': 't'}], 'recommendation': 'RACCOMANDO',
                         'risks': ['RISCHIO'], 'open_questions': ['Q-OPEN'], 'disagreements': [], 'assumptions': []}]
        plan = pd.consult('demo', 'plan', 'Piano?')['run']
        run = self.run_with({}, level='M', plan=plan)
        prompt = self.sent(run)
        self.assertIn('RACCOMANDO', prompt)
        self.assertIn('RISCHIO', prompt)
        self.assertNotIn('ALT-XYZ', prompt)
        self.assertIn('omessi dal pacchetto', prompt)

    def test_green_logs_are_capped_but_a_failing_log_keeps_its_full_tail(self):
        noisy = [PY, '-B', '-c', 'print("x" * 40000); import calc; assert calc.add(2, 2) == 4']
        run = self.run_with({}, tests=noisy)
        self.assertIn('[solo ultimi 6000 caratteri]', self.sent(run))
        self.assertEqual(pd.review_config()['log_tail_red'], 20_000)

    def test_a_second_review_also_sees_what_changed_since_the_first(self):
        run = self.run_with({})
        self.answers = [verdict(recommendation='REVISE', ok=False)]
        pd.review('demo', run, self.tree)
        self.assertNotIn('MODIFICHE DALLA REVIEW PRECEDENTE', self.prompts[-1])
        commit(self.tree, 'calc.py', GOOD + '# ritocco-dopo-la-review\n')
        pd.verify('demo', run, self.tree)
        self.answers = [verdict()]
        pd.review('demo', run, self.tree)
        self.assertIn('MODIFICHE DALLA REVIEW PRECEDENTE', self.prompts[-1])
        self.assertIn('+# ritocco-dopo-la-review', self.prompts[-1])

    def test_the_limit_is_configurable_and_an_overflow_never_splits_the_work(self):
        run = self.run_with({'big.txt': ('y' * 99 + '\n') * 1000})
        (pd.home() / 'review.json').write_text(json.dumps({'packet_chars': 50_000}))
        with self.assertRaises(GateError) as caught:
            self.packet(run)
        message = str(caught.exception)
        self.assertIn('nessuna divisione automatica', message)
        self.assertIn('FILE FINALE big.txt', message)
        self.assertEqual(self.prompts, [])
        (pd.home() / 'review.json').write_text(json.dumps({'packet_chars': 700_000}))
        self.assertLess(self.packet(run)['chars'], 700_000)

    def test_a_packet_above_the_old_200k_limit_now_fits_the_model_window(self):
        run = self.run_with({f'f{i}.txt': ('z' * 99 + '\n') * 1200 for i in range(2)})  # about 240 KB of new files
        out = self.packet(run)
        self.assertGreater(out['chars'], 200_000)
        self.assertEqual((out['limit'], out['limit_source']), (400_000, 'review.json'))

    def test_the_limit_never_exceeds_the_window_the_model_declares(self):
        run = self.run_with({})
        fake = Path(self.tmp / 'home')
        (fake / '.codex').mkdir(parents=True)
        (fake / '.codex' / 'models_cache.json').write_text(json.dumps({'models': [
            {'slug': pd.GPT[1], 'context_window': 1000, 'effective_context_window_percent': 100}]}))
        with patch('pathlib.Path.home', return_value=fake):
            self.assertEqual(pd.packet_limit(), (1800, 'finestra del modello'))
        self.assertEqual(pd.packet_limit()[0], 400_000)  # the real cache allows more than the configured value

    def test_the_dry_run_is_free_and_changes_nothing(self):
        run = self.run_with({})
        before = (pd.run_dir('demo', run) / 'state.json').read_text()
        out = self.packet(run)
        self.assertEqual((pd.run_dir('demo', run) / 'state.json').read_text(), before)
        self.assertEqual((self.prompts, out['review_calls_left']), ([], pd.MAX_REVIEW_CALLS))
        self.assertTrue(out['sections'][0]['chars'] >= out['sections'][-1]['chars'])

    def test_what_a_reviewer_may_quote_is_unchanged(self):
        run = self.run_with({'notes.txt': 'citabile-qui\n'})
        self.answers = [verdict(quote='citabile-qui')]
        self.assertEqual(pd.review('demo', run, self.tree)['status'], 'completed')  # quoting a new file still works
