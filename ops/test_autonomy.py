"""Autonomy from GPT, explicit budget extension, failure kinds and the synthesis base. All offline, fake CLI."""
import json
import unittest
from unittest.mock import MagicMock, patch

import modules
import productlab
import profiles
import research
import test_budget
import test_pipeline
from gates import GateError
from test_pipeline import Engine, answer

WORK = {'objective': 'analizzare', 'steps': ['leggere'], 'stop_conditions': ['stop']}


class Patched(Engine):
    """The fake CLI answers each review for the criterion it is asked about (ACCEPT unless a sequence says otherwise)."""

    def setUp(self):
        super().setUp()
        (self.box / 'cli.py').write_text(test_pipeline.FAKE_CLI.replace(test_budget.MARK, test_budget.MARK + test_budget.PATCH))

    def queue_of(self, verdicts=None, **more):
        (self.box / 'queue.json').write_text(json.dumps(dict(
            {'execution': [answer()], 'review': [{'verdicts': verdicts or {}, 'payload': None}]}, **more)))


class QuickResearchTest(Patched):
    def quick(self, name='rapida', **extra):
        spec = {'name': 'Progetto ' + name, 'request': 'Ricerca rapida su ' + name, 'criteria': ['Evidenze per ' + name],
                'brief_text': 'BRIEF-RAPIDO', 'work': WORK, 'verification': 'none', 'budget': {'gpt_calls': 0}}
        return profiles.create(self.root, name, dict(spec, **extra))

    def test_claude_only_run_is_informative_never_approved_and_asks_codex_nothing(self):
        loaded = self.quick()
        self.queue_of()
        result = self.go('q1', 'rapida', loaded['code'])
        self.assertEqual(self.roles(), ['execution'])
        self.assertEqual((result['status'], result['kind']), ('delivered_unreviewed', 'not_reviewed'))
        self.assertFalse(result['status'].startswith('completed'))
        text = self.document(result)
        self.assertTrue(result['document'].endswith('DELIVERY.md'))
        self.assertIn('INFORMATIVA NON REVISIONATA', text)
        self.assertIn('non sottoposto a revisione indipendente', text)
        self.assertEqual(self.go('q1', 'rapida', loaded['code'])['status'], 'delivered_unreviewed')
        self.assertEqual(self.roles(), ['execution'])  # a finished run is never repeated
        self.assertEqual(productlab.providers_for(loaded['profile']), ('claude',))

    def test_validation_separates_informative_from_verified_research(self):
        with self.assertRaisesRegex(GateError, 'revisione indipendente richiede gpt_calls'):
            self.quick('indip', verification='independent')
        with self.assertRaisesRegex(GateError, 'serve un piano concordato'):
            profiles.create(self.root, 'senzapiano', {'name': 'B', 'request': 'richiesta senza alcun piano concordato', 'criteria': ['Criterio verificabile uno'],
                                             'brief_text': 'BRIEF', 'verification': 'none', 'budget': {'gpt_calls': 0}})
        with self.assertRaises(GateError):  # unknown values are refused, not ignored
            self.quick('strano', verification='maybe')

    def test_agreed_plan_without_modules_skips_the_strategist_but_keeps_the_independent_review(self):
        spec = {'name': 'P', 'request': 'Ricerca con piano concordato', 'criteria': ['Evidenze'], 'brief_text': 'BRIEF',
                'work': WORK}
        loaded = profiles.create(self.root, 'concordato', spec)
        self.queue_of()
        result = research.run('concordato', 'c1', code=loaded['code'])
        self.assertEqual(self.roles(), ['execution', 'review'])
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(productlab.providers_for(loaded['profile']), ('claude', 'codex'))

    def test_a_run_that_needs_review_cannot_be_approved_by_claude_when_gpt_is_unavailable(self):
        loaded = profiles.create(self.root, 'rev', {'name': 'R', 'request': 'Ricerca da sottoporre a revisione indipendente', 'criteria': ['Evidenze'],
                                                    'brief_text': 'BRIEF', 'work': WORK})
        self.queue_of()
        result = research.run('rev', 'r1', code=loaded['code'], review_allowed=False)
        self.assertEqual(result['status'], 'review_pending')
        self.assertEqual(self.roles(), ['execution'])


