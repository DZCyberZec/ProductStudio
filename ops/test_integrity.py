"""The integrity report notices a changed method or a changed shared core. Reads files only; no model, no network."""
import json
import unittest
from pathlib import Path
from unittest.mock import patch

import integrity

ROOT = Path(__file__).resolve().parents[1]


class Integrity(unittest.TestCase):
    def test_the_tree_matches_the_recorded_hashes(self):
        self.assertEqual(integrity.report(), {'methods_ok': True, 'core_ok': True, 'changed': []})

    def test_a_changed_method_is_reported(self):
        real = integrity.sha
        with patch.object(integrity, 'sha', lambda p: 'x' if str(p).endswith('methods/strategy.md') else real(p)):
            report = integrity.report()
        self.assertEqual((report['methods_ok'], report['core_ok']), (False, True))
        self.assertEqual(report['changed'], ['method: skills/productlab/methods/strategy.md'])

    def test_a_changed_core_file_or_review_function_is_reported(self):
        real = integrity.sha
        with patch.object(integrity, 'sha', lambda p: 'x' if str(p).endswith('ops/bridge.py') else real(p)), \
                patch.object(integrity, 'review_accepts_sha', return_value='y'):
            report = integrity.report()
        self.assertEqual((report['methods_ok'], report['core_ok']), (True, False))
        self.assertEqual(report['changed'], ['core: ops/bridge.py', 'core: runner.review_accepts'])

    def test_unreadable_data_is_not_reported_as_fine(self):
        with patch.object(integrity, 'DATA', ROOT / 'ops/no-such-file.json'):
            report = integrity.report()
        self.assertEqual((report['methods_ok'], report['core_ok']), (False, False))

    def test_valid_json_with_the_wrong_shape_does_not_crash_the_report(self):
        for shape in ({}, [], {'methods': [], 'core': {}, 'review_accepts_sha256': 'x'}):
            with self.subTest(shape=shape), patch.object(integrity.json, 'loads', return_value=shape):
                report = integrity.report()
            self.assertEqual((report['methods_ok'], report['core_ok']), (False, False))

    def test_a_method_added_or_removed_is_reported(self):
        names = integrity.methods()
        with patch.object(integrity, 'methods', return_value=names + ['skills/productlab/methods/new.md']), \
                patch.object(integrity, 'sha', lambda p: 'x'):
            self.assertIn('method: skills/productlab/methods/new.md', integrity.report()['changed'])
        with patch.object(integrity, 'methods', return_value=names[1:]):
            self.assertIn('method: ' + names[0], integrity.report()['changed'])

    def test_every_method_file_is_recorded(self):
        recorded = json.loads(integrity.DATA.read_text())['methods']
        self.assertEqual(sorted(recorded), integrity.methods())
        self.assertEqual(len(recorded), 6)

    def test_productlab_and_productdev_pin_the_same_core_bytes(self):
        dev = json.loads((ROOT / 'dev/pin.json').read_text())['files']
        lab = json.loads((ROOT / 'ops/installation.json').read_text())['manifest']
        shared = [n for n in dev if n.startswith('ops/') and n in lab]
        self.assertGreaterEqual(len(shared), 4)  # bridge, gates, runner, agent-instructions at least
        for name in shared:
            self.assertEqual(dev[name], lab[name], name)
            self.assertEqual(dev[name], integrity.sha(ROOT / name), name)


if __name__ == '__main__':
    unittest.main()
