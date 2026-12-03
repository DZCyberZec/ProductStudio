"""Acceptance scenarios for the strategic coordinator: the documentary part only. Reads files, no model, no network.

A passing test means the instructions and code protections the scenarios rely on are present. It does not mean a model
follows them: every scenario lists what still needs a live check."""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = json.loads((ROOT / 'ops/acceptance_scenarios.json').read_text())
REQUIRED = {'id', 'title', 'situation', 'expected_behavior', 'static_checks', 'deterministic_tests',
            'live_checks'}
TOPICS = ('discussion', 'decision', 'memory', 'workspace', 'historical', 'unapproved', 'incomplete', 'estimates', 'gpt',
          'budget', 'mode', 'unavailable', 'competence', 'generation', 'web', 'delegation', 'engine', 'role')


class Scenarios(unittest.TestCase):
    def test_scenarios_are_complete_and_cover_the_agreed_topics(self):
        scenarios = DATA['scenarios']
        ids = ' '.join(s['id'] for s in scenarios)
        for topic in TOPICS:
            self.assertIn(topic, ids)
        self.assertEqual(len({s['id'] for s in scenarios}), len(scenarios))
        for s in scenarios:
            self.assertTrue(REQUIRED <= set(s), s['id'])
            self.assertTrue(s['expected_behavior'] and (s['static_checks'] or s['deterministic_tests']), s['id'])
            self.assertTrue(s['live_checks'], s['id'] + ': no model behavior can be called verified here')

    def test_live_verification_is_declared_not_done(self):
        self.assertEqual(DATA['live_verification_status'], 'not_run')

    def test_static_checks_match_the_current_documents(self):
        for s in DATA['scenarios']:
            for check in s['static_checks']:
                text = (ROOT / check['file']).read_text()
                self.assertRegex(text, re.compile(check['pattern'], re.S), f"{s['id']}: {check['pattern']}")

    def test_referenced_deterministic_tests_exist(self):
        for s in DATA['scenarios']:
            for ref in s['deterministic_tests']:
                path, name = ref.split('::')
                klass, method = name.split('.')
                block = re.search(rf'^class {klass}\b.*?(?=^class |\Z)', (ROOT / path).read_text(), re.S | re.M)
                self.assertIsNotNone(block, ref)
                self.assertRegex(block.group(0), rf'def {method}\b', ref)  # the method must live in that class

    def test_scenarios_stay_generic(self):
        text = (ROOT / 'ops/acceptance_scenarios.json').read_text().lower()
        for word in ('project-alpha', 'project-beta'):
            self.assertNotIn(word, text)


if __name__ == '__main__':
    unittest.main()
