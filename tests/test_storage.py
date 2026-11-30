"""Fixtures são sintéticas e ficam apenas em banco temporário de teste."""
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from test_core import valid_offer
from monitor.core import assess_alert, evaluate_offer
from monitor.storage import connect, save_offer, previous_offer, record_run, export_state
from monitor.app import main


class HistoryTests(unittest.TestCase):
    def test_deduplication_and_comparable_baseline(self):
        with tempfile.TemporaryDirectory() as folder:
            with connect(Path(folder) / 'test.db') as db:
                raw = valid_offer()
                result = evaluate_offer(raw)
                self.assertTrue(save_offer(db, raw, result, assess_alert(raw)))
                self.assertFalse(save_offer(db, raw, result, assess_alert(raw)))
                newer = deepcopy(raw)
                newer['observed_at'] = '2026-11-30T16:01:00-03:00'
                self.assertFalse(save_offer(db, newer, result, assess_alert(newer)))
                self.assertEqual(db.execute('SELECT COUNT(*) FROM observations').fetchone()[0], 2)
                self.assertEqual(db.execute('SELECT COUNT(*) FROM alerts').fetchone()[0], 1)
                self.assertEqual(previous_offer(db, result)['observed_at'], newer['observed_at'])

    def test_empty_inventory_is_not_success_and_survives_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'test.db'
            with connect(path) as db:
                record_run(db, 'outside_window', 'Datas fora da janela; nenhuma cotação obtida.')
            with connect(path) as db:
                state = export_state(db, {})
                self.assertEqual(state['offers'], [])
                self.assertEqual(state['alerts'], [])
                self.assertIn('inventário', state['monitor_status'])

    def test_cli_ingest_and_dashboard_use_only_temporary_fixture(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            input_file = base / 'synthetic-test-input.json'
            input_file.write_text(json.dumps([valid_offer()]), encoding='utf-8')
            main(['--db', str(base/'test.db'), '--output', str(base/'output'), 'ingest', str(input_file)])
            state = json.loads((base/'output/state.json').read_text(encoding='utf-8'))
            self.assertEqual(len(state['offers']), 1)
            self.assertEqual(len(state['alerts']), 1)
            self.assertIn('7200', json.dumps(state))
            html = (base/'output/painel-passagens.html').read_text(encoding='utf-8')
            self.assertIn('7.200,00', html)
            self.assertNotIn('<script', html)