class AuthTest(unittest.TestCase):
    def test_single_provider_checks_touch_only_that_provider(self):
        seen = []

        def run(command, **_):
            seen.append(command[0])
            done = MagicMock(returncode=0, stderr='')
            done.stdout = json.dumps({'loggedIn': True, 'authMethod': 'claude.ai', 'planTier': 'max_5x'}) \
                if command[0] == 'claude' else 'Logged in using ChatGPT'
            return done
        with patch.object(productlab.subprocess, 'run', side_effect=run):
            self.assertEqual(sorted(productlab.auth(('claude',))), ['claude', 'paid_api_environment_removed'])
            self.assertEqual(seen, ['claude'])
            seen.clear()
            productlab.auth(('codex',))
            self.assertEqual(seen, ['codex'])

    def test_wrong_plan_is_still_refused(self):
        done = MagicMock(returncode=0, stderr='', stdout=json.dumps({'loggedIn': True, 'authMethod': 'api', 'planTier': 'x'}))
        with patch.object(productlab.subprocess, 'run', return_value=done):
            with self.assertRaises(RuntimeError):
                productlab.auth(('claude',))


class FailureKindsTest(unittest.TestCase):
    def test_six_causes_are_told_apart(self):
        kind = research.kind_of
        self.assertEqual(kind('rate_limited', 'quota'), 'provider_quota')
        self.assertEqual(kind('budget_exhausted', 'Budget di chiamate'), 'internal_budget')
        self.assertEqual(kind('delivered_not_approved', 'Strategia non conforme: x'), 'malformed_output')
        self.assertEqual(kind('delivered_not_approved', 'Revisione non valida per due volte: x'), 'malformed_output')
        self.assertEqual(kind('stopped_uncertain', 'Esito della chiamata execution non verificabile: timeout'), 'uncertain_outcome')
        self.assertEqual(kind('delivered_not_approved', 'Correzioni esaurite (2 su 2)'), 'quality_rejection')
        self.assertEqual(kind('stopped_uncertain', 'Esito della chiamata execution non verificabile: Uso tool non web inatteso'),
                         'security_violation')
        self.assertIsNone(kind('completed', None))


class ExtensionTest(Patched):
    launch, again, states = test_budget.BudgetTest.launch, test_budget.BudgetTest.again, test_budget.BudgetTest.states

    def setUp(self):
        super().setUp()
        self.count = 0

    def exhaust(self):
        # model 3 / GPT 2: execution, review, then the correction would leave no room for the review
        result = self.launch(1, gpt=2, model=3, verdicts={'C1': ['REVISE', 'ACCEPT']})
        self.assertEqual(result['status'], 'budget_exhausted')
        self.assertEqual(result['modules'][0]['status'], 'budget_exhausted')
        return result

    def test_budget_stop_is_distinct_and_keeps_everything_done(self):
        self.exhaust()
        state = self.states(1)[0]
        self.assertEqual((state['status'], state['stop_reason'].startswith('Budget insufficiente')), ('budget_exhausted', True))
        self.assertEqual(self.roles(), ['execution', 'review'])
        self.assertEqual(research.summary(state)['kind'], 'internal_budget')
        text = (self.root / state['document']).read_text()
        self.assertIn('budget interno esaurito', text)
        self.assertIn('productlab.py extend', text)

    def test_resume_without_extension_calls_nothing(self):
        self.exhaust()
        before = len(self.log())
        self.assertEqual(modules.run(self.name, 'r1', resume=True)['status'], 'budget_exhausted')
        self.assertEqual(len(self.log()), before)

    def test_extension_continues_only_the_pending_work_without_touching_the_briefing(self):
        self.exhaust()
        code = profiles.load(self.root, self.name)['code']
        research.extend(self.name, 'r1', 'la correzione serve a chiudere il rilievo', {'model_calls': 1})
        self.assertEqual(profiles.load(self.root, self.name)['code'], code)  # same approved briefing
        self.again(verdicts={'C1': ['REVISE', 'ACCEPT']})
        result = modules.run(self.name, 'r1', resume=True)
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(self.roles(), ['execution', 'review', 'execution', 'review'])  # nothing was repeated
        state = self.states(1)[0]
        self.assertEqual(research.used(state), (4, 2))
        self.assertEqual(research.extensions(self.name, 'r1')['model_calls'], 1)

    def test_extensions_are_explicit_validated_and_appended(self):
        self.exhaust()
        for bad in ({}, {'model_calls': -1}, {'model_calls': 99}, {'costo': 1}, {'gpt_calls': 'uno'}):
            with self.assertRaises(GateError):
                research.extend(self.name, 'r1', 'motivo', bad)
        with self.assertRaises(GateError):
            research.extend(self.name, 'r1', '  ', {'model_calls': 1})
        with self.assertRaises(GateError):
            research.extend(self.name, 'nessuna-run', 'motivo', {'model_calls': 1})
        research.extend(self.name, 'r1', 'primo', {'model_calls': 1})
        research.extend(self.name, 'r1', 'secondo', {'gpt_calls': 1, 'total_tokens': 100000})
        path = self.root / f'projects/{self.name}/runs/r1/budget-extensions.json'
        self.assertEqual([i['reason'] for i in json.loads(path.read_text())], ['primo', 'secondo'])
        self.assertEqual(research.extensions(self.name, 'r1'),
                         {'gpt_calls': 1, 'model_calls': 1, 'total_tokens': 100000, 'web_calls_total': 0})

    def test_non_modular_run_resumes_after_extension_without_repeating_research(self):
        spec = {'name': 'N', 'request': 'Ricerca non modulare', 'criteria': ['Evidenze'], 'brief_text': 'BRIEF',
                'work': WORK, 'budget': {'model_calls': 3, 'gpt_calls': 2}}
        code = profiles.create(self.root, 'nonmod', spec)['code']
        self.queue_of({'C1': ['REVISE', 'ACCEPT']})
        result = research.run('nonmod', 'n1', code=code)
        self.assertEqual((result['status'], result['kind']), ('budget_exhausted', 'internal_budget'))
        research.extend('nonmod', 'n1', 'una correzione in più', {'model_calls': 1})
        result = research.run('nonmod', 'n1', resume=True)
        self.assertEqual(self.roles()[:2], ['execution', 'review'])
        self.assertEqual(self.roles().count('execution'), 2)  # exactly one new execution: the correction
        self.assertIn(result['status'], ('completed', 'completed_with_notes'))


