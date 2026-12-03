"""Derived hashes (acquisition lock, ProductLab pin manifest, ProductDev pin, methods) are current. Reads files only."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class Pins(unittest.TestCase):
    def test_no_derived_hash_is_stale(self):
        done = subprocess.run([sys.executable, str(ROOT / 'scripts/regen_pins.py'), '--check'], capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stdout.strip()), (0, 'all derived hashes are current'), done.stdout + done.stderr)

    def test_a_changed_shared_core_is_refused_unless_accepted_on_purpose(self):
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / 'repo'
            shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns('.git', '__pycache__'))
            with open(copy / 'ops/timeouts.json', 'a') as handle:
                handle.write('\n')  # a shared core file, harmless change
            run = lambda *a: subprocess.run([sys.executable, str(copy / 'scripts/regen_pins.py'), *a], capture_output=True, text=True)
            refused = run()
            self.assertEqual(refused.returncode, 2, refused.stdout)
            self.assertIn('core: ops/timeouts.json', refused.stdout)
            self.assertEqual(run('--check').returncode, 2)
            self.assertEqual(run('--accept-core-change').returncode, 0)
            self.assertEqual(run('--check').stdout.strip(), 'all derived hashes are current')


if __name__ == '__main__':
    unittest.main()
