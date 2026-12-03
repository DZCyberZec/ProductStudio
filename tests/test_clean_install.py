"""A copy of the tree in a temporary folder, with a temporary HOME, installs, reports its status and names no real home folder
in what it prints. No model call, no network."""
import json
import os
import pwd
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IGNORE = shutil.ignore_patterns('.git', '__pycache__', '*.pyc', '.DS_Store')


class CleanInstall(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.repo, self.skills, self.home = self.tmp / 'repo', self.tmp / 'skills', self.tmp / 'home'
        self.home.mkdir()
        for name in ('ops', 'dev', 'skills', 'scripts'):
            shutil.copytree(ROOT / name, self.repo / name, ignore=IGNORE)
        self.env = {'PATH': os.environ['PATH'], 'HOME': str(self.home), 'PRODUCTSTUDIO_HOME': str(self.repo),
                    'PYTHONDONTWRITEBYTECODE': '1'}

    def run_cmd(self, *args):
        return subprocess.run(list(args), cwd=self.repo, env=self.env, capture_output=True, text=True, timeout=120)

    def test_install_status_and_uninstall_without_the_owners_paths(self):
        done = self.run_cmd('sh', 'scripts/install.sh', '--skills-dir', str(self.skills))
        self.assertEqual(done.returncode, 0, done.stderr)
        methods = sorted(p.name for p in (self.skills / 'productlab/methods').glob('*.md'))  # through the symlink
        self.assertEqual(methods, ['channels.md', 'customer-behavior.md', 'finance.md', 'market-intelligence.md', 'marketing-sales.md', 'strategy.md'])
        lab = self.run_cmd(sys.executable, 'ops/productlab.py', 'doctor')
        self.assertEqual(lab.returncode, 0, lab.stderr)
        status = json.loads(lab.stdout)
        self.assertFalse(status['certified'])  # a fresh copy is never certified
        self.assertEqual(status['integrity'], {'methods_ok': True, 'core_ok': True, 'changed': []})
        dev = self.run_cmd(sys.executable, 'dev/productdev.py', 'doctor')
        self.assertEqual(dev.returncode, 0, dev.stderr)
        self.assertTrue(json.loads(dev.stdout)['pin_ok'])
        real_home = pwd.getpwuid(os.getuid()).pw_dir  # not Path.home(): that would follow a HOME set by the caller
        self.assertNotEqual(real_home, str(self.home))
        for output in (lab, dev, done):
            self.assertNotIn(real_home, output.stdout + output.stderr)
        self.assertEqual(self.run_cmd('sh', 'scripts/uninstall.sh').returncode, 0)
        self.assertEqual(list(self.skills.iterdir()), [])


if __name__ == '__main__':
    unittest.main()
