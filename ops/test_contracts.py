"""Semantic contracts reject agent-generated transport and test metadata."""
import copy
import json
from pathlib import Path
import unittest

import jsonschema

import runner
from gates import GateError

ROOT = Path(__file__).resolve().parents[1]
WORK = {'objective': 'Synthetic objective', 'steps': ['Compare original criteria'], 'stop_conditions': ['Stop at gate']}
SOURCE = {'url': 'https://example.com/', 'quote': 'Example Domain', 'claim': 'Synthetic technical claim',
          'territory': 'global', 'source_type': 'official page'}


class ContractTest(unittest.TestCase):
    def setUp(self):
        self.payloads = {
            'strategy-role': {'briefing': 'Synthetic briefing', 'work': WORK},
            'execution-role': {'artifact': 'Synthetic artifact'},
            'review-role': {'recommendation': 'ACCEPT', 'criteria': [
                {'id': 'C1', 'pass': True, 'quote': 'Synthetic artifact', 'reason': 'Original criterion satisfied'}], 'findings': []},
            'research-role': {'research': 'Synthetic research', 'decision': {'proposal': 'INSUFFICIENT_DATA', 'rationale': 'No market data'},
                              'next_work': WORK, 'sources': [SOURCE]},
            'web-role': {'sources': [SOURCE]},
        }

    def validator(self, name):
        return jsonschema.Draft202012Validator(json.loads((ROOT / ('ops/schemas/' + name + '.json')).read_text()))

    def test_all_roles_accept_only_their_semantic_payload(self):
        for role, payload in self.payloads.items():
            with self.subTest(role=role):
                self.validator(role).validate(payload)

    def test_agent_metadata_and_test_claims_are_not_silently_removed(self):
        for role, payload in self.payloads.items():
            for key, value in {'tests': ['fake PASS'], 'executed_tests': [], 'session_id': 'invented',
                               'baseline_commit': 'invented', 'status': 'PASS', 'mandate_hash': 'invented'}.items():
                bad = dict(payload, **{key: value})
                with self.subTest(role=role, key=key), self.assertRaises(jsonschema.ValidationError):
                    self.validator(role).validate(bad)
                self.assertIn(key, bad)

    def test_missing_and_mistyped_semantic_fields_are_rejected(self):
        for role, payload in self.payloads.items():
            bad = copy.deepcopy(payload)
            bad.pop(next(iter(bad)))
            with self.subTest(role=role), self.assertRaises(jsonschema.ValidationError):
                self.validator(role).validate(bad)
        with self.assertRaises(jsonschema.ValidationError):
            self.validator('review-role').validate({'recommendation': 'PASS', 'criteria': [], 'findings': []})

    def test_legacy_review_is_incompatible_and_kept_intact(self):
        legacy = {'verdict': 'PASS', 'criteria': [], 'findings': [], 'tests': ['Text comparison']}
        original = json.dumps(legacy)
        with self.assertRaises(jsonschema.ValidationError):
            self.validator('review-role').validate(legacy)
        self.assertEqual(original, json.dumps(legacy))

    def test_semantic_review_cannot_promote_missing_criteria_or_invented_quotes(self):
        data = copy.deepcopy(self.payloads['review-role'])
        self.assertTrue(runner.review_accepts(data, [{'id': 'C1'}], 'Synthetic artifact'))
        data['criteria'][0]['quote'] = 'Not present'
        with self.assertRaises(GateError):
            runner.review_accepts(data, [{'id': 'C1'}], 'Synthetic artifact')
        data = copy.deepcopy(self.payloads['review-role'])
        with self.assertRaises(GateError):
            runner.review_accepts(data, [{'id': 'C1'}, {'id': 'C2'}], 'Synthetic artifact')
        data['criteria'][0]['pass'] = False
        data['recommendation'] = 'REJECT'
        self.assertFalse(runner.review_accepts(data, [{'id': 'C1'}], 'Synthetic artifact'))


if __name__ == '__main__':
    unittest.main()
