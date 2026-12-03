import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

import memory
import profiles

HERE = Path(__file__).resolve().parent
LEGACY = ('INDEX.md', 'ProjectAlpha.md', 'ProjectBeta.md', 'DECISIONS.md')
SPEC = {'name': 'Orto Condiviso', 'request': 'Mappa degli orti urbani ' + 'x' * 500,
        'criteria': ['Orti descritti con prove'], 'brief_text': 'BRIEF'}


class MemoryTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        shutil.copytree(HERE / 'schemas', self.root / 'ops/schemas')
        (self.root / 'studio').mkdir()
        (self.root / 'studio/DECISIONS.md').write_text(
            '# D\n\n## Indice di precedenza\n\n- indice\n\n## Decisioni architetturali, vincolanti\n\n- approvato X\n\n'
            '## Decisioni di singoli progetti\n\n- approvato Y\n\n'
            '## Storico, non più vincolante\n\n### Proposte operative da verificare\n\n- NON approvato\n')
        (self.root / 'memory-export').mkdir()
        for name in LEGACY:
            (self.root / 'memory-export' / name).write_text('LEGACY ' + name)

    def test_english_headings_are_binding_too_and_history_is_not(self):
        (self.root / 'studio/DECISIONS.md').write_text(
            '# D\n\n## Architectural decisions\n\n- approved X\n\n## Single-project decisions\n\n- approved Y\n\n'
            '## History (not binding)\n\n- old Z\n')
        text = memory.approved_decisions(self.root)
        self.assertIn('approved X', text)
        self.assertIn('approved Y', text)
        self.assertNotIn('old Z', text)

    def test_export_uses_real_data_in_alphabetical_order_and_declares_invalid(self):
        profiles.create(self.root, 'zeta-orto', SPEC)
        profiles.create(self.root, 'alfa-orto', SPEC | {'name': 'Primo'})
        bad = self.root / 'projects/rotto'
        bad.mkdir()
        (bad / 'profile.json').write_text('{')
        state = self.root / 'ops/runtime/zeta-orto/run-1'
        state.mkdir(parents=True)
        (state / 'state.json').write_text(json.dumps({
            'engine': 1, 'calls': [], 'status': 'delivered_not_approved', 'project': 'zeta-orto',
            'run_id': 'run-1', 'stop_reason': 'budget finito', 'document': 'projects/zeta-orto/DOC.md'}))
        consult = self.root / 'projects/zeta-orto/consult'
        consult.mkdir()
        (consult / 'consult.json').write_text(json.dumps({'context': 'ctx reale', 'decisions': [
            {'at': '2026-12-01T10:00:00', 'text': 'scelta approvata'}]}))
        paths = memory.export(self.root)
        index = (self.root / 'memory-export/PROGETTI.md').read_text()
        self.assertLess(index.index('alfa-orto'), index.index('zeta-orto'))
        self.assertIn('rotto: INVALIDO', index)
        self.assertIn('approvato X', index)
        self.assertIn('approvato Y', index)
        self.assertNotIn('NON approvato', index)
        self.assertNotIn('indice', index)
        self.assertIn('non governa i gate', index)
        card = (self.root / 'memory-export/progetti/zeta-orto.md').read_text()
        for text in ('Orto Condiviso', 'C1: Orti descritti', 'delivered_not_approved', 'budget finito',
                     'projects/zeta-orto/DOC.md', 'ctx reale', '2026-12-01T10:00:00', 'scelta approvata'):
            self.assertIn(text, card)
        self.assertNotIn('x' * 450, card)
        self.assertEqual(len(paths), 3)

    def test_modular_project_reads_modules_json(self):
        profiles.create(self.root, 'mod', SPEC)
        run = self.root / 'projects/mod/runs/r1'
        run.mkdir(parents=True)
        (run / 'modules.json').write_text(json.dumps({'status': 'stopped', 'run_id': 'r1', 'modules': [
            {'module': 'uno', 'status': 'ok', 'document': 'p/D.md'}]}))
        self.assertEqual(memory.last_run(self.root, 'mod', True)[1], '- modulo uno: ok; documento: p/D.md; motivo: -')

    def test_legacy_files_untouched_and_code_has_no_project_names(self):
        memory.export(self.root)
        for name in LEGACY:
            self.assertEqual((self.root / 'memory-export' / name).read_text(), 'LEGACY ' + name)
        self.assertIsNone(re.search('project-alpha|project-beta', (HERE / 'memory.py').read_text(), re.I))


if __name__ == '__main__':
    unittest.main()
