"""The evaluation material is complete and says what it is: prepared, not run, no thresholds. Reads files only."""
import re
import unittest
from pathlib import Path

DOCS = Path(__file__).resolve().parents[1] / 'docs/evaluation'


class Evaluation(unittest.TestCase):
    def test_rubric_has_seven_criteria_and_no_numeric_threshold(self):
        text = (DOCS / 'RUBRIC.md').read_text()
        self.assertEqual(len(re.findall(r'^\*\*\d\. ', text, re.M)), 7)
        self.assertIn('never** evidence of quality', text)
        self.assertRegex(text, r'no\s+threshold')

    def test_three_briefs_and_a_plan_that_was_not_executed(self):
        self.assertEqual(len(re.findall(r'^## Brief \d', (DOCS / 'BRIEFS.md').read_text(), re.M)), 3)
        plan = (DOCS / 'LIVE_PLAN.md').read_text()
        self.assertIn('not executed, not approved', plan)
        self.assertIn('Spend: 0', plan)


if __name__ == '__main__':
    unittest.main()
