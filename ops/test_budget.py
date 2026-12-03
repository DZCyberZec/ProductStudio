"""Global call budgets across modules: totals are ceilings for the whole run, modules share the residue."""
import json
import unittest

import modules
import profiles
import research
from bridge import RateLimitError
from gates import GateError
from test_pipeline import FAKE_CLI, Engine, answer

# The review answer depends on the module under review (its criterion id) and on how many times it was asked.
PATCH = r'''
if role == 'review' and step.get('verdicts') is not None:
    import re
    cid = re.findall(r'"id": ?"(C\d+)"', prompt)[0]
    path = os.path.join(box, 'counts.json')
    counts = json.load(open(path)) if os.path.exists(path) else {}
    seq = step['verdicts'].get(cid, ['ACCEPT'])
    kind = seq[min(counts.get(cid, 0), len(seq) - 1)]
    counts[cid] = counts.get(cid, 0) + 1
    json.dump(counts, open(path, 'w'))
    payload = {'recommendation': kind, 'criteria': [{'id': cid, 'pass': kind == 'ACCEPT', 'quote': 'SYNTHETIC', 'reason': 'synthetic'}],
               'findings': [] if kind == 'ACCEPT' else [{'criterion_id': cid, 'evidence': 'SYNTHETIC', 'severity': 'high',
                            'remedy': 'FIX', 'blocking_reason': 'mandatory_requirement', 'source_urls': []}]}
'''
NS = (1, 2, 4, 8)
MARK = "mode, payload = step.get('mode', 'ok'), step.get('payload')\n"


