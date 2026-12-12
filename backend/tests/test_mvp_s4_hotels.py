"""S4 acceptance checks through Django and separate loopback partner endpoints."""

from copy import deepcopy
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
    "destination": "Стамбул",
    "check_in": "2027-01-30",
    "check_out": "2027-02-02",
    "travelers": "4",
    "rooms": "2",
}
IDENTITY = {
    ("alpha", "hotel-alpha-001"): "catalog-galata-001",
    ("beta", "hotel-beta-002"): "catalog-galata-001",
}
HTML_ACCEPT = {"Accept": "text/html"}


def alpha_offer():
    return {
        "hotel": {
            "ref": "hotel-alpha-001",
            "title": "Отель Галата",
            "address": "Стамбул, Галата, 1",
            "photos": ["/hotels/photos/galata.jpg"],
            "amenities": ["Wi-Fi", "Лифт"],
            "rating": 4.7,
        },
        "ref": "alpha-room-101",
        "room_type": "Двухместный",
        "meal": "Завтрак включён",
        "cancellation": "Бесплатная отмена до заезда",
        "updated_at": "2027-01-29T10:47:00Z",
        "currency": "RUB",
        "amount_minor": 1_800_000,
        "charges": [
            {"label": "Обязательный сбор", "amount_minor": 300_000, "mandatory": True},
            {"label": "Дополнительная кровать", "amount_minor": None, "mandatory": False},
        ],
    }


def beta_offer():
    return {
        "hotel": {
            "ref": "hotel-beta-002",
            "title": "Галата",
            "district": "Галата",
            "photos": ["/hotels/photos/galata.jpg"],
            "amenities": ["Wi-Fi"],
        },
        "code": "beta-room-201",
        "room_type": "Стандарт",
        "meal": "Без питания",
        "cancellation": "Тариф без возврата",
        "updated_at": "2027-01-29T10:58:00Z",
        "cost": {"currency": "RUB", "amount_minor": 2_000_000, "charges": []},
    }


class HotelPartnerHttpServer:
    def __init__(self):
        self.lock = Lock()
        self.calls = []
        self.rows = {"alpha": [alpha_offer()], "beta": [beta_offer()]}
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
                        status, data = 200, {"hotels": fixture.rows[source]}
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
            {"code": "alpha", "name": "Турсвод", "schema": "alpha",
             "search_url": self.url + "/alpha/search",
             "quote_url": self.url + "/alpha/quote",
             "booking_url": self.url + "/alpha/book", "timeout_seconds": 2},
            {"code": "beta", "name": "АвиаПартнёр", "schema": "beta",
             "search_url": self.url + "/beta/search",
             "quote_url": None,
             "booking_url": self.url + "/beta/book", "timeout_seconds": 2},
        )


