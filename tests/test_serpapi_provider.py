"""Contract and quota tests; fixtures are synthetic, not observed fares."""
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from monitor.serpapi_provider import collect_candidates


SEARCH = {"origin": "GRU", "destination": "NRT", "departure_date": "2027-11-22",
          "return_date": "2027-12-14", "adults": 2, "cabin": "economy", "currency": "BRL"}
NOW = datetime(2026, 11, 30, 20, tzinfo=timezone.utc)


def segment(origin, destination, day):
    return {"departure_airport": {"id": origin, "time": day + " 12:00"},
            "arrival_airport": {"id": destination, "time": day + " 18:00"},
            "airline": "Synthetic Fixture", "travel_class": "Economy", "flight_number": "ZZ 1"}


def response(inbound=False):
    row = {"price": 7000, "flights": [segment("NRT" if inbound else "GRU",
           "GRU" if inbound else "NRT", "2027-12-14" if inbound else "2027-11-22")]}
    if not inbound:
        row["departure_token"] = "fixture-token"
    return {"search_metadata": {"status": "Success", "google_flights_url": "https://www.google.com/travel/flights?fixture=1"},
            "best_flights": [row]}


class ProviderTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "quota.json"
        self.calls = []

    def requester(self, params):
        self.calls.append(dict(params))
        return response("departure_token" in params)

    def collect(self, **kwargs):
        options = dict(api_key="test-private-key", price_basis="total", requester=self.requester, now=NOW)
        options.update(kwargs)
        return collect_candidates(options.pop("searches", [SEARCH]), self.path, **options)

    def test_disabled_without_key_and_without_price_basis_does_not_request(self):
        self.assertEqual(self.collect(api_key="")["status"], "disabled")
        self.assertEqual(self.collect(price_basis="")["status"], "configuration_required")
        self.assertFalse(self.calls)
        self.assertFalse(self.path.exists())

    def test_return_is_requested_and_candidates_never_become_verified_offers(self):
        result = self.collect()
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.calls[1]["departure_token"], "fixture-token")
        self.assertEqual(self.calls[1]["adults"], 2)
        self.assertEqual(self.calls[1]["return_date"], SEARCH["return_date"])
        self.assertEqual(result["offers"], [])
        self.assertEqual(len(result["candidates"]), 1)
        candidate = result["candidates"][0]
        self.assertFalse(candidate["verified"])
        self.assertEqual(candidate["candidate_total_price"], "7000")
        self.assertEqual(candidate["return"][0]["origin"], "NRT")
        self.assertNotIn("test-private-key", json.dumps(result))
        self.assertNotIn("test-private-key", self.path.read_text())

    def test_per_person_basis_is_explicit_not_assumed(self):
        result = self.collect(price_basis="per_person")
        self.assertEqual(result["candidates"][0]["candidate_total_price"], "14000")

    def test_missing_return_token_never_creates_candidate(self):
        payload = response()
        del payload["best_flights"][0]["departure_token"]
        result = self.collect(requester=lambda params: payload)
        self.assertEqual(result["requests_used"], 1)
        self.assertEqual(result["candidates"], [])
        self.assertEqual(result["offers"], [])

    def test_failures_are_reserved_before_network_and_secrets_are_redacted(self):
        def failing(params):
            saved = json.loads(self.path.read_text())
            self.assertEqual(saved["used"], 1)
            raise RuntimeError("https://serpapi.com/?api_key=test-private-key")
        result = self.collect(requester=failing)
        self.assertEqual(result["status"], "source_error")
        self.assertEqual(result["budget_used_today"], 1)
        self.assertNotIn("test-private-key", json.dumps(result))

    def test_utc_daily_budget_is_persistent_and_capped_at_eight(self):
        searches = [{**SEARCH, "destination": code} for code in ("NRT", "HND", "KIX", "ITM", "UKB")]
        result = self.collect(searches=searches)
        self.assertEqual(result["requests_used"], 8)
        self.assertEqual(len(self.calls), 8)
        self.assertEqual(self.collect(searches=searches)["status"], "quota_exhausted")
        self.assertEqual(len(self.calls), 8)
        self.assertEqual(self.collect(daily_budget=9)["status"], "configuration_required")

    def test_rotation_resumes_next_search_and_resets_only_usage_next_day(self):
        searches = [SEARCH, {**SEARCH, "destination": "HND"}]
        self.collect(searches=searches, daily_budget=2)
        next_day = NOW.replace(day=1, month=12)
        self.collect(searches=searches, daily_budget=2, now=next_day)
        self.assertEqual(self.calls[2]["arrival_id"], "HND")
        self.assertEqual(json.loads(self.path.read_text())["used"], 2)

    def test_corrupt_state_does_not_reset_quota_or_call_source(self):
        self.path.write_text('{"used": "eight"}', encoding="utf-8")
        result = self.collect()
        self.assertEqual(result["status"], "source_error")
        self.assertFalse(self.calls)

    def test_empty_response_is_no_verified_offers_not_no_flights(self):
        result = self.collect(requester=lambda params: {"search_metadata": {"status": "Success"}, "best_flights": []})
        self.assertEqual(result["status"], "no_verified_offers")
        self.assertEqual(result["candidates"], [])

    def test_return_invalid_price_and_malformed_segments_are_not_candidates(self):
        for price in (None, True, -1, "NaN", "Infinity"):
            def malformed(params):
                payload = response("departure_token" in params)
                if "departure_token" in params:
                    payload["best_flights"][0]["price"] = price
                return payload
            with self.subTest(price=price):
                self.path.unlink(missing_ok=True)
                self.assertEqual(self.collect(requester=malformed)["candidates"], [])

    def test_api_error_or_processing_does_not_claim_success(self):
        for payload in ({"error": "invalid key test-private-key"}, {"search_metadata": {"status": "Processing"}}):
            self.path.unlink(missing_ok=True)
            result = self.collect(requester=lambda params: deepcopy(payload))
            self.assertEqual(result["status"], "source_error")
            self.assertNotIn("test-private-key", json.dumps(result))

    def test_wrong_search_configuration_prevents_all_requests(self):
        result = self.collect(searches=[{**SEARCH, "adults": 1}])
        self.assertEqual(result["status"], "source_error")
        self.assertFalse(self.calls)


if __name__ == "__main__":
    unittest.main()
