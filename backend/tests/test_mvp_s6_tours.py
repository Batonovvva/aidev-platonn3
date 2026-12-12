"""S6 acceptance checks through Django and synthetic HTTP tour providers."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Lock, Thread
from time import monotonic, sleep
from unittest import TestCase
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen

from django.test import Client, override_settings

from test_mvp_s3_flights import JSON_ACCEPT, NOW, RATE


QUERY = {
    "origin": "Екатеринбург", "destination": "Стамбул",
    "start_from": "2027-01-30", "start_to": "2027-02-02", "duration_days": "", "travelers": "3",
}
HTML_ACCEPT = {"Accept": "text/html"}


def alpha_tour():
    return {
        "ref": "tour-private-alpha-101", "title": "Стамбул с завтраком",
        "start_date": "2027-01-30", "duration_days": 7, "travelers": 3,
        "transport": "Прямой перелёт", "accommodation": "Отель в Галате",
        "hotel_category": 4, "meal": "Завтрак включён",
        "included_services": ["Трансфер из аэропорта", "Обзорная экскурсия"],
        "cancellation": "Отмена по условиям тура", "updated_at": "2027-01-29T10:40:00Z",
        "amount_minor": 7_800_000, "currency": "RUB",
        "charges": [
            {"label": "Обязательный сбор", "amount_minor": 300_000, "mandatory": True},
            {"label": "Посещение хаммама", "amount_minor": 150_000, "mandatory": False},
            {"label": "Дополнительная поездка", "amount_minor": None, "mandatory": False},
        ],
    }


def beta_tour():
    return {
        "code": "tour-private-beta-201", "title": "Стамбул без питания",
        "start_date": "2027-02-02", "duration_days": 5, "travelers": 3,
        "transport": "Перелёт с пересадкой", "accommodation": "Отель в центре",
        "hotel_category": 3, "meal": "Без питания", "included_services": ["Трансфер"],
        "cancellation": "Тариф без возврата", "updated_at": "2027-01-29T10:50:00Z",
        "cost": {"amount_minor": 7_900_000, "currency": "RUB", "charges": []},
    }


class TourPartnerHttpServer:
    def __init__(self):
        self.lock = Lock()
        self.calls = []
        self.rows = {"alpha": [alpha_tour()], "beta": [beta_tour()]}
        self.offline = set()
        self.quote_sequence = []
        fixture = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                pass

            def reply(self, status, payload):
                data = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self):
                source, operation = self.path.strip("/").split("/")
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                with fixture.lock:
                    fixture.calls.append((self.path, payload))
                    if source in fixture.offline:
                        status, data = 503, {}
                    elif operation == "search":
                        rows = fixture.rows[source]
                        if payload.get("duration_days"):
                            rows = [row for row in rows
                                    if row["duration_days"] == int(payload["duration_days"])]
                        status, data = 200, {"tours": rows}
                    elif source == "alpha" and operation == "quote":
                        status = 200
                        data = (
                            fixture.quote_sequence.pop(0) if fixture.quote_sequence
                            else {"available": True, "offer": fixture.rows["alpha"][0]}
                        )
                    else:
                        status, data = 404, {}
                self.reply(status, data)

            def do_GET(self):
                url = urlsplit(self.path)
                if url.path not in {"/alpha/book", "/beta/book"}:
                    self.reply(404, {})
                    return
                parameters = parse_qs(url.query)
                with fixture.lock:
                    fixture.calls.append((url.path, parameters))
                self.reply(200, parameters)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = Thread(target=self.server.serve_forever,
                             kwargs={"poll_interval": 0.02}, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def requests(self, path):
        with self.lock:
            return [body for route, body in self.calls if route == path]

    def configuration(self):
        return (
            {"code": "alpha", "name": "Партнёр туров A", "schema": "alpha",
             "search_url": self.url + "/alpha/search", "quote_url": self.url + "/alpha/quote",
             "booking_url": self.url + "/alpha/book", "timeout_seconds": 2},
            {"code": "beta", "name": "Партнёр туров B", "schema": "beta",
             "search_url": self.url + "/beta/search", "quote_url": None,
             "booking_url": self.url + "/beta/book", "timeout_seconds": 2},
        )


class TourSearchAcceptanceTests(TestCase):
    def setUp(self):
        self.partner = TourPartnerHttpServer()
        self.addCleanup(self.partner.close)
        config = override_settings(
            TPS_TOUR_PARTNERS=self.partner.configuration(),
            TPS_FLIGHT_RATE=RATE,
            TPS_FLIGHT_CLOCK=lambda: NOW,
        )
        config.enable()
        self.addCleanup(config.disable)
        self.client = Client()

    def json_response(self, response, status):
        self.assertEqual(response.status_code, status, response.content[:200])
        return response.json()

    def start(self, **changes):
        response = self.client.post("/tours/search/", QUERY | changes, headers=JSON_ACCEPT)
        payload = self.json_response(response, 202)
        self.assertEqual(payload["results"], f"/tours/search/{payload['search']}/")
        return payload["results"]

    def read(self, url, **filters):
        return self.json_response(self.client.get(url, filters, headers=JSON_ACCEPT), 200)

    def await_results(self, url, expected_state="ready", **filters):
        deadline = monotonic() + 4
        while True:
            result = self.read(url, **filters)
            if result["state"] == expected_state or monotonic() >= deadline:
                self.assertEqual(result["state"], expected_state, result)
                return result
            sleep(0.01)

    def offer_url(self, results, offer):
        return f"{results}offer/{offer['selection']}/"

    def test_s6_a1_browser_form_accepts_initial_values_and_checks_csrf(self):
        client = Client(enforce_csrf_checks=True)
        form = client.get("/tours/", QUERY, headers=HTML_ACCEPT)
        self.assertEqual(form.status_code, 200, form.content)
        html = form.content.decode()
        for label in ("Туры", "Откуда", "Куда", "Дата", "Длительность", "Путешественники"):
            self.assertIn(label, html)
        self.assertIn('value="Стамбул"', html)
        denied = client.post("/tours/search/", QUERY, headers=HTML_ACCEPT)
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(self.partner.requests("/alpha/search"), [])
        response = client.post(
            "/tours/search/", QUERY | {"csrfmiddlewaretoken": client.cookies["csrftoken"].value},
            headers=HTML_ACCEPT | {"Origin": "http://testserver"},
        )
        self.assertEqual(response.status_code, 303, response.content)
        self.assertTrue(response.headers["Location"].startswith("/tours/search/"))

    def test_s6_a1_partner_queries_by_date_and_duration(self):
        dated = self.await_results(self.start())
        self.assertEqual([offer["start_date"] for offer in dated["offers"]],
                         ["2027-02-02", "2027-01-30"])
        one_week = {"start_from": "", "start_to": "", "duration_days": "7"}
        [offer] = self.await_results(self.start(**one_week))["offers"]
        self.assertEqual((offer["duration_days"], offer["travelers"]), (7, 3))
        [both] = self.await_results(self.start(duration_days="5"))["offers"]
        self.assertEqual(both["start_date"], "2027-02-02")
        for path in ("/alpha/search", "/beta/search"):
            date_request, duration_request, both_request = self.partner.requests(path)
            for request, expected in (
                (date_request, QUERY),
                (duration_request, QUERY | one_week),
                (both_request, QUERY | {"duration_days": "5"}),
            ):
                self.assertEqual({name: str(request[name]) for name in QUERY}, expected)

    def test_s6_a1_card_contains_package_and_total_for_group(self):
        results = self.start()
        _, alpha = self.await_results(results)["offers"]
        self.assertEqual(alpha["price"]["total_minor"], 8_100_000)
        url = self.offer_url(results, alpha)
        card = self.read(url)
        for key in ("transport", "accommodation", "hotel_category", "meal", "included_services",
                    "updated_at", "cancellation", "travelers"):
            self.assertEqual(card[key], alpha_tour()[key])
        html_response = self.client.get(url, headers=HTML_ACCEPT)
        self.assertEqual(html_response.status_code, 200)
        html = html_response.content.decode()
        for label in ("Прямой перелёт", "Отель в Галате", "Завтрак включён",
                      "Трансфер из аэропорта", "Обзорная экскурсия", "Отмена по условиям тура"):
            self.assertIn(label, html)
        self.assertIn("Перейти к партнёру", html)
        self.assertNotIn("tour-private-alpha-101", html)

    def test_s6_a2_filters_are_inclusive_and_can_be_combined(self):
        results = self.start()
        self.await_results(results)
        for filters, expected in (
            ({"date_from": "2027-02-02", "date_to": "2027-02-02"}, "Стамбул без питания"),
            ({"duration_days": "7"}, "Стамбул с завтраком"),
            ({"meal": "Без питания"}, "Стамбул без питания"),
            ({"hotel_category": "4"}, "Стамбул с завтраком"),
            ({"max_price": "79000"}, "Стамбул без питания"),
            ({"hotel_category": "4", "date_to": "2027-01-30", "meal": "Завтрак включён",
              "duration_days": "7", "max_price": "81000"}, "Стамбул с завтраком"),
        ):
            with self.subTest(filters=filters):
                [offer] = self.read(results, **filters)["offers"]
                self.assertEqual(offer["title"], expected)
        self.assertEqual(self.read(results, hotel_category="4", meal="Без питания")["offers"], [])
        self.assertEqual(len(self.read(results)["offers"]), 2)

    def test_s6_a2_browser_filters_match_the_tour_section(self):
        results = self.start()
        response = self.client.get(results, headers=HTML_ACCEPT)
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        for control in ("Дата", "Длительность", "Питание", "Категория отеля", "Цена", "Валюта"):
            self.assertIn(control, html)
        for control in ("Аэропорт", "Номера", "Пересадки"):
            self.assertNotIn(control, html)

    def test_s6_a2_price_filter_uses_display_currency_and_group_total(self):
        results = self.start()
        payload = self.await_results(results, currency="EUR", max_price="771.48")
        [beta] = payload["offers"]
        self.assertEqual(beta["title"], "Стамбул без питания")
        self.assertEqual(beta["price"]["currency"], "EUR")
        self.assertEqual(beta["price"]["total_minor"], 77_148)
        self.assertEqual(beta["price"]["original_total_minor"], 7_900_000)
        self.assertEqual(beta["price"]["original_currency"], "RUB")
        self.assertEqual(beta["price"]["rate"]["source"], RATE["source"])
        self.assertEqual(self.read(results, currency="EUR", max_price="771.47")["offers"], [])

    def test_s6_a2_unavailable_conversion_does_not_compare_mixed_currencies(self):
        self.partner.rows["beta"][0]["cost"].update(currency="EUR", amount_minor=77_000)
        with override_settings(TPS_FLIGHT_RATE=None):
            result = self.await_results(self.start(), currency="EUR", max_price="500")
        self.assertIsNone(result["currency"])
        self.assertEqual({offer["price"]["currency"] for offer in result["offers"]}, {"RUB", "EUR"})
        self.assertIn("курс", result["price_filter_notice"].lower())

    def test_s6_a3_included_services_and_optional_charges_stay_separate(self):
        results = self.start()
        _, alpha = self.await_results(results)["offers"]
        self.assertEqual(alpha["included_services"], ["Трансфер из аэропорта", "Обзорная экскурсия"])
        price = alpha["price"]
        self.assertEqual(price["base_minor"], 7_800_000)
        self.assertEqual(price["total_minor"], 8_100_000)
        self.assertEqual(price["included"], [{"label": "Обязательный сбор", "amount_minor": 300_000}])
        self.assertEqual(price["additional"], [
            {"label": "Посещение хаммама", "amount_minor": 150_000},
            {"label": "Дополнительная поездка", "amount_minor": None},
        ])
        html = self.client.get(self.offer_url(results, alpha), headers=HTML_ACCEPT).content.decode()
        self.assertIn("Посещение хаммама", html)
        self.assertIn("Дополнительная поездка", html)
        self.assertIn("сумма неизвестна", html)

    def test_s6_a3_partner_price_for_different_group_is_not_used(self):
        self.partner.rows["alpha"][0]["travelers"] = 1
        result = self.await_results(self.start())
        [offer] = result["offers"]
        self.assertEqual(offer["title"], "Стамбул без питания")
        self.assertEqual(offer["travelers"], 3)

    def test_s6_a3_discount_is_visible_only_when_source_price_and_rule_agree(self):
        self.partner.rows["alpha"][0]["discount"] = {
            "original_total_minor": 9_000_000, "rule": "percent", "percent": 10,
        }
        self.partner.rows["beta"][0]["discount"] = {"rule": "percent", "percent": 10}
        beta, alpha = self.await_results(self.start())["offers"]
        self.assertIsNone(beta["discount"])
        self.assertEqual(alpha["discount"]["original_total_minor"], 9_000_000)
        self.assertEqual(alpha["discount"]["percent"], 10)

    def test_s6_a4_invalid_search_does_not_call_partners(self):
        for changes, invalid in (
            ({"start_from": "", "start_to": ""}, "duration_days"),
            ({"start_to": "", "duration_days": "7"}, "start_to"),
            ({"start_from": "2027-02-03"}, "start_to"),
            ({"duration_days": "0"}, "duration_days"),
            ({"travelers": "0"}, "travelers"),
            ({"start_from": "2027-02-31"}, "start_from"),
        ):
            with self.subTest(changes=changes):
                response = self.client.post("/tours/search/", QUERY | changes, headers=JSON_ACCEPT)
                payload = self.json_response(response, 400)
                self.assertIn(invalid, payload["errors"])
                self.assertEqual(payload["values"]["origin"], QUERY["origin"])
        self.assertEqual(self.partner.requests("/alpha/search"), [])
        self.assertEqual(self.partner.requests("/beta/search"), [])

    def test_s6_b1_warning_and_redirect_open_the_selected_tour(self):
        results = self.start()
        beta, _ = self.await_results(results)["offers"]
        handoff = self.offer_url(results, beta) + "handoff/"
        response = self.client.get(handoff, headers=HTML_ACCEPT)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Окончательные цену и условия подтверждает партнёр", response.content.decode())
        offered = self.read(handoff)
        self.assertEqual(offered["state"], "unsupported")
        with self.assertLogs("tps.tour_handoff", level="INFO") as events:
            redirect = self.client.post(
                handoff, {"confirmation": offered["confirmation"]}, headers=JSON_ACCEPT,
            )
        self.assertEqual(redirect.status_code, 303, redirect.content)
        self.assertEqual(urlsplit(redirect.headers["Location"]).path, "/beta/book")
        with urlopen(redirect.headers["Location"], timeout=2) as page:
            self.assertEqual(json.load(page), {"ref": ["tour-private-beta-201"]})
        self.assertEqual(len(events.records), 1)
        self.assertEqual(self.partner.requests("/alpha/book"), [])

    def test_s6_b1_recheck_shows_changed_group_price_and_requires_new_confirmation(self):
        results = self.start()
        _, alpha = self.await_results(results)["offers"]
        handoff = self.offer_url(results, alpha) + "handoff/"
        changed = alpha_tour() | {"amount_minor": 8_000_000}
        later = alpha_tour() | {"amount_minor": 8_500_000}
        self.partner.quote_sequence[:] = [
            {"available": True, "offer": changed},
            {"available": True, "offer": later},
            {"available": True, "offer": later},
        ]
        first = self.read(handoff)
        self.assertEqual(first["state"], "changed")
        self.assertEqual(first["price"]["total_minor"], 8_300_000)
        self.assertEqual(first["previous"]["total_minor"], 8_100_000)
        self.assertEqual(first["terms"]["travelers"], 3)
        response = self.client.post(handoff, {"confirmation": first["confirmation"]}, headers=JSON_ACCEPT)
        conflict = self.json_response(response, 409)
        self.assertEqual(conflict["state"], "changed")
        self.assertEqual(conflict["price"]["total_minor"], 8_800_000)
        self.assertNotIn("Location", response)
        self.assertNotEqual(conflict["confirmation"], first["confirmation"])
        self.assertEqual(self.partner.requests("/alpha/book"), [])
        with self.assertLogs("tps.tour_handoff", level="INFO"):
            allowed = self.client.post(
                handoff, {"confirmation": conflict["confirmation"]}, headers=JSON_ACCEPT,
            )
        self.assertEqual(allowed.status_code, 303)
        with urlopen(allowed.headers["Location"], timeout=2) as page:
            self.assertEqual(json.load(page), {"ref": ["tour-private-alpha-101"]})

    def test_s6_b1_no_redirect_on_sold_out_or_pricing_for_another_group(self):
        results = self.start()
        _, alpha = self.await_results(results)["offers"]
        handoff = self.offer_url(results, alpha) + "handoff/"
        for quote, expected in (
            ({"available": False}, "sold_out"),
            ({"available": True, "offer": alpha_tour() | {"travelers": 1}}, "unavailable"),
        ):
            with self.subTest(state=expected):
                first = self.read(handoff)
                self.assertEqual(first["state"], "unchanged")
                self.partner.quote_sequence[:] = [quote]
                response = self.client.post(
                    handoff, {"confirmation": first["confirmation"]}, headers=JSON_ACCEPT,
                )
                blocked = self.json_response(response, 409)
                self.assertEqual(blocked["state"], expected)
                self.assertIsNone(blocked["confirmation"])
                self.assertNotIn("Location", response)
        self.assertEqual(self.partner.requests("/alpha/book"), [])

    def test_s6_b2_partial_failure_and_empty_retry_keep_input(self):
        self.partner.offline.add("beta")
        results = self.start()
        failed = self.await_results(results)
        self.assertEqual([source["state"] for source in failed["sources"]], ["ready", "unavailable"])
        self.assertEqual([offer["partner"] for offer in failed["offers"]], ["Партнёр туров A"])
        self.partner.rows = {"alpha": [], "beta": []}
        self.partner.offline.clear()
        retry = self.json_response(self.client.post(results + "retry/", headers=JSON_ACCEPT), 202)
        empty = self.await_results(retry["results"], "empty")
        self.assertEqual(empty["offers"], [])
        self.assertIn("Попробуйте изменить", empty["message"])
        self.assertEqual(empty["criteria"], failed["criteria"])
        for path in ("/alpha/search", "/beta/search"):
            before, after = self.partner.requests(path)
            self.assertEqual(before, after)

    def test_s6_b2_all_outage_is_distinct_from_empty_search(self):
        self.partner.offline.update({"alpha", "beta"})
        failed = self.await_results(self.start(), "unavailable")
        self.assertEqual(failed["offers"], [])
        self.assertIn("Партнёры временно недоступны", failed["message"])

    def test_s6_b2_other_session_cannot_access_offer_or_handoff(self):
        results = self.start()
        _, alpha = self.await_results(results)["offers"]
        details = self.offer_url(results, alpha)
        other = Client()
        for path in (results, details, details + "handoff/"):
            response = other.get(path, headers=JSON_ACCEPT)
            self.assertEqual(response.status_code, 404, response.content)
            self.assertNotIn("tour-private-alpha-101", response.content.decode())
        self.assertEqual(self.partner.requests("/alpha/quote"), [])
