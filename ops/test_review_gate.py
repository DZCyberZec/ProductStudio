"""Acceptance rules against the real, archived R1 reviews (offline fixtures, no model call).

The archived reviews predate blocking_reason and source_urls. Where a test adds them it is a
labelled simulation: the historical verdicts are never changed.
"""
import copy
import json
from pathlib import Path
import unittest

import jsonschema

import research
import runner
from gates import GateError

REPO = Path(__file__).resolve().parents[1]
FIXTURES = REPO / 'ops/fixtures/r1'


def load(name):
    return json.loads((FIXTURES / (name + '.json')).read_text())


def annotated(review, reason='none'):
    result = copy.deepcopy(review)
    for item in result['findings']:
        item.update(blocking_reason=reason, source_urls=[])
    return result


@unittest.skipUnless(FIXTURES.is_dir(), 'fixture R1 assenti')
class ArchivedReviewTest(unittest.TestCase):
    def verdict(self, case, review):
        return runner.review_accepts(review, case['criteria'], case['artifact'])

    def test_history_is_not_accepted_retroactively(self):
        schema = jsonschema.Draft202012Validator(json.loads((REPO / 'ops/schemas/review-role.json').read_text()))
        for name in ('review-original', 'review-full-evidence', 'review-final'):
            case = load(name)
            with self.subTest(name):
                self.assertIsNone(self.verdict(case, case['review']))
                self.assertFalse(schema.is_valid(case['review']))

    def test_final_r1_review_shape_completes_with_notes_only_when_marked_non_blocking(self):
        case = load('review-final')
        self.assertEqual((case['review']['recommendation'], [f['severity'] for f in case['review']['findings']]),
                         ('ACCEPT', ['low', 'low']))
        self.assertEqual(self.verdict(case, annotated(case['review'])), 'COMPLETED_WITH_NOTES')
        for reason in ('mandatory_requirement', 'insufficient_evidence', 'security'):
            with self.subTest(reason):
                self.assertIsNone(self.verdict(case, annotated(case['review'], reason)))
        one = annotated(case['review'])
        one['findings'][1]['severity'] = 'medium'
        self.assertIsNone(self.verdict(case, one))
        failed = annotated(case['review'])
        failed['criteria'][0]['pass'] = False
        self.assertIsNone(self.verdict(case, failed))
        clean = dict(case['review'], findings=[])
        self.assertEqual(self.verdict(case, clean), 'COMPLETED')
        self.assertIsNone(self.verdict(case, dict(clean, recommendation='REVISE')))

    def test_substantial_r1_reviews_stay_blocked_even_if_marked_non_blocking(self):
        for name in ('review-original', 'review-full-evidence'):
            case = load(name)
            with self.subTest(name):
                self.assertIsNone(self.verdict(case, annotated(case['review'])))

    def test_incomplete_or_unquoted_review_is_malformed(self):
        case = load('review-final')
        broken = annotated(case['review'])
        broken['criteria'] = broken['criteria'][:2]
        with self.assertRaises(GateError):
            self.verdict(case, broken)
        broken = annotated(case['review'])
        broken['findings'][0]['evidence'] = 'TEXT NOT IN THE ARTIFACT'
        with self.assertRaises(GateError):
            self.verdict(case, broken)

    def test_r1_findings_reach_the_researcher_unchanged(self):
        case = load('review-full-evidence')
        review = {'findings': annotated(case['review'], 'insufficient_evidence')['findings'], 'failed_criteria': []}
        block = research.correction_block(2, {'cause': 'revisione', 'review': review, 'pool': [], 'excluded': []})
        data = json.loads(block.split('FEEDBACK DEL GATE\n')[1])
        self.assertEqual(data['review_findings'], review['findings'])


class RulesTest(unittest.TestCase):
    def test_schema_requires_the_blocking_reason_and_policy_states_the_rule(self):
        item = json.loads((REPO / 'ops/schemas/review-role.json').read_text())['properties']['findings']['items']
        self.assertTrue({'blocking_reason', 'source_urls'} <= set(item['required']))
        policy = json.loads((next(b for b in (REPO, REPO / 'tests/governance') if (b / 'studio/policy.json').is_file()) / 'studio/policy.json').read_text())
        self.assertEqual((policy['max_corrections'], policy['max_corrections_scope']), (2, 'total_per_result'))
        self.assertIn('review_acceptance', policy)
        instructions = ' '.join((REPO / 'ops/agent-instructions.md').read_text().split())
        self.assertIn('A low severity never makes a mandatory requirement optional', instructions)


if __name__ == '__main__':
    unittest.main()
