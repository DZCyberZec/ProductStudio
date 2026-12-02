import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path

import replay

A1 = 'def alpha():\n    return "alpha-v1-quotable-line"\n'
A2 = 'def alpha():\n    return "alpha-v2-quotable-line"\n'
B = '\n'.join(f'row_{i} = "beta-filler-{i}"' for i in range(150)) + '\nBETA_MARK = "beta-unique-evidence"\n'
TOML1, TOML2 = '[project]\nname = "x"\n', '[project]\nname = "y"\n'
PLAN = json.dumps({'answer': 'a', 'recommendation': 'r', 'risks': ['k'], 'steps': ['s' * 500]})
CRITERIA = 'C0: nessuna regressione\nC1: beta funziona\nC2: alpha funziona'


def diff_new(path, text):
    body = ''.join(f'+{l}\n' for l in text.splitlines())
    return f'diff --git a/{path} b/{path}\nnew file mode 100644\n--- /dev/null\n+++ b/{path}\n@@ -0,0 +1 @@\n{body}'


def diff_mod(path, old, new):
    return f'diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -1 +1 @@\n-{old.splitlines()[1]}\n+{new.splitlines()[1]}\n'


def packet(files, diffs, log='ok\n', exit_code=0):
    parts = ['=== RICHIESTA ORIGINALE ===\nfai la cosa\n', f'=== CRITERI ===\n{CRITERIA}\n',
             '=== SPECIFICA APPROVATA ===\nspec\n', f'=== PIANO GPT ===\n{PLAN}\n',
             '=== FILE MODIFICATI ===\n' + '\n'.join(files) + '\n', '=== DIFF ===\n' + ''.join(diffs)]
    parts += [f'=== FILE FINALE {p} ===\n{t}\n' for p, t in files.items()]
    parts.append(f'=== LOG TEST npm test (exit {exit_code}) ===\n{log}\n')
    return ''.join(parts)


def answer(findings, quote='alpha-v1-quotable-line', c1_quote='beta-unique-evidence'):
    return json.dumps({'recommendation': 'ok', 'criteria': [
        {'id': 'C0', 'pass': True, 'quote': quote, 'reason': ''},
        {'id': 'C1', 'pass': True, 'quote': c1_quote, 'reason': ''},
        {'id': 'C2', 'pass': True, 'quote': quote, 'reason': ''}], 'findings': findings})


def finding(evidence):
    return {'criterion_id': 'C2', 'evidence': evidence, 'severity': 'low', 'remedy': 'x', 'blocking_reason': 'none'}


def snapshot(root):
    return {str(p): (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest()) if p.is_file() else None
            for p in sorted(Path(root).rglob('*'))}


class ReplayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.state = Path(cls.tmp.name)
        cls.inputs = {}
        root = cls.state / 'ops' / 'runtime' / 'proj'
        files1 = {'a.py': A1, 'b.py': B}
        files2 = {'a.py': A2, 'b.py': B}
        files3 = {'a.py': A1, 'pyproject.toml': TOML1}
        files4 = {'a.py': A1, 'pyproject.toml': TOML2}
        big_log = 'x' * 20000
        calls = [
            ('run1', 1, packet(files1, [diff_new('a.py', A1), diff_new('b.py', B)], big_log),
             answer([finding('alpha-v1-quotable-line')])),
            # a.py changed, b.py unchanged and imported by nothing; the finding quotes b.py (dropped, not in include)
            ('run1', 2, packet(files2, [diff_mod('a.py', A1, A2), diff_new('b.py', B)]),
             answer([finding('beta-unique-evidence'), finding('alpha-v2-quotable-line'), finding('never seen anywhere')],
                    quote='alpha-v2-quotable-line')),
            ('run2', 1, packet(files3, [diff_new('a.py', A1), diff_new('pyproject.toml', TOML1)]),
             answer([], c1_quote='name = "x"')),
            ('run2', 2, packet(files4, [diff_mod('a.py', A1, A1), diff_new('pyproject.toml', TOML2)]),
             answer([finding('name = "y"')], c1_quote='name = "y"')),
            ('run3', 1, packet(files1, [diff_new('a.py', A1), diff_new('b.py', B)]), answer([])),
            ('run3', 2, packet(files1, [diff_new('a.py', A1)]), None),  # no review.txt: skipped
        ]
        for run, n, text, ans in calls:
            d = root / run / 'calls' / f'{n:02d}'
            d.mkdir(parents=True)
            (d / 'review.input.txt').write_text(text)
            cls.inputs[(run, f'{n:02d}')] = text
            if ans:
                (d / 'review.txt').write_text(ans)
                (d / 'review.receipt.json').write_text('{}')
        (root / 'run1' / 'state.json').write_text(json.dumps(
            {'calls': [{'n': 1, 'role': 'review', 'usage': {'input_tokens': 777}}, {'n': 2, 'role': 'review'}]}))
        (root / 'run2').joinpath('state.json').write_text('{not json')
        cls.before = snapshot(cls.state)
        cls.result = replay.replay_project(cls.state, 'proj')
        cls.by = {(c['run'], c['call']): c for c in cls.result['calls']}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_state_folder_untouched(self):
        self.assertEqual(self.before, snapshot(self.state))

    def test_old_chars_are_measured(self):
        for key, c in self.by.items():
            self.assertEqual(c['old_chars'], len(self.inputs[key]))
            self.assertEqual(c['saved_percent'], round(100 * (c['old_chars'] - c['new_chars']) / c['old_chars'], 1))
            self.assertEqual(c['approx_tokens_new'], c['new_chars'] // 3)

    def test_tokens_from_usage_only(self):
        self.assertEqual(self.by[('run1', '01')]['old_tokens_recorded'], 777)
        self.assertIsNone(self.by[('run1', '02')]['old_tokens_recorded'])
        self.assertIsNone(self.by[('run2', '01')]['old_tokens_recorded'])  # corrupt state.json

    def test_transforms(self):
        new = replay.transform(replay.split_sections(self.inputs[('run1', '01')]), {'log_tail_green': 6000})
        text = replay.join_sections(new)
        self.assertIn('[file nuovo b.py: ', text)
        self.assertNotIn('+BETA_MARK', text)
        self.assertIn('[omessi dal pacchetto: steps]', text)
        self.assertIn('[solo ultimi 6000 caratteri]', text)
        self.assertLess(len(text), len(self.inputs[('run1', '01')]) - 10000)
        self.assertEqual(replay.join_sections(replay.split_sections(self.inputs[('run1', '01')])), self.inputs[('run1', '01')])

    def test_labels(self):
        self.assertEqual(self.by[('run1', '01')]['differential'], 'first')
        self.assertEqual(self.by[('run1', '02')]['differential'], 'carried')
        self.assertEqual(self.by[('run2', '02')]['differential'], 'wide')
        self.assertEqual(self.by[('run3', '01')]['differential'], 'first')

    def test_carried_drops_unchanged_file(self):
        c = self.by[('run1', '02')]
        self.assertEqual(c['carried_criteria'], ['C1'])
        self.assertLess(c['new_chars'], c['old_chars'] * 0.8)

    def test_evidence_loss_reported(self):
        c = self.by[('run1', '02')]
        self.assertEqual(c['recorded_findings'], 3)
        self.assertEqual(c['evidence_found_in_new_artifact'], 1)
        self.assertEqual(len(c['evidence_missing']), 1)
        m = c['evidence_missing'][0]
        self.assertEqual((m['finding'], m['where_it_was']), (0, 'FILE FINALE b.py'))
        self.assertEqual(m['evidence_head'], 'beta-unique-evidence')
        self.assertEqual(c['evidence_not_in_old_packet'], [2])

    def test_wide_keeps_evidence(self):
        c = self.by[('run2', '02')]
        self.assertEqual(c['evidence_missing'], [])
        self.assertEqual(c['evidence_found_in_new_artifact'], 1)
        self.assertEqual(c['carried_criteria'], [])

    def test_duplicates(self):
        self.assertEqual(self.by[('run1', '01')]['duplicated_old_chars'], 0)
        spec = len('=== SPECIFICA APPROVATA ===') + len('\nspec\n')
        self.assertGreaterEqual(self.by[('run1', '02')]['duplicated_old_chars'], spec)
        # run3/01 repeats run1/01 files, request, spec and criteria verbatim
        self.assertGreater(self.by[('run3', '01')]['duplicated_old_chars'], len(B))
        self.assertGreater(self.by[('run3', '01')]['duplicated_new_chars'], 0)

    def test_skipped_and_summary(self):
        self.assertEqual(self.result['skipped'], [{'run': 'run3', 'call': '02', 'reason': 'review.txt mancante (chiamata senza risposta)'}])
        s = self.result['summary']
        self.assertEqual(s['calls'], 5)
        self.assertEqual(s['old_chars'], sum(len(t) for k, t in self.inputs.items() if k in self.by))
        self.assertEqual(s['evidence_missing'], 1)
        self.assertEqual(s['differential'], {'first': 3, 'carried': 1, 'wide': 1})
        self.assertIn('caratteri // 3', s['method'])

    def test_render_and_cli(self):
        self.assertIn('run1', replay.render_table(self.result))
        self.assertEqual(replay.summarize([], [])['calls'], 0)
        self.assertEqual(replay.replay_project(self.state, 'nessuno')['calls'], [])
        self.assertEqual(self.before, snapshot(self.state))


if __name__ == '__main__':
    unittest.main()