class ReviewFindingsTest(Patched):
    """Defects found by the independent review of this change."""

    def modular(self, name, n, work=False, **budget):
        spec = {'name': 'P' + name, 'request': 'Richiesta modulare ' + name, 'criteria': [f'Criterio {i}' for i in range(1, n + 1)],
                'brief_text': 'BRIEF', 'budget': budget,
                'modules': [dict({'id': f'm{i}', 'title': f'M{i}', 'criteria': [f'C{i}'], 'primary_sources': ['p']},
                                 **({'work': WORK} if work else {})) for i in range(1, n + 1)]}
        return profiles.create(self.root, name, spec)['code']

    def strategy_queue(self, **more):
        plan = {'payload': {'briefing': 'SYNTHETIC', 'work': WORK}}
        (self.box / 'queue.json').write_text(json.dumps(dict(
            {'strategy': [plan], 'execution': [answer()], 'review': [{'verdicts': {}, 'payload': None}]}, **more)))

    def test_the_reserve_counts_the_strategist_of_modules_without_an_agreed_plan(self):
        with self.assertRaisesRegex(GateError, 'budget globale non basta'):
            self.modular('corto', 2, gpt_calls=3, model_calls=8)  # 2 x (strategy + review) = 4 GPT calls are needed
        code = self.modular('giusto', 3, gpt_calls=6, model_calls=9)
        self.strategy_queue()
        result = modules.run('giusto', 'r1', code=code)
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(self.roles().count('strategy'), 3)
        self.assertEqual(result['gpt_calls'], 6)

    def test_a_strategist_call_that_would_leave_no_room_for_review_is_not_sent(self):
        loaded = profiles.create(self.root, 'senzapiano', {'name': 'S', 'request': 'Ricerca senza un piano concordato',
                                                           'criteria': ['Evidenze'], 'brief_text': 'BRIEF',
                                                           'budget': {'gpt_calls': 1}})
        self.strategy_queue()
        result = research.run('senzapiano', 'r1', code=loaded['code'])
        self.assertEqual((result['status'], result['kind']), ('budget_exhausted', 'internal_budget'))
        self.assertEqual(self.roles(), [])

    def test_an_extension_also_lifts_the_cap_a_module_declared_for_itself(self):
        code = self.modular('proprio', 1, work=True, gpt_calls=4, model_calls=8)
        path = self.root / 'projects/proprio/profile.json'
        data = json.loads(path.read_text())
        data['modules'][0]['budget'] = {'model_calls': 3}
        path.write_text(json.dumps(data))
        code = profiles.load(self.root, 'proprio')['code']
        self.queue_of({'C1': ['REVISE', 'ACCEPT']})
        self.assertEqual(modules.run('proprio', 'r1', code=code)['status'], 'budget_exhausted')
        research.extend('proprio', 'r1', 'una correzione in più', {'model_calls': 1})
        self.assertEqual(modules.run('proprio', 'r1', resume=True)['status'], 'completed')
        self.assertEqual(self.roles(), ['execution', 'review', 'execution', 'review'])

    def test_a_hand_written_or_malformed_extension_file_stops_the_run_instead_of_being_trusted(self):
        code = self.modular('manuale', 1, work=True, gpt_calls=4, model_calls=8)
        folder = self.root / 'projects/manuale/runs/r1'
        folder.mkdir(parents=True)
        for bad in ([{'reason': 'x', 'deltas': {'model_calls': -5}}], [{'deltas': {'model_calls': 1}}],
                    [{'reason': 'x', 'deltas': {'model_calls': 'molte'}}], [{'reason': 'x', 'deltas': {'model_calls': 999}}],
                    {'reason': 'x'}):
            (folder / 'budget-extensions.json').write_text(json.dumps(bad))
            with self.assertRaises(GateError):
                research.extensions('manuale', 'r1')
        (folder / 'budget-extensions.json').write_text(json.dumps([{'reason': 'ok', 'deltas': {'web_calls_total': 10}}]))
        self.assertEqual(research.extensions('manuale', 'r1')['web_calls_total'], 10)

    def test_a_quota_refusal_is_not_consumption(self):
        refused = {'status': 'rate_limited', 'calls': [{'role': 'review', 'status': 'rate_limited'},
                                                        {'role': 'execution', 'status': 'completed'}],
                   'pending': {'role': 'review'}}
        self.assertEqual(research.used(refused), (1, 0))
        self.assertEqual(research.used(dict(refused, status='active', pending=None)), (1, 0))
        self.assertEqual(research.used(dict(refused, status='active')), (2, 1))  # a call sent with no outcome counts

    def test_profile_without_gpt_calls_keeps_the_default_and_web_can_be_extended(self):
        loaded = profiles.create(self.root, 'default', {'name': 'D', 'request': 'Ricerca con i valori predefiniti',
                                                        'criteria': ['Evidenze'], 'brief_text': 'BRIEF', 'work': WORK})
        path = self.root / 'projects/default/profile.json'
        data = json.loads(path.read_text())
        del data['budget']['gpt_calls']
        path.write_text(json.dumps(data))
        code = profiles.load(self.root, 'default')['code']
        self.queue_of()
        self.assertEqual(research.run('default', 'r1', code=code)['status'], 'completed')
        research.extend('default', 'r1', 'più pagine', {'web_calls_total': 5})
        self.assertEqual(research.extensions('default', 'r1')['web_calls_total'], 5)

    def test_pending_states_are_quota_not_quality(self):
        for status in ('review_pending', 'awaiting_review', 'awaiting_strategy'):
            self.assertEqual(research.kind_of(status, None), 'provider_quota')


