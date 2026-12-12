"""Regression cases for defects reproduced after the first T-005 GREEN."""

from datetime import datetime
from time import monotonic, sleep
from unittest import TestCase
from zoneinfo import ZoneInfo

from django.test import Client, override_settings

from backend.web.test_partners import sample_offer
from test_mvp_s3_flights import JSON_ACCEPT, NOW, QUERY, PartnerHttpServer, flight


class FlightReviewRegressionTests(TestCase):
    def test_quote_in_another_currency_without_rate_preserves_both_original_prices(self):
        partner = PartnerHttpServer()
        self.addCleanup(partner.close)
        partner.default_quote = {
            "available": True,
            "flight": flight("alpha-private-1", "Утренний рейс", currency="EUR", base=22_000),
        }
        client = Client(raise_request_exception=False)
        with override_settings(
            TPS_FLIGHT_PARTNERS=partner.config()[:1], TPS_FLIGHT_RATE=None,
            TPS_FLIGHT_CLOCK=lambda: NOW,
        ):
            response = client.post("/avia/search/", QUERY, headers=JSON_ACCEPT)
            self.assertEqual(response.status_code, 202)
            results = response.json()["results"]
            # The search runs outside the request thread; wait on the fixture's response
            # through the same public status endpoint used by the browser.
            deadline = monotonic() + 4
            while True:
                data = client.get(results, headers=JSON_ACCEPT).json()
                if data["state"] == "ready" or monotonic() >= deadline:
                    break
                sleep(0.01)
            self.assertEqual(data["state"], "ready")
            selection = data["offers"][0]["selection"]
            quote = client.get(f"{results}offer/{selection}/handoff/?currency=EUR", headers=JSON_ACCEPT)
            self.assertEqual(quote.status_code, 200)
            details = quote.json()
            self.assertEqual(details["state"], "changed")
            self.assertEqual((details["previous"]["currency"], details["previous"]["total_minor"]),
                             ("RUB", 2_090_000))
            self.assertEqual((details["price"]["currency"], details["price"]["total_minor"]),
                             ("EUR", 22_000))
            self.assertIn("курс", details["price"]["notice"].lower())

    def test_demo_direct_flight_uses_istanbul_timezone_and_matches_duration(self):
        offer = sample_offer("alpha", "2027-01-30||1|economy")
        [segment] = offer["segments"]
        departure = datetime.fromisoformat(segment["departure_at"])
        arrival = datetime.fromisoformat(segment["arrival_at"])
        self.assertEqual(arrival.utcoffset(), arrival.astimezone(ZoneInfo("Europe/Istanbul")).utcoffset())
        self.assertEqual(int((arrival - departure).total_seconds() // 60), offer["duration_minutes"])
