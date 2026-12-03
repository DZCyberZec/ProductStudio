"""Derived hashes (acquisition lock, ProductLab pin manifest, ProductDev pin, methods) are current. Reads files only."""
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class Pins(unittest.TestCase):
    def test_no_derived_hash_is_stale(self):
        done = subprocess.run([sys.executable, str(ROOT / 'scripts/regen_pins.py'), '--check'], capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stdout.strip()), (0, 'all derived hashes are current'), done.stdout + done.stderr)


if __name__ == '__main__':
    unittest.main()