class SynthesisAndUnreviewedModulesTest(Patched):
    def project_of(self, name, n, **extra):
        spec = {'name': 'P' + name, 'request': 'Richiesta modulare ' + name, 'criteria': [f'Criterio {i}' for i in range(1, n + 1)],
                'brief_text': 'BRIEF', 'budget': {'gpt_calls': 4 * n, 'model_calls': 4 * n},
                'modules': [{'id': f'm{i}', 'title': f'M{i}', 'criteria': [f'C{i}'], 'primary_sources': ['p'], 'work': WORK}
                            for i in range(1, n + 1)]}
        return profiles.create(self.root, name, dict(spec, **extra))['code']

    def test_synthesis_base_sorts_every_module_by_trust_without_a_model(self):
        code = self.project_of('sint', 2, synthesis=True)
        self.queue_of()
        result = modules.run('sint', 'r1', code=code)
        self.assertEqual(self.roles().count('review'), 2)  # no extra GPT call for the synthesis
        text = (self.root / 'projects/sint/runs/r1/SYNTHESIS.md').read_text()
        self.assertIn('## Dati verificati', text)
        self.assertIn('m1 (completed)', text)
        self.assertIn('generata dal codice', text.lower())
        self.assertEqual(result['status'], 'completed')

    def test_no_synthesis_file_unless_requested(self):
        code = self.project_of('nosint', 1)
        self.queue_of()
        modules.run('nosint', 'r1', code=code)
        self.assertFalse((self.root / 'projects/nosint/runs/r1/SYNTHESIS.md').exists())

    def test_modules_of_a_quick_research_are_informative_and_gpt_is_never_called(self):
        code = self.project_of('inf', 2, verification='none', budget={'gpt_calls': 0, 'model_calls': 4})
        self.queue_of()
        result = modules.run('inf', 'r1', code=code)
        self.assertEqual(self.roles(), ['execution', 'execution'])
        self.assertEqual(result['status'], 'delivered_unreviewed')
        self.assertIn('INFORMATIVI non revisionati', (self.root / result['document']).read_text())


if __name__ == '__main__':
    unittest.main()