class HotelSearchAcceptanceTests(TestCase):
    def setUp(self):
        self.partner = HotelPartnerHttpServer()
        self.addCleanup(self.partner.close)
        config = override_settings(
            TPS_HOTEL_PARTNERS=self.partner.configuration(),
            TPS_HOTEL_IDENTITY=IDENTITY,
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
        response = self.client.post("/hotels/search/", QUERY | changes, headers=JSON_ACCEPT)
        payload = self.json_response(response, 202)
        self.assertEqual(payload["results"], f"/hotels/search/{payload['search']}/")
        return payload["results"]

    def await_results(self, url, expected_state="ready", **filters):
        deadline = monotonic() + 4
        while True:
            result = self.json_response(self.client.get(url, filters, headers=JSON_ACCEPT), 200)
            if result["state"] == expected_state or monotonic() >= deadline:
                self.assertEqual(result["state"], expected_state, result)
                return result
            sleep(0.01)

    def test_s4_a1_russian_form_and_csrf_protected_browser_submission(self):
        client = Client(enforce_csrf_checks=True)
        form = client.get("/hotels/", {"destination": QUERY["destination"]}, headers=HTML_ACCEPT)
        self.assertEqual(form.status_code, 200, form.content)
        html = form.content.decode()
        for label in ("Отели", "Куда", "Заезд", "Выезд", "Путешественники", "Номера"):
            self.assertIn(label, html)
        self.assertIn('value="Стамбул"', html)
        for label in ("Пересадки", "Аэропорт", "Багаж"):
            self.assertNotIn(label, html)
        protected = client.post("/hotels/search/", QUERY, headers=HTML_ACCEPT)
        self.assertEqual(protected.status_code, 403)
        self.assertEqual(self.partner.requests("/alpha/search"), [])
        token = client.cookies["csrftoken"].value
        response = client.post(
            "/hotels/search/", QUERY | {"csrfmiddlewaretoken": token},
            headers=HTML_ACCEPT | {"Origin": "http://testserver"},
        )
        self.assertEqual(response.status_code, 303, response.content)
        self.assertTrue(response.headers["Location"].startswith("/hotels/search/"))

    def test_s4_a1_request_and_card_for_multiple_rooms(self):
        results = self.start()
        body = self.await_results(results)
        for path in ("/alpha/search", "/beta/search"):
            [request] = self.partner.requests(path)
            self.assertEqual({name: str(request[name]) for name in QUERY}, QUERY)
        [hotel] = body["hotels"]
        card_url = f"{results}hotel/{hotel['hotel']}/"
        card = self.json_response(self.client.get(card_url, headers=JSON_ACCEPT), 200)
        self.assertEqual(card["title"], "Отель Галата")
        self.assertEqual(card["address"], "Стамбул, Галата, 1")
        self.assertEqual(card["photos"], ["/hotels/photos/galata.jpg"])
        self.assertEqual(card["amenities"], ["Wi-Fi", "Лифт"])
        self.assertEqual(card["rating"], 4.7)
        alpha = next(offer for offer in card["offers"] if offer["partner"] == "Турсвод")
        self.assertEqual(alpha["price"]["total_minor"], 2_100_000)
        self.assertEqual(alpha["room_type"], "Двухместный")
        self.assertEqual(alpha["updated_at"], "2027-01-29T10:47:00Z")
        html = self.client.get(card_url, headers=HTML_ACCEPT).content.decode()
        for label in ("Отель Галата", "Стамбул, Галата, 1", "Wi-Fi", "Лифт",
                      "Двухместный", "Завтрак включён", "Бесплатная отмена до заезда",
                      "Обязательный сбор", "Дополнительная кровать", "сумма неизвестна"):
            self.assertIn(label, html)
        self.assertIn("<img", html)

    def test_s4_a1_missing_rating_is_not_manufactured(self):
        self.partner.rows["alpha"] = []
        results = self.start()
        [hotel] = self.await_results(results)["hotels"]
        card_url = f"{results}hotel/{hotel['hotel']}/"
        self.assertIsNone(self.json_response(self.client.get(card_url, headers=JSON_ACCEPT), 200).get("rating"))
        html = self.client.get(card_url, headers=HTML_ACCEPT).content.decode()
        self.assertNotIn("Рейтинг", html)
        self.assertIn("Галата", html)
        self.assertIn("Без питания", html)

    def test_s4_a2_invalid_dates_and_counts_do_not_call_partners(self):
        for changes, invalid in (
            ({"check_in": ""}, "check_in"),
            ({"check_out": QUERY["check_in"]}, "check_out"),
            ({"check_out": "2027-01-29"}, "check_out"),
            ({"rooms": "0"}, "rooms"),
            ({"travelers": "0"}, "travelers"),
        ):
            with self.subTest(changes=changes):
                response = self.client.post("/hotels/search/", QUERY | changes, headers=JSON_ACCEPT)
                payload = self.json_response(response, 400)
                self.assertIn(invalid, payload["errors"])
                self.assertEqual(payload["values"]["destination"], QUERY["destination"])
        self.assertEqual(self.partner.requests("/alpha/search"), [])
        self.assertEqual(self.partner.requests("/beta/search"), [])

    def test_s4_b1_only_explicit_mappings_join_two_partner_offers(self):
        unrelated = beta_offer()
        unrelated["hotel"]["ref"] = "hotel-beta-unmapped"
        unrelated["hotel"]["title"] = "Отель Галата"
        unrelated["code"] = "beta-room-202"
        unrelated["cost"]["amount_minor"] = 2_700_000
        self.partner.rows["beta"].append(unrelated)
        results = self.start()
        payload = self.await_results(results)
        combined, separate = payload["hotels"]
        self.assertNotEqual(combined["hotel"], separate["hotel"])
        self.assertEqual([offer["partner"] for offer in combined["offers"]], ["АвиаПартнёр", "Турсвод"])
        self.assertEqual([offer["partner"] for offer in separate["offers"]], ["АвиаПартнёр"])
        body = json.dumps(payload)
        for internal_id in ("catalog-galata-001", "hotel-alpha-001", "hotel-beta-002", "beta-room-202"):
            self.assertNotIn(internal_id, body)

    def test_s4_b2_price_order_and_each_tariffs_terms(self):
        results = self.start()
        [hotel] = self.await_results(results)["hotels"]
        beta, alpha = hotel["offers"]
        self.assertEqual(beta["price"]["total_minor"], 2_000_000)
        self.assertEqual(beta["meal"], "Без питания")
        self.assertEqual(beta["cancellation"], "Тариф без возврата")
        self.assertEqual(alpha["price"]["total_minor"], 2_100_000)
        self.assertEqual(alpha["meal"], "Завтрак включён")
        self.assertEqual(alpha["cancellation"], "Бесплатная отмена до заезда")
        self.assertEqual(alpha["price"]["included"][0]["amount_minor"], 300_000)
        self.assertEqual(alpha["price"]["additional"][0]["label"], "Дополнительная кровать")
        self.assertIsNone(alpha["price"]["additional"][0]["amount_minor"])

    def test_s4_b2_convert_for_comparison_keep_original_and_rate(self):
        self.partner.rows["beta"][0]["cost"].update(currency="EUR", amount_minor=22_000)
        payload = self.await_results(self.start(), currency="EUR")
        [hotel] = payload["hotels"]
        first, second = [offer["price"] for offer in hotel["offers"]]
        self.assertEqual((first["currency"], first["total_minor"]), ("EUR", 20_508))
        self.assertEqual((first["original_currency"], first["original_total_minor"]), ("RUB", 2_100_000))
        self.assertEqual(first["rate"]["source"], RATE["source"])
        self.assertEqual(first["rate"]["published_at"], RATE["published_at"])
        self.assertEqual((second["currency"], second["total_minor"]), ("EUR", 22_000))

    def test_s4_b2_only_verifiable_discounts_are_displayed(self):
        self.partner.rows["alpha"][0]["discount"] = {
            "original_total_minor": 3_000_000, "rule": "percent", "percent": 30,
        }
        self.partner.rows["beta"][0]["discount"] = {"rule": "percent", "percent": 25}
        [hotel] = self.await_results(self.start())["hotels"]
        beta, alpha = hotel["offers"]
        self.assertIsNone(beta["discount"])
        self.assertEqual(alpha["discount"]["original_total_minor"], 3_000_000)
        self.assertEqual(alpha["discount"]["percent"], 30)

    def test_s4_b3_handoff_opens_only_the_chosen_tariff(self):
        results = self.start()
        [hotel] = self.await_results(results)["hotels"]
        beta, _ = hotel["offers"]
        target = f"{results}offer/{beta['selection']}/handoff/"
        warning = self.client.get(target, headers=HTML_ACCEPT)
        self.assertEqual(warning.status_code, 200)
        self.assertIn("Окончательные цену и условия подтверждает партнёр", warning.content.decode())
        quote = self.json_response(self.client.get(target, headers=JSON_ACCEPT), 200)
        self.assertEqual(quote["state"], "unsupported")
        with self.assertLogs("tps.hotel_handoff", level="INFO") as events:
            redirect = self.client.post(target, {"confirmation": quote["confirmation"]}, headers=JSON_ACCEPT)
        self.assertEqual(redirect.status_code, 303, redirect.content)
        self.assertEqual(urlsplit(redirect.headers["Location"]).path, "/beta/book")
        with urlopen(redirect.headers["Location"], timeout=2) as page:
            self.assertEqual(json.load(page), {"ref": ["beta-room-201"]})
        self.assertEqual(len(events.records), 1)
        self.assertEqual(self.partner.requests("/alpha/quote"), [])
        self.assertEqual(self.partner.requests("/alpha/book"), [])

    def test_s4_b3_price_changes_require_fresh_confirmation(self):
        results = self.start()
        [hotel] = self.await_results(results)["hotels"]
        _, alpha = hotel["offers"]
        target = f"{results}offer/{alpha['selection']}/handoff/"
        changed = alpha_offer()
        changed["amount_minor"] = 1_900_000
        later = deepcopy(changed)
        later["amount_minor"] = 2_000_000
        self.partner.quote_sequence[:] = [
            {"available": True, "offer": changed},
            {"available": True, "offer": later},
        ]
        quote = self.json_response(self.client.get(target, headers=JSON_ACCEPT), 200)
        self.assertEqual(quote["state"], "changed")
        self.assertEqual(quote["price"]["total_minor"], 2_200_000)
        self.assertEqual(quote["terms"]["meal"], "Завтрак включён")
        response = self.client.post(target, {"confirmation": quote["confirmation"]}, headers=JSON_ACCEPT)
        conflict = self.json_response(response, 409)
        self.assertEqual(conflict["state"], "changed")
        self.assertEqual(conflict["price"]["total_minor"], 2_300_000)
        self.assertNotIn("Location", response)
        self.assertNotEqual(conflict["confirmation"], quote["confirmation"])
        self.assertEqual(self.partner.requests("/alpha/quote"), [{"ref": "alpha-room-101"}] * 2)
        self.assertEqual(self.partner.requests("/alpha/book"), [])

    def test_s4_b3_partner_loses_availability_after_user_sees_quote(self):
        results = self.start()
        [hotel] = self.await_results(results)["hotels"]
        _, alpha = hotel["offers"]
        target = f"{results}offer/{alpha['selection']}/handoff/"
        quote = self.json_response(self.client.get(target, headers=JSON_ACCEPT), 200)
        self.assertEqual(quote["state"], "unchanged")
        self.partner.quote_sequence[:] = [{"available": False}]
        response = self.client.post(target, {"confirmation": quote["confirmation"]}, headers=JSON_ACCEPT)
        blocked = self.json_response(response, 409)
        self.assertEqual(blocked["state"], "sold_out")
        self.assertIsNone(blocked["confirmation"])
        self.assertNotIn("Location", response)
        self.assertEqual(self.partner.requests("/alpha/book"), [])

    def test_s4_b4_partial_failure_empty_and_retry_preserve_criteria(self):
        self.partner.offline.add("beta")
        results = self.start()
        failed = self.await_results(results)
        self.assertEqual([source["state"] for source in failed["sources"]], ["ready", "unavailable"])
        [hotel] = failed["hotels"]
        self.assertEqual([offer["partner"] for offer in hotel["offers"]], ["Турсвод"])
        self.partner.offline.clear()
        self.partner.rows = {"alpha": [], "beta": []}
        retry = self.json_response(self.client.post(results + "retry/", headers=JSON_ACCEPT), 202)
        empty = self.await_results(retry["results"], "empty")
        self.assertEqual(empty["hotels"], [])
        self.assertIn("Попробуйте изменить", empty["message"])
        self.assertEqual(empty["criteria"], failed["criteria"])
        for path in ("/alpha/search", "/beta/search"):
            first, second = self.partner.requests(path)
            self.assertEqual(first, second)

    def test_s4_b4_all_partners_fail_and_no_stale_offers_are_displayed(self):
        self.partner.offline.update({"alpha", "beta"})
        payload = self.await_results(self.start(), "unavailable")
        self.assertEqual(payload["hotels"], [])
        self.assertIn("Партнёры временно недоступны", payload["message"])

    def test_s4_b4_results_and_selection_are_not_shared_between_guests(self):
        results = self.start()
        [hotel] = self.await_results(results)["hotels"]
        beta, _ = hotel["offers"]
        other = Client()
        for url in (
            results,
            f"{results}hotel/{hotel['hotel']}/",
            f"{results}offer/{beta['selection']}/handoff/",
        ):
            response = other.get(url, headers=JSON_ACCEPT)
            self.assertEqual(response.status_code, 404, response.content)
            self.assertNotIn("beta-room-201", response.content.decode())
            self.assertNotIn("Traceback", response.content.decode())
