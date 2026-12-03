"""Universal documents stay universal, and the skill never falls back to another engine. Reads files only."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROJECTS = re.compile(r'project-alpha|project-beta', re.I)
UNIVERSAL = ('tests/governance/AGENTS.md', 'tests/governance/CLAUDE.md', 'tests/governance/studio/OWNER.md',
             'tests/governance/studio/STRATEGY.md', 'skills/productlab/SKILL.md', 'skills/productlab/operations.md')


METODI = ('strategy', 'market-intelligence', 'marketing-sales', 'finance', 'channels', 'customer-behavior')


class Docs(unittest.TestCase):
    def test_instruction_documents_name_no_pilot_project(self):
        for name in UNIVERSAL:
            self.assertIsNone(PROJECTS.search((ROOT / name).read_text()), name)

    def test_method_documents_are_generic_and_indexed_by_the_skill(self):
        skill = (ROOT / 'skills/productlab/SKILL.md').read_text()
        folder = ROOT / 'skills/productlab/methods'
        self.assertEqual(sorted(p.stem for p in folder.glob('*.md')), sorted(METODI))  # no unlisted method file
        for name in METODI:
            text = (folder / (name + '.md')).read_text()
            self.assertIsNone(PROJECTS.search(text), name)
            self.assertIsNone(re.search(r'/Us' r'ers/|/home/|/opt/|~/', text, re.I), name)  # no personal path or client
            self.assertRegex(skill, rf'\|[^\n]*\|\s*`methods/{name}\.md`\s*\|', name)  # a row of the index table
            self.assertEqual(len([l for l in text.splitlines() if l.startswith('## ')]) >= 5, True, name)  # real sections
            self.assertGreater(len(re.sub(r'\s+', ' ', text)), 3500, name)  # not a list of terms

    def test_skill_has_no_default_engine_and_uses_the_project_workspace_terminal(self):
        skill = (ROOT / 'skills/productlab/operations.md').read_text()
        self.assertNotIn(':-', (ROOT / 'skills/productlab/SKILL.md').read_text())  # no ${PRODUCTLAB_HOME:-default}
        self.assertNotIn(':-', skill.split('## 0.')[0])
        self.assertNotIn('path:$ENGINE', skill)
        self.assertIn('path:$PWD', skill)
        self.assertIn('relative to the engine root', skill)

    def test_skill_names_the_context_to_read_and_the_non_normative_sources(self):
        skill = (ROOT / 'skills/productlab/SKILL.md').read_text() + (ROOT / 'skills/productlab/operations.md').read_text()
        for needle in ('studio/STRATEGY.md', 'PRODUCTSTUDIO_NOTES_DIR', '`memory-export/`', 'never normative', 'not a confirmation'):
            self.assertIn(needle, skill)

    def test_bridge_keeps_project_docs_out_of_agent_context(self):
        source = (ROOT / 'ops/bridge.py').read_text()
        self.assertIn("'project_doc_max_bytes=0'", source)
        self.assertIn("'--setting-sources', ''", source)


if __name__ == '__main__':
    unittest.main()
