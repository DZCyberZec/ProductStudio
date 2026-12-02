"""Context and method: what GPT receives. Synthetic regression of the first real consultation:
a large roadmap left out, an owner date that arrived after the answer, a bias towards not building."""
import json
from pathlib import Path
import unittest

import productdev as pd
from core import GateError
from test_productdev import CONSULT, Base, commit

ANSWER = dict(CONSULT, disagreements=['contesto X'],
              assumptions=[{'assumption': 'La data di apertura non è nota', 'reassess_if_false': 'ordine delle priorità'}])


def entry(date, owner, text, status='informazione'):
    return {'source': 'note/progetto.md', 'date': date, 'confirmed_by_owner': owner, 'status': status, 'text': text}


class Regression(Base):
    def grant(self, scope):
        pd.authorize('demo', scope, pd.authorize('demo', scope)['confirm_code'])

    def test_referenced_but_missing_document_is_reported_before_spending_a_call(self):
        commit(self.repo, 'app/CLAUDE.md', 'L\'unica roadmap valida è ROADMAP.md.\n')
        commit(self.repo, 'app/ROADMAP.md', 'riga\n' * 20000)
        report = pd.preview('demo', 'strategy', 'Ragioniamo', ['app/CLAUDE.md'])
        self.assertIn('app/ROADMAP.md', [o['file'] for o in report['referenced_not_included']])
        self.assertGreater(report['referenced_not_included'][0]['chars'], 90_000)
        self.assertEqual(self.prompts, [])
        self.assertEqual(pd.status('demo')['runs'], [])
        excerpt = pd.preview('demo', 'strategy', 'Ragioniamo', ['app/CLAUDE.md', 'app/ROADMAP.md:1-3'])
        self.assertEqual(excerpt['referenced_not_included'], [])
        self.assertLess(excerpt['chars'], report['chars'] + 200)
        self.assertIn('ESTRATTO righe 1-3 di 20000', pd.consult_packet('demo', 'strategy', 'q', ['app/ROADMAP.md:1-3']))
        for bad in ('app/ROADMAP.md:5-2', 'app/ROADMAP.md:1-999999', '.env:1-2'):
            with self.assertRaises(GateError):
                pd.preview('demo', 'strategy', 'q', [bad])

    def test_long_file_listing_is_summarised(self):
        names = [f'a/b/file-{i:04}-with-a-long-name.txt' for i in range(600)]
        text = pd.listing(names)
        self.assertIn('a/b/ (600 file)', text)
        self.assertLess(len(text), pd.LISTING_LIMIT + 100)
        self.assertIn('docs/ROADMAP.md', pd.listing(names + ['docs/ROADMAP.md']))

    def test_news_after_a_consultation_are_flagged_for_partial_review(self):
        self.answers = [ANSWER, ANSWER]
        pd.consult('demo', 'strategy', 'Prima')
        self.assertIsNone(pd.status('demo')['reassess'])
        pd.note('demo', 'request', 'Apriamo tra fine marzo e aprile.')
        flagged = pd.status('demo')['reassess']
        self.assertEqual([r['text'] for r in flagged['new_requests']], ['Apriamo tra fine marzo e aprile.'])
        self.assertEqual(flagged['assumptions'], ANSWER['assumptions'])
        pd.consult('demo', 'briefing', 'Cosa cambia?')
        for text in ('NOVITÀ DOPO', 'Rivaluta solo', 'La data di apertura non è nota', 'contesto X'):
            self.assertIn(text, self.prompts[1])
        self.assertNotIn('NOVITÀ DOPO', self.prompts[0])
        self.assertIsNone(pd.status('demo')['reassess'])

    def test_new_commits_count_as_news(self):
        self.answers = [ANSWER]
        pd.consult('demo', 'strategy', 'Prima')
        commit(self.repo, 'nuovo.py', 'x = 1\n')
        self.assertTrue(pd.status('demo')['reassess']['repository_changed'])

    def test_consultation_saved_before_this_version_still_flags_later_notes(self):
        self.answers = [CONSULT]
        pd.consult('demo', 'strategy', 'Prima')
        path = pd.project_dir('demo') / 'context.json'
        context = json.loads(path.read_text())
        context['last'] = {k: context['last'][k] for k in ('consult', 'mode', 'recommendation', 'open_questions')}
        context['decisions'].append({'at': '2999-01-01T00:00:00+0100', 'text': 'arrivata dopo'})
        path.write_text(json.dumps(context))
        self.assertEqual([d['text'] for d in pd.status('demo')['reassess']['new_decisions']], ['arrivata dopo'])

    def test_coordinator_opinion_is_separate_and_hidden_from_independent_strategy(self):
        pd.note('demo', 'claude', 'Secondo me meglio il portale CLAUDEVIEW')
        self.assertNotIn('CLAUDEVIEW', pd.consult_packet('demo', 'strategy', 'q', []))
        prompt = pd.consult_packet('demo', 'plan', 'q', [])
        self.assertIn('PARERE DEL COORDINATORE (Claude): contestabile', prompt)
        self.assertNotIn('CLAUDEVIEW', prompt.split('=== PARERE')[0])
        self.assertNotIn('CLAUDEVIEW', json.dumps(pd.status('demo')['context']['decisions']))

    def test_dossier_needs_its_own_consent_and_keeps_provenance(self):
        path = self.tmp / 'dossier.json'
        path.write_text(json.dumps([entry('2026-09-27', False, 'VECCHIA', 'progettato'),
                                    entry('2026-12-01', True, 'NUOVA', 'testato')]))
        with self.assertRaisesRegex(GateError, 'dossier'):
            pd.preview('demo', 'strategy', 'q', [], path)
        self.grant('dossier')
        prompt = pd.consult_packet('demo', 'strategy', 'q', [], path)
        self.assertLess(prompt.index('NUOVA'), prompt.index('VECCHIA'))
        self.assertIn('[2026-12-01 | testato | confermato dal proprietario | fonte: note/progetto.md]', prompt)
        self.assertIn('non confermato dal proprietario', prompt)
        path.write_text(json.dumps([entry('2026-12-01', True, 'x', 'fatto')]))
        with self.assertRaisesRegex(GateError, 'Dossier'):
            pd.preview('demo', 'strategy', 'q', [], path)
        path.write_text(json.dumps([entry('2026-12-01', True, 'chiave sk-' + 'a' * 30)]))
        with self.assertRaisesRegex(GateError, 'segreto'):
            pd.preview('demo', 'strategy', 'q', [], path)

    def test_method_prompts_are_adaptive_and_not_biased_towards_stopping(self):
        packets = {mode: pd.consult_packet('demo', mode, 'q', []) for mode in pd.MODES}
        for text in packets.values():
            self.assertNotIn('Cerca ragioni per bocciare', text)
            self.assertIn('costo opportunità', text)
            self.assertIn('FATTO', text)
        self.assertIn('Non trasformare la risposta in audit', packets['briefing'])
        self.assertNotIn('2 o 3 alternative', packets['briefing'])
        engine = ''.join(p.read_text() for p in [*pd.DEV.glob('[!t]*.py'), *pd.DEV.glob('prompts/*.md'),
                                                 pd.ENGINE / 'skills/productdev/SKILL.md'])
        for name in ('project-alpha', 'project-beta'):
            self.assertNotIn(name, engine.lower())

    def test_schema_requires_disagreements_and_assumptions(self):
        schema = json.loads((pd.DEV / 'schemas/consult.json').read_text())
        self.assertEqual(set(schema['required']), set(schema['properties']))
        self.assertTrue({'disagreements', 'assumptions'} <= set(schema['required']))


if __name__ == '__main__':
    unittest.main()
