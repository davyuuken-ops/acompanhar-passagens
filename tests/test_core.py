from copy import deepcopy
from datetime import datetime, timedelta, timezone
import unittest

from monitor.core import assess_alert, evaluate_offer, generate_searches


def valid_offer():
    return {
        "id": "test-fixture-not-real-fare", "source": "Teste sintético",
        "url": "https://example.com/synthetic", "observed_at": "2026-11-30T16:00:00-03:00",
        "currency": "BRL", "total_price": 14400, "adults": 2,
        "cabin": "economy", "taxes_included": True,
        "baggage_summary": "1 mala despachada de 23 kg por adulto",
        "outbound": [{"origin": "GRU", "destination": "HND", "origin_country": "BR", "destination_country": "JP", "departure": "2027-11-22T10:00:00-03:00", "arrival": "2027-11-23T16:00:00+09:00", "carrier": "XX"}],
        "return": [{"origin": "HND", "destination": "GRU", "origin_country": "JP", "destination_country": "BR", "departure": "2027-12-14T10:00:00+09:00", "arrival": "2027-12-14T22:00:00-03:00", "carrier": "XX"}],
    }


class CoreTests(unittest.TestCase):
    def test_matrix_and_return_dates(self):
        searches = generate_searches()
        self.assertEqual(len(searches), 27)
        self.assertEqual({(s["departure_date"], s["return_date"]) for s in searches}, {("2027-11-22", "2027-12-14"), ("2027-11-23", "2027-12-15"), ("2027-11-24", "2027-12-16")})

    def test_target_is_final_total_for_two_and_boundary_is_inclusive(self):
        offer = valid_offer()
        result = evaluate_offer(offer)
        self.assertTrue(result["eligible"])
        self.assertTrue(result["target_met"])
        self.assertEqual(result["price_per_person"], 7200)
        offer["total_price"] = "14400.01"
        self.assertTrue(evaluate_offer(offer)["eligible"])
        self.assertFalse(evaluate_offer(offer)["target_met"])

    def test_us_on_return_never_alerts(self):
        offer = valid_offer()
        offer["return"] = [
            {"origin": "HND", "destination": "LAX", "origin_country": "JP", "destination_country": "US", "departure": "2027-12-14T10:00:00+09:00", "arrival": "2027-12-14T04:00:00-08:00"},
            {"origin": "LAX", "destination": "GRU", "origin_country": "US", "destination_country": "BR", "departure": "2027-12-14T08:00:00-08:00", "arrival": "2027-12-15T04:00:00-03:00"},
        ]
        self.assertFalse(assess_alert(offer)["alert"])
        self.assertTrue(any("EUA" in reason for reason in evaluate_offer(offer)["reasons"]))

    def test_incomplete_unknown_and_mismatched_countries_are_rejected(self):
        for country in (None, "UNKNOWN", "ZZ", "US", "QA", [], {}):
            with self.subTest(country=country):
                offer = valid_offer()
                offer["outbound"][0]["origin_country"] = country
                self.assertFalse(evaluate_offer(offer)["eligible"])

    def test_us_airport_with_false_country_is_rejected(self):
        offer = valid_offer()
        offer["return"] = [
            {"origin": "HND", "destination": "LAX", "origin_country": "JP", "destination_country": "JP", "departure": "2027-12-14T10:00:00+09:00", "arrival": "2027-12-14T04:00:00-08:00"},
            {"origin": "LAX", "destination": "GRU", "origin_country": "JP", "destination_country": "BR", "departure": "2027-12-14T08:00:00-08:00", "arrival": "2027-12-15T04:00:00-03:00"},
        ]
        self.assertFalse(evaluate_offer(offer)["eligible"])

    def test_future_observation_does_not_alert(self):
        offer = valid_offer()
        offer["observed_at"] = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        self.assertFalse(assess_alert(offer)["alert"])

    def test_currency_passengers_taxes_missing_itinerary_and_nonfinite_prices(self):
        for changes in ({"currency": "USD"}, {"adults": 1}, {"adults": True}, {"taxes_included": False}, {"taxes_included": None}, {"return": []}, {"total_price": "NaN"}, {"total_price": "Infinity"}, {"total_price": -1}, {"total_price": True}):
            with self.subTest(changes=changes):
                offer = valid_offer()
                offer.update(changes)
                self.assertFalse(evaluate_offer(offer)["eligible"])

    def test_departure_before_22nd_and_wrong_stay_are_rejected(self):
        for journey, field, value in (("outbound", "departure", "2027-11-21T10:00:00-03:00"), ("return", "departure", "2027-12-13T10:00:00+09:00")):
            offer = valid_offer()
            offer[journey][0][field] = value
            self.assertFalse(evaluate_offer(offer)["eligible"])

    def test_missing_timezone_impossible_time_and_discontinuous_connections(self):
        offer = valid_offer()
        offer["outbound"][0]["departure"] = "2027-11-22T10:00:00"
        self.assertFalse(evaluate_offer(offer)["eligible"])
        offer = valid_offer()
        offer["outbound"][0]["arrival"] = "2027-11-21T10:00:00+09:00"
        self.assertFalse(evaluate_offer(offer)["eligible"])
        offer = valid_offer()
        second = deepcopy(offer["outbound"][0])
        second.update(origin="NRT", destination="HND", origin_country="JP", departure="2027-11-23T20:00:00+09:00", arrival="2027-11-23T21:00:00+09:00")
        offer["outbound"].append(second)
        self.assertFalse(evaluate_offer(offer)["eligible"])

    def test_target_and_ten_percent_drop_alerts(self):
        self.assertEqual(assess_alert(valid_offer())["kind"], "target")
        previous = valid_offer()
        previous.update(total_price=18000, observed_at="2026-11-29T16:00:00-03:00")
        current = deepcopy(previous)
        current.update(total_price=16200, observed_at="2026-11-30T16:00:00-03:00")
        result = assess_alert(current, previous)
        self.assertEqual(result["kind"], "drop")
        self.assertEqual(result["drop_percent"], 10)
        current["total_price"] = 16200.01
        self.assertFalse(assess_alert(current, previous)["alert"])

    def test_unknown_baggage_different_itinerary_and_future_baseline_do_not_compare(self):
        previous = valid_offer()
        previous.update(total_price=20000, observed_at="2026-11-28T16:00:00-03:00")
        current = deepcopy(previous)
        current.update(total_price=16000, observed_at="2026-11-29T16:00:00-03:00")
        for change in ("baggage", "itinerary", "chronology"):
            with self.subTest(change=change):
                old, new = deepcopy(previous), deepcopy(current)
                if change == "baggage":
                    old.pop("baggage_summary")
                    new.pop("baggage_summary")
                elif change == "itinerary":
                    new["outbound"][0]["carrier"] = "YY"
                else:
                    old["observed_at"] = "2026-11-30T16:00:00-03:00"
                self.assertFalse(assess_alert(new, old)["alert"])


if __name__ == "__main__":
    unittest.main()
