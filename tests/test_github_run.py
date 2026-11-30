from datetime import date, timedelta
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from monitor.core import DEFAULT_CONFIG
from monitor.github_run import booking_windows, run_monitor


class GithubRunTests(unittest.TestCase):
    def run_in_temp(self, **kwargs):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        result = run_monitor(DEFAULT_CONFIG, root / "data/history.sqlite3",
                             root / "data/state.json", root / "output", **kwargs)
        state = json.loads((root / "data/state.json").read_text(encoding="utf-8"))
        self.assertTrue((root / "output/index.html").exists())
        self.assertTrue((root / "output/painel-passagens.html").exists())
        self.assertEqual(state, json.loads((root / "output/state.json").read_text(encoding="utf-8")))
        return result, state

    def test_full_return_window_not_departure_only(self):
        windows = booking_windows(DEFAULT_CONFIG, date(2026, 11, 30))
        self.assertEqual(len(windows), 9)
        self.assertFalse(any(window["within_window"] for window in windows))
        qatar = next(window for window in windows if window["airline"] == "Qatar Airways" and window["departure_date"] == "2027-11-22")
        self.assertEqual(qatar["return_date"], "2027-12-14")
        self.assertEqual(qatar["earliest_round_trip_search"], "2026-12-19")
        self.assertEqual(qatar["days_until_window"], 19)

    def test_exact_window_boundary(self):
        for airline, horizon in (("British Airways", 355), ("Qatar Airways", 360), ("Emirates", 328)):
            opening = date(2027, 12, 14) - timedelta(days=horizon)
            before = booking_windows(DEFAULT_CONFIG, opening - timedelta(days=1))
            on_date = booking_windows(DEFAULT_CONFIG, opening)
            chosen = lambda windows: next(w for w in windows if w["airline"] == airline and w["departure_date"] == "2027-11-22")
            self.assertFalse(chosen(before)["within_window"])
            self.assertTrue(chosen(on_date)["within_window"])

    def test_outside_window_does_not_call_provider_or_invent_fares(self):
        def must_not_run(*args):
            self.fail("Provider called before full ticket booking window")
        result, state = self.run_in_temp(today=date(2026, 11, 30), provider=must_not_run)
        self.assertEqual(result["exit_code"], 0)
        self.assertEqual(state["execution"]["status"], "outside_window")
        self.assertEqual(state["offers"], [])
        self.assertEqual(state["alerts"], [])

    def test_missing_provider_fails_after_saving_dashboard_and_state(self):
        result, state = self.run_in_temp(today=date(2026, 12, 19))
        self.assertEqual(result["exit_code"], 2)
        self.assertEqual(state["runs"][0]["status"], "source_error")
        self.assertFalse(state["collector_configured"])

    def test_completed_empty_query_is_not_source_failure(self):
        result, state = self.run_in_temp(today=date(2026, 12, 19), provider=lambda config, searches: [])
        self.assertEqual(result["status"], "no_verified_offers")
        self.assertEqual(result["exit_code"], 0)
        self.assertEqual(state["offers"], [])

    def test_provider_failure_does_not_publish_secrets(self):
        def failed_provider(*args):
            raise RuntimeError("https://service.invalid/?api_key=VERY_SECRET")
        result, state = self.run_in_temp(today=date(2026, 12, 19), provider=failed_provider)
        self.assertEqual(result["exit_code"], 2)
        self.assertNotIn("VERY_SECRET", json.dumps(state))

    def test_malformed_provider_and_incomplete_offers_are_distinguished(self):
        result, state = self.run_in_temp(today=date(2026, 12, 19), provider=lambda *args: {"error": "bad data"})
        self.assertEqual(result["status"], "source_error")
        result, state = self.run_in_temp(today=date(2026, 12, 19), provider=lambda *args: [{"source": "missing all itinerary details"}])
        self.assertEqual(result["status"], "no_verified_offers")
        self.assertFalse(state["offers"][0]["assessment"]["eligible"])
        self.assertEqual(state["alerts"], [])

    def test_github_metadata_links_current_execution(self):
        with patch.dict("os.environ", {"GITHUB_REPOSITORY": "owner/repo", "GITHUB_RUN_ID": "123", "GITHUB_SERVER_URL": "https://github.com"}):
            result, state = self.run_in_temp(today=date(2026, 11, 30))
        self.assertEqual(state["github"]["run_url"], "https://github.com/owner/repo/actions/runs/123")

    def test_candidates_are_kept_separate_and_us_connections_are_filtered(self):
        payload = {'status': 'candidates_need_review', 'offers': [], 'requests_used': 2,
                   'summary': 'Dois candidatos sem verificação.', 'candidates': [
                       {'source': 'Teste sintético', 'outbound': [{'origin': 'GRU', 'destination': 'HND'}], 'return': []},
                       {'source': 'Teste sintético', 'outbound': [], 'return': [{'origin': 'HND', 'destination': 'LAX'}]}]}
        seen = []
        def provider(config, searches):
            seen.extend(searches)
            return payload
        result, state = self.run_in_temp(today=date(2026, 12, 19), provider=provider)
        self.assertEqual(result['status'], 'no_verified_offers')
        self.assertEqual(len(state['candidates']), 1)
        self.assertEqual(state['offers'], [])
        self.assertEqual(state['alerts'], [])
        self.assertEqual({search['departure_date'] for search in seen}, {'2027-11-22'})


if __name__ == "__main__":
    unittest.main()