class BudgetTest(Engine):
    def setUp(self):
        super().setUp()
        (self.box / 'cli.py').write_text(FAKE_CLI.replace(MARK, MARK + PATCH))
        self.count = 0

    def launch(self, n, gpt=None, model=None, verdicts=None, queue=None, resume=False):
        """A fresh project of n modules with a small global budget, then one modular run."""
        self.count += 1
        name = f'b{n}x{self.count}'
        self.total = {'gpt_calls': gpt or n + 1, 'model_calls': model or 2 * n + 2}
        code = profiles.create(self.root, name, {
            'name': 'Progetto ' + name, 'request': 'Ricerca sintetica con budget globale per ' + name,
            'criteria': [f'Criterio {i}' for i in range(1, n + 1)], 'brief_text': 'BRIEF-BUDGET',
            'budget': dict(self.total, total_tokens=1000000),
            'modules': [{'id': f'm{i}', 'title': f'M{i}', 'criteria': [f'C{i}'], 'primary_sources': ['pagina'],
                         'work': {'objective': 'analizzare', 'steps': ['leggere'], 'stop_conditions': ['stop']}}
                        for i in range(1, n + 1)]})['code']
        self.name, self.code = name, code
        for stale in ('log.jsonl', 'counts.json'):
            (self.box / stale).unlink(missing_ok=True)
        return self.again(verdicts, queue)

    def again(self, verdicts=None, queue=None, resume=False):
        review = {'verdicts': verdicts or {}, 'payload': None}
        (self.box / 'queue.json').write_text(json.dumps(
            dict({'strategy': [{'mode': 'fail'}], 'execution': [answer()], 'review': [review]}, **(queue or {}))))
        return modules.run(self.name, 'r1', code=self.code, resume=resume)

    def states(self, n):
        return [self.state(f'r1.m{i}', self.name) for i in range(1, n + 1)]

    def assert_within_total(self, n):
        calls = sum(research.used(s)[0] for s in self.states(n))
        gpt = sum(research.used(s)[1] for s in self.states(n))
        self.assertLessEqual(calls, self.total['model_calls'])
        self.assertLessEqual(gpt, self.total['gpt_calls'])
        limited = sum(c.get('status') == 'rate_limited' for s in self.states(n) for c in s['calls'])
        self.assertEqual(len(self.log()) - limited, calls)  # quota refusals are logged but not consumption

    def test_forced_corrections_never_exceed_the_total_and_every_module_gets_its_review(self):
        for n in NS:
            with self.subTest(modules=n):
                result = self.launch(n, verdicts={f'C{i}': ['REVISE'] for i in range(1, n + 1)})
                self.assert_within_total(n)
                self.assertEqual(self.roles().count('review'), sum(r in ('review',) for r in self.roles()))
                for s in self.states(n):
                    self.assertGreaterEqual(research.used(s)[1], 1)  # the reserve left room for a review
                self.assertEqual(result['status'], 'budget_exhausted')  # resumable after an explicit extension

    def test_a_module_in_need_uses_what_the_others_left(self):
        for n in NS:
            with self.subTest(modules=n):
                result = self.launch(n, verdicts={f'C{n}': ['REVISE', 'ACCEPT']})
                last = self.states(n)[-1]
                self.assertEqual(len(last['calls']), 4)  # two executions and two reviews: the others used two each
                self.assertEqual(result['modules'][-1]['status'], 'completed')
                self.assertEqual(result['status'], 'completed')
                self.assert_within_total(n)

    def test_correction_that_would_leave_no_review_is_not_sent(self):
        for n in NS:
            with self.subTest(modules=n):
                result = self.launch(n, verdicts={'C1': ['REVISE']})
                first = self.states(n)[0]
                self.assertEqual((first['status'], len(first['calls'])), ('budget_exhausted', 4))
                self.assertEqual(result['modules'][0]['status'], 'budget_exhausted')
                self.assertEqual([c['role'] for c in first['calls']], ['execution', 'review', 'execution', 'review'])
                self.assertEqual(self.roles().count('execution'), n + 1)  # no third execution was started
                self.assert_within_total(n)

    def test_gpt_residue_alone_stops_a_correction(self):
        for n in NS:
            with self.subTest(modules=n):
                self.launch(n, gpt=n, model=2 * n + 10, verdicts={'C1': ['REVISE']})
                first = self.states(n)[0]
                self.assertEqual((first['status'], len(first['calls'])), ('budget_exhausted', 2))
                self.assert_within_total(n)

    def test_uncertain_call_counts_and_is_not_measured(self):
        for n in NS:
            with self.subTest(modules=n):
                result = self.launch(n, queue={'execution': [{'mode': 'fail'}, answer()]})
                first = self.states(n)[0]
                self.assertEqual(first['status'], 'stopped_uncertain')
                self.assertEqual(research.used(first), (1, 0))
                self.assertEqual(result['modules'][0]['calls'], 1)
                self.assertEqual(result['modules'][0]['calls_unmeasured'], 1)
                done = [c for s in self.states(n)[1:] for c in s['calls']]
                self.assertTrue(all(c['measured'] for c in done))
                self.assertEqual(result['calls_unmeasured'], 1)
                self.assertEqual(result['tokens_measured'] > 0, n > 1)
                self.assertIn('non disponibile', (self.root / result['document']).read_text())
                self.assert_within_total(n)

    def test_resume_after_quota_pause_counts_each_call_once(self):
        for n in NS:
            with self.subTest(modules=n):
                limited = {'execution': [{'mode': 'ratelimit'}, answer()]}
                with self.assertRaises(RateLimitError):
                    self.launch(n, queue=limited)
                self.assertEqual(research.used(self.states(1)[0]), (0, 0))  # refused by the provider's quota: nothing consumed
                result = self.again(queue=limited, resume=True)
                first = self.states(n)[0]
                self.assertEqual([c['measured'] for c in first['calls']], [False, True, True])
                self.assertEqual(first['calls'][0]['status'], 'rate_limited')
                self.assertEqual(result['status'], 'completed')
                self.assert_within_total(n)
                again = len(self.log())
                self.again(queue=limited, resume=True)
                self.assertEqual(len(self.log()), again)

    def test_extensions_are_summed_from_one_file_and_absent_means_none(self):
        self.launch(1)
        self.assertEqual(research.extensions(self.name, 'r1'), {'gpt_calls': 0, 'model_calls': 0, 'total_tokens': 0, 'web_calls_total': 0})
        self.write(f'projects/{self.name}/runs/r1/budget-extensions.json', [
            {'at': 't1', 'reason': 'a', 'deltas': {'gpt_calls': 1, 'model_calls': 2}},
            {'at': 't2', 'reason': 'b', 'deltas': {'model_calls': 1, 'total_tokens': 50000}}])
        self.assertEqual(research.extensions(self.name, 'r1'), {'gpt_calls': 1, 'model_calls': 3, 'total_tokens': 50000, 'web_calls_total': 0})

    def test_static_validation_of_the_global_budget(self):
        def create(name, n, total, **extra):  # extra: per-module fields
            return profiles.create(self.root, name, {
                'name': 'Progetto ' + name, 'request': 'Ricerca sintetica con budget globale per ' + name,
                'criteria': [f'Criterio {i}' for i in range(1, n + 1)], 'brief_text': 'BRIEF',
                'budget': dict(total, total_tokens=1000000),
                'modules': [dict({'id': f'm{i}', 'title': f'M{i}', 'criteria': [f'C{i}'], 'primary_sources': ['p'],
                                  'work': {'objective': 'x', 'steps': ['y'], 'stop_conditions': ['z']}}, **extra)
                            for i in range(1, n + 1)]})
        with self.assertRaisesRegex(GateError, 'revisione obbligatoria'):
            create('troppo-poco-gpt', 3, {'gpt_calls': 2, 'model_calls': 10})
        with self.assertRaisesRegex(GateError, 'revisione obbligatoria'):
            create('troppo-poco-modello', 3, {'gpt_calls': 4, 'model_calls': 5})
        with self.assertRaisesRegex(GateError, 'supera il totale'):
            create('modulo-oltre', 2, {'gpt_calls': 3, 'model_calls': 8}, budget={'model_calls': 9, 'total_tokens': 500000})
        create('giusto', 3, {'gpt_calls': 3, 'model_calls': 6})


if __name__ == '__main__':
    unittest.main()
