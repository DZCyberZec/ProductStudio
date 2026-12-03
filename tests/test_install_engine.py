"""The isolated installer: a pinned, working, uncertified copy; a test skill under another name; refusals. No model call, no network."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GIT = ['git', '-c', 'user.name=t', '-c', 'user.email=t@localhost.invalid', '-c', 'commit.gpgsign=false']


class Installer(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.source = self.tmp / 'source'
        for name in ('ops', 'dev', 'skills', 'scripts', 'templates'):
            shutil.copytree(ROOT / name, self.source / name, ignore=shutil.ignore_patterns('__pycache__', '.DS_Store'))
        shutil.copy(ROOT / '.gitignore', self.source / '.gitignore')
        for args in (['init', '-q'], ['add', '-A'], ['commit', '-q', '-m', 'source']):
            subprocess.run([*GIT, *args], cwd=self.source, check=True, capture_output=True)
        self.env = {'PATH': os.environ['PATH'], 'HOME': str(self.tmp / 'home'), 'PYTHONDONTWRITEBYTECODE': '1'}
        (self.tmp / 'home').mkdir()

    def run_installer(self, *extra):
        return subprocess.run([sys.executable, str(self.source / 'scripts/install_engine.py'), '--source', str(self.source),
                               '--home', str(self.tmp / 'engine'), *extra], env=self.env, capture_output=True, text=True, timeout=300)

    def test_install_pins_and_stays_uncertified(self):
        done = self.run_installer('--workspace', str(self.tmp / 'ws'))
        self.assertEqual(done.returncode, 0, done.stderr)
        report = json.loads(done.stdout)
        self.assertEqual((report['pin_ok'], report['certified']), (True, False))
        self.assertEqual(report['integrity'], {'methods_ok': True, 'core_ok': True, 'changed': []})
        engine = self.tmp / 'engine'
        for name in ('AGENTS.md', 'CLAUDE.md', 'INSTALL.md', 'studio/policy.json', 'studio/DECISIONS.md', 'projects/project-alpha/BRIEF.md'):
            self.assertTrue((engine / name).is_file(), name)
        self.assertFalse((engine / 'README.md').exists())  # the templates' own README is not copied
        self.assertEqual(subprocess.run(['git', 'status', '--porcelain'], cwd=engine, capture_output=True, text=True).stdout, '')
        self.assertEqual(subprocess.run([sys.executable, str(engine / 'scripts/regen_pins.py'), '--check'], capture_output=True, text=True).stdout.strip(),
                         'all derived hashes are current')  # also with governance files in the manifest
        self.assertEqual(subprocess.run(['git', 'status', '--porcelain'], cwd=self.source, capture_output=True, text=True).stdout, '')  # the source is untouched

    def test_a_changed_governance_file_breaks_the_pin(self):
        self.assertEqual(self.run_installer().returncode, 0)
        with open(self.tmp / 'engine/AGENTS.md', 'a') as handle:
            handle.write('\nedited\n')
        env = {**self.env, 'ORCA_TERMINAL_HANDLE': 'x', 'PRODUCTSTUDIO_HOME': str(self.tmp / 'engine')}
        status = json.loads(subprocess.run([sys.executable, str(self.tmp / 'engine/ops/productlab.py'), 'doctor'], env=env,
                                           capture_output=True, text=True).stdout)
        self.assertFalse(status['pin_ok'])

    def test_workspace_skill_has_another_name_and_the_engine_path(self):
        self.assertEqual(self.run_installer('--workspace', str(self.tmp / 'ws')).returncode, 0)
        skill = (self.tmp / 'ws/.claude/skills/productlab-next/SKILL.md').read_text()
        original = (self.tmp / 'engine/skills/productlab/SKILL.md').read_text()
        self.assertIn('name: productlab-next', skill)
        self.assertNotIn('name: productlab\n', skill)
        self.assertIn('Use only when the user types /productlab-next', skill)
        self.assertEqual(skill.split('## Priorities', 1)[1], original.split('## Priorities', 1)[1])  # the body is the same
        settings = json.loads((self.tmp / 'ws/.claude/settings.json').read_text())
        self.assertEqual(settings['env']['PRODUCTSTUDIO_HOME'], str(self.tmp / 'engine'))
        self.assertIn('earlier discussions', (self.tmp / 'ws/CLAUDE.md').read_text())
        self.assertTrue((self.tmp / 'ws/.git').is_dir())

    def test_refuses_an_existing_home_and_a_dirty_source(self):
        self.assertEqual(self.run_installer().returncode, 0)
        again = self.run_installer()
        self.assertNotEqual(again.returncode, 0)
        self.assertIn('refusing to overwrite', again.stderr)
        shutil.rmtree(self.tmp / 'engine')
        (self.source / 'ops/dirty.txt').write_text('x')
        dirty = self.run_installer()
        self.assertNotEqual(dirty.returncode, 0)
        self.assertIn('uncommitted changes', dirty.stderr)
        self.assertFalse((self.tmp / 'engine').exists())


if __name__ == '__main__':
    unittest.main()
