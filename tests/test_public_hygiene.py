"""Deterministic hygiene checks for the public tree. Reads files only; no network, no models."""
import hashlib
import os
import re
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {'.git', '__pycache__', '.pytest_cache', '.mypy_cache', '.venv', 'node_modules'}
# SHA-256 of private words (lowercase, whole tokens). Hashes, so this public file does not spell the words out.
FORBIDDEN_HASHES = {
    '21166ff276a7f262e4b3be15ec4e568586be219be6469014c775b72ab7635210',
    '33d7daeae6a0d305683fc44485c8c7aa059412891952e9e97dcbef1b82c13b70',
    '358ce57fb29ed2ec6c4194504596337f0610c746632daa601e1a1a7a6ea1276e',
    '49a6dc213f04ee8f995cce941959482056efdbecf9baa2e59f2f4202e9b50c7c',
    '4b25cd4f903e1ba3e0b041437ae28fe9667856e3ee4c4ebea4316e663001a331',
    '8361749e1c5c2f13a06d3825b6bc9364623ce85f242fd6fe220bf0456dcfad4b',
    '8f3a37b987bc3c88ab5828b867e505de893cfc73aed364f78428087c49563947',
    '9b6dea09c57eea8cd3b1f0e5300f68898c556006c8f703343a6c3275b0c0019a',
    'bf62550a0a7420a5360b3d7c22fc665861ed5e5c0420c6fa1785153536bd88b7',
    'c004cc02a4c58c7b755e25fef6ea8c70e2870094badb370efe9423577f826eab',
    'c01a01b6a46ff2279a4549656dd99cc69398fff4b87bb78e8cd1db509f1d8123',
}
FORBIDDEN_LITERALS = ['/Us' + 'ers/']  # a generic personal path prefix
LIMIT = 1_000_000


def files():
    for base, dirs, names in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in names:
            yield Path(base) / name


class Hygiene(unittest.TestCase):
    def test_no_private_paths_or_names(self):
        hits = []
        for path in files():
            if path.name == '.install-manifest' or path.is_symlink():
                continue
            try:
                text = path.read_text().lower()
            except UnicodeDecodeError:
                continue  # binary: covered by the size check only
            tokens = set(re.findall(r'[a-z0-9]+', text))
            found = {hashlib.sha256(t.encode()).hexdigest() for t in tokens} & FORBIDDEN_HASHES
            hits += [f'{path.relative_to(ROOT)}: private word (hash {x[:8]})' for x in sorted(found)]
            hits += [f'{path.relative_to(ROOT)}: {lit}' for lit in FORBIDDEN_LITERALS if lit.lower() in text]
        self.assertEqual(hits, [])

    def test_no_symlinks(self):
        self.assertEqual([str(p) for p in files() if p.is_symlink()], [])

    def test_no_large_files(self):
        self.assertEqual([str(p) for p in files() if p.stat().st_size > LIMIT], [])

    def test_skill_frontmatter(self):
        for name in ('productlab', 'productdev'):
            path = ROOT / 'skills' / name / 'SKILL.md'
            lines = path.read_text().split('\n')
            self.assertEqual(lines[0], '---', name)
            end = lines.index('---', 1)
            head = '\n'.join(lines[1:end])
            self.assertIn(f'name: {name}', head)
            self.assertRegex(head, r'description: >-\n  \S')
            self.assertIn('PRODUCTSTUDIO_HOME', path.read_text())

    def test_install_scripts_present_and_valid(self):
        for name in ('install.sh', 'uninstall.sh'):
            path = ROOT / 'scripts' / name
            self.assertTrue(os.access(path, os.X_OK), name)
            subprocess.run(['sh', '-n', str(path)], check=True)
        self.assertTrue((ROOT / 'scripts/check.py').is_file())

    def test_install_and_uninstall_in_a_temporary_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo, skills = Path(tmp) / 'repo', Path(tmp) / 'skills'
            shutil.copytree(ROOT / 'skills', repo / 'skills')
            shutil.copytree(ROOT / 'scripts', repo / 'scripts')

            def sh(script, *args):
                return subprocess.run(['sh', str(repo / 'scripts' / script), *args], capture_output=True, text=True,
                                      env={'PATH': os.environ['PATH'], 'HOME': tmp})
            self.assertEqual(sh('install.sh', '--dry-run', '--skills-dir', str(skills)).returncode, 0)
            self.assertFalse(skills.exists())
            self.assertEqual(sh('install.sh', '--skills-dir', str(skills)).returncode, 0)
            self.assertTrue((skills / 'productdev').is_symlink() and (skills / 'productlab').is_symlink())
            again = sh('install.sh', '--skills-dir', str(skills))
            self.assertEqual(again.returncode, 1)
            self.assertIn('refusing to overwrite', again.stderr)
            (skills / 'other').mkdir()
            self.assertEqual(sh('uninstall.sh', '--dry-run').returncode, 0)
            self.assertTrue((skills / 'productdev').is_symlink())
            self.assertEqual(sh('uninstall.sh').returncode, 0)
            self.assertEqual([p.name for p in skills.iterdir()], ['other'])


if __name__ == '__main__':
    unittest.main()
