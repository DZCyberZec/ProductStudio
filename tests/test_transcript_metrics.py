"""The transcript metrics script reads synthetic logs and reports what happened, without scoring. No model, no network."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import transcript_metrics as tm  # noqa: E402


def assistant(model, *blocks):
    return {'type': 'assistant', 'message': {'model': model, 'content': list(blocks)}}


def use(name, **data):
    return {'type': 'tool_use', 'name': name, 'input': data}


def result(text):
    return {'type': 'user', 'message': {'content': [{'type': 'tool_result', 'content': text}]}}


def text(value):
    return {'type': 'text', 'text': value}


class Metrics(unittest.TestCase):
    def build(self, folder):
        main = folder / 'abc.jsonl'
        sub = folder / 'abc' / 'subagents'
        sub.mkdir(parents=True)
        lines = [
            assistant('m-big', use('Agent', subagent_type='finder', model='haiku', prompt='x')),
            assistant('m-big', use('WebSearch', query='q'), use('Read', file_path='/notes/a.md'), use('Read', file_path='/other/b.md')),
            result('see https://seen.example/page for details'),
            result('# ProductLab\n## Priorities\ntext'),
            assistant('m-big', use('WebFetch', url='https://fetched.example/x'),
                      use('Bash', command='python3 ops/productlab.py consult topic --brief b.json')),
            assistant('m-big', text('Final: https://fetched.example/x, https://seen.example/page and https://invented.example/z.')),
        ]
        main.write_text('\n'.join(json.dumps(r) for r in lines) + '\nnot json\n')
        (sub / 'agent-1.jsonl').write_text('\n'.join(json.dumps(r) for r in [
            assistant('m-small', use('WebSearch', query='a'), use('WebSearch', query='b'), use('WebFetch', url='https://sub.example/')),
            result('https://sub.example/ and more')]))
        return main

    def test_counts_split_between_main_thread_and_subagents(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = tm.summary(self.build(Path(tmp)), ('/notes',))
        self.assertEqual(out['main']['models'], {'m-big': 4})
        self.assertEqual((out['main']['searches'], out['main']['engine_calls']), (1, 1))
        self.assertEqual(out['main']['fetched'], ['https://fetched.example/x'])
        self.assertEqual(out['main']['notes_read'], ['/notes/a.md'])
        self.assertEqual(out['skill_loaded'], {'priorities_section': True, 'old_method_section': False})
        self.assertEqual(out['subagents']['count'], 1)
        self.assertEqual((out['subagents']['models'], out['subagents']['searches']), ({'m-small': 1}, 2))
        self.assertEqual(out['subagents']['launches'], [{'type': 'finder', 'model': 'haiku'}])

    def test_final_answer_urls_never_seen_are_listed(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = tm.summary(self.build(Path(tmp)))
        self.assertEqual(out['final_answer']['urls_never_seen'], ['https://invented.example/z'])
        self.assertEqual(len(out['final_answer']['urls_cited']), 3)

    def test_realistic_shapes(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / 's.jsonl'
            split = {'type': 'assistant', 'message': {'id': 'msg1', 'model': 'm-big', 'content': [text('part one')]}}
            lines = [
                split, {**split, 'message': {**split['message'], 'content': [use('Read', file_path='/notes-x/z.md')]}},
                {'type': 'user', 'isMeta': True, 'message': {'content': [{'type': 'text', 'text': '# ProductLab\n## Method and autonomy'}]}},
                {'type': 'user', 'message': {'content': [{'type': 'tool_result', 'content': [{'type': 'text', 'text': 'a\nhttps://list.example/a\nNext'}]}]}},
                assistant('m-big', use('Bash', command='python3 "/e/ops/productlab.py" consult t --brief b.json')),
                assistant('m-big', use('Bash', command='python3 /e/ops/productlab.py consult t --wait --brief b.json')),
                assistant('m-big', use('Bash', command='python3 /e/ops/productlab.py consult t --show')),
                assistant('m-big', text('see https://list.example/a, and https://list.example/a/.')),
            ]
            log.write_text('\n'.join(json.dumps(r) for r in lines))
            out = tm.summary(log, ('/notes',))
            late = tm.summary(log, ('/notes',), start=5)
        self.assertEqual(out['main']['models'], {'m-big': 5})  # the split message counts once
        self.assertEqual(out['main']['engine_calls'], 1)  # launch only: --wait and --show are not consultations
        self.assertEqual(out['main']['notes_read'], [])  # /notes-x is not under /notes
        self.assertEqual(out['skill_loaded'], {'priorities_section': False, 'old_method_section': True})
        self.assertEqual(out['final_answer']['urls_cited'], ['https://list.example/a'])
        self.assertEqual(out['final_answer']['urls_never_seen'], [])  # a URL inside a list-shaped result is found, without the "\n"
        self.assertEqual(out['final_answer']['urls_not_fetched'], ['https://list.example/a'])
        self.assertEqual(late['main']['engine_calls'], 1)

    def test_the_report_has_no_score_or_threshold(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = self.build(Path(tmp))
            done = subprocess.run([sys.executable, str(ROOT / 'scripts/transcript_metrics.py'), str(log)], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        report = json.loads(done.stdout)
        self.assertIn('not a measure of quality', report['note'])
        self.assertFalse({'score', 'grade', 'pass', 'verdict'} & set(report))

    def test_empty_or_broken_log_does_not_crash(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / 'e.jsonl'
            log.write_text('garbage\n')
            out = tm.summary(log)
        self.assertEqual((out['final_answer']['chars'], out['subagents']['count']), (0, 0))


if __name__ == '__main__':
    unittest.main()
