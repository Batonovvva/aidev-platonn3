"""Acceptance checks for selecting the order of Avia offers."""

import unittest

from test_mvp_s3_flights import FlightSearchAcceptanceTests, beta_flight, flight


class SortCase(FlightSearchAcceptanceTests):
    def setUp(self):
        super().setUp()
        cheap = flight("cheap", "Дешёвый рейс", base=100_000, departure_hour="10")
        fast = flight("fast", "Быстрый рейс", base=200_000, departure_hour="09")
        fast["segments"][0]["arrival_at"] = "2027-01-30T10:05:00+03:00"
        fast["duration_minutes"] = 160
        self.partner.alpha = [cheap]
        self.partner.beta = [beta_flight(fast)]

    def test_guest_can_choose_price_or_time_in_results(self):
        page = self.client.get(self.start(), headers={"Accept": "text/html"})
        self.assertEqual(page.status_code, 200)
        html = page.content.decode()
        self.assertRegex(html, r'<select[^>]+name="sort"')
        self.assertIn("По цене", html)
        self.assertIn("По времени", html)

    def test_time_and_price_sort_reorder_the_same_search(self):
        results = self.start()
        self.await_result(results, "ready")
        sorts = {
            "time": ["Быстрый рейс", "Дешёвый рейс"],
            "price": ["Дешёвый рейс", "Быстрый рейс"],
        }
        for sort, expected in sorts.items():
            with self.subTest(sort=sort):
                result = self.read(results, sort=sort)
                self.assertEqual([offer["title"] for offer in result["offers"]], expected)


if __name__ == "__main__":
    cases = unittest.TestSuite(SortCase(name) for name in (
        "test_guest_can_choose_price_or_time_in_results",
        "test_time_and_price_sort_reorder_the_same_search",
    ))
    result = unittest.TextTestRunner(verbosity=2).run(cases)
    raise SystemExit(0 if result.wasSuccessful() else 1)
