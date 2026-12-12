"""S3 acceptance tests at the Django HTTP boundary and partner wire boundary."""

from copy import deepcopy
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from threading import Event, Lock, Thread
from time import monotonic, sleep
from unittest import TestCase
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen

import django
from django.test import Client, override_settings


os.environ.setdefault("DJANGO_SETTINGS_MODULE", "backend.web.settings")
django.setup()

NOW = datetime(2027, 1, 29, 11, 0, tzinfo=timezone.utc)
QUERY = {
    "origin": "Екатеринбург", "destination": "Стамбул",
    "departure": "2027-01-30", "return_date": "", "travelers": "1",
    "cabin": "economy", "trip": "one_way",
}
RATE = {
    "eur_in_rub": "102.4",
    "source": "Учебный снимок",
    "published_at": "2027-01-29T10:40:00Z",
    "expires_at": "2027-01-29T12:00:00Z",
}
JSON_ACCEPT = {"Accept": "application/json"}


def flight(ref, title, *, carrier="Турсвод", departure_airport="SVX",
           departure_hour="10", base=2_090_000, charges=(), baggage="23 кг",
           stopovers=0, discount=None, currency="RUB"):
    segments = [{
        "carrier": carrier, "flight": "TK 440",
        "departure_airport": departure_airport, "arrival_airport": "IST",
        "departure_at": f"2027-01-30T{departure_hour}:25:00+05:00",
        "arrival_at": "2027-01-30T13:05:00+03:00",
    }]
    if stopovers:
        segments[0]["arrival_airport"] = "DME"
        segments[0]["arrival_at"] = "2027-01-30T10:55:00+03:00"
        segments.append({
            "carrier": carrier, "flight": "TK 442",
            "departure_airport": "DME", "arrival_airport": "IST",
            "departure_at": "2027-01-30T11:25:00+03:00",
            "arrival_at": "2027-01-30T13:05:00+03:00",
        })
    return {
        "ref": ref, "title": title, "segments": segments, "baggage": baggage,
        "stopovers": stopovers, "duration_minutes": 280, "fare": "Эконом",
        "cancellation": "Возврат билета не разрешён",
        "updated_at": "2027-01-29T10:47:00Z", "amount_minor": base,
        "currency": currency, "charges": list(charges), "discount": discount,
    }


def beta_flight(item):
    result = deepcopy(item)
    result["code"] = result.pop("ref")
    result["cost"] = {
        field: result.pop(field) for field in ("amount_minor", "currency", "charges")
    }
    return result


class PartnerHttpServer:
    """Loopback HTTP fixture with a gate for deterministically holding a response."""

    def __init__(self):
        self.release_beta = Event()
        self.release_beta.set()
        self.beta_received = Event()
        self.release_quote = Event()
        self.release_quote.set()
        self.lock = Lock()
        self.calls = []
        self.alpha = [flight("alpha-private-1", "Утренний рейс")]
        self.beta = [beta_flight(flight("beta-private-2", "Вечерний рейс"))]
        self.offline = set()
        self.quoted_items = []
        self.default_quote = {"available": True, "flight": self.alpha[0]}
        fixture = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                pass

            def respond(self, status, payload):
                data = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                try:
                    self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError):
                    # A timed-out client closes its connection before the gated response.
                    pass

            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                with fixture.lock:
                    fixture.calls.append((self.path, payload))
                if self.path == "/beta/search":
                    fixture.beta_received.set()
                    fixture.release_beta.wait(timeout=5)
                if self.path == "/alpha/quote":
                    fixture.release_quote.wait(timeout=5)
                if self.path in fixture.offline:
                    self.respond(503, {})
                elif self.path == "/alpha/search":
                    self.respond(200, {"flights": fixture.alpha})
                elif self.path == "/beta/search":
                    self.respond(200, {"results": fixture.beta})
                elif self.path == "/alpha/quote":
                    with fixture.lock:
                        quote = (fixture.quoted_items.pop(0) if fixture.quoted_items
                                 else fixture.default_quote)
                    self.respond(200, quote)
                else:
                    self.respond(404, {})

            def do_GET(self):
                url = urlsplit(self.path)
                if url.path not in {"/alpha/book", "/beta/book"}:
                    self.respond(404, {})
                    return
                params = parse_qs(url.query)
                with fixture.lock:
                    fixture.calls.append((url.path, params))
                self.respond(200, params)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = Thread(target=self.server.serve_forever,
                             kwargs={"poll_interval": 0.02}, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def close(self):
        self.release_beta.set()
        self.release_quote.set()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def requests(self, path):
        with self.lock:
            return [body for route, body in self.calls if route == path]

    def config(self, beta_timeout=2, alpha_timeout=2):
        return (
            {"code": "alpha", "name": "Турсвод", "schema": "alpha",
             "search_url": self.url + "/alpha/search",
             "quote_url": self.url + "/alpha/quote",
             "booking_url": self.url + "/alpha/book", "timeout_seconds": alpha_timeout},
            {"code": "beta", "name": "АвиаПартнёр", "schema": "beta",
             "search_url": self.url + "/beta/search",
             "quote_url": None, "booking_url": self.url + "/beta/book",
             "timeout_seconds": beta_timeout},
        )


class FlightSearchAcceptanceTests(TestCase):
    def setUp(self):
        self.partner = PartnerHttpServer()
        self.addCleanup(self.partner.close)
        config = override_settings(
            TPS_FLIGHT_PARTNERS=self.partner.config(),
            TPS_FLIGHT_RATE=RATE,
            TPS_FLIGHT_CLOCK=lambda: NOW,
        )
        config.enable()
        self.addCleanup(config.disable)
        self.client = Client()

    def payload(self, response, status):
        self.assertEqual(response.status_code, status, response.content[:200])
        return response.json()

    def start(self, **changes):
        response = self.client.post("/avia/search/", QUERY | changes, headers=JSON_ACCEPT)
        body = self.payload(response, 202)
        self.assertEqual(body["results"], f"/avia/search/{body['search']}/")
        return body["results"]

    def read(self, results, **filters):
        return self.payload(self.client.get(results, filters, headers=JSON_ACCEPT), 200)

    def await_result(self, results, expected, **filters):
        deadline = monotonic() + 4
        while True:
            result = self.read(results, **filters)
            if result["state"] == expected or monotonic() >= deadline:
                self.assertEqual(result["state"], expected, result)
                return result
            sleep(0.01)

    def card_url(self, results, offer):
        return f"{results}offer/{offer['selection']}/"

    def handoff_url(self, results, offer):
        return f"{self.card_url(results, offer)}handoff/"

    def route(self, results, offer):
        url = self.handoff_url(results, offer)
        return url, self.payload(self.client.get(url, headers=JSON_ACCEPT), 200)

    def continue_to_partner(self, path, confirmation):
        return self.client.post(path, {"confirmation": confirmation}, headers=JSON_ACCEPT)

    def test_s3_a1_russian_form_and_card(self):
        form = self.client.get("/avia/")
        self.assertEqual(form.status_code, 200, form.content)
        html = form.content.decode()
        for text in ("Откуда", "Куда", "В одну сторону", "Туда-обратно", "Найти билеты"):
            self.assertIn(text, html)

        results = self.start()
        body = self.await_result(results, "ready")
        self.assertEqual([offer["partner"] for offer in body["offers"]], ["Турсвод", "АвиаПартнёр"])
        offer = body["offers"][0]
        self.assertEqual(offer["segments"][0]["departure_airport"], "SVX")
        self.assertEqual(offer["segments"][0]["arrival_airport"], "IST")
        self.assertEqual(offer["baggage"], "23 кг")
        self.assertEqual(offer["duration_minutes"], 280)
        self.assertEqual(offer["fare"], "Эконом")
        self.assertEqual(offer["cancellation"], "Возврат билета не разрешён")
        self.assertEqual(offer["updated_at"], "2027-01-29T10:47:00Z")
        card = self.client.get(self.card_url(results, offer))
        self.assertEqual(card.status_code, 200)
        for text in ("Турсвод", "TK 440", "SVX", "IST", "23 кг", "Эконом",
                     "Возврат билета не разрешён", "Перейти к партнёру"):
            self.assertIn(text, card.content.decode())
        self.assertNotIn("alpha-private-1", card.content.decode())

    def test_s3_a1_normalizes_both_partner_formats_for_round_trip(self):
        params = {"origin": "SVX", "destination": "IST", "trip": "round_trip",
                  "return_date": "2027-02-02"}
        item = self.partner.alpha[0]
        item["segments"].append({
            "carrier": "Турсвод", "flight": "TK 441",
            "departure_airport": "IST", "arrival_airport": "SVX",
            "departure_at": "2027-02-02T10:00:00+03:00",
            "arrival_at": "2027-02-02T15:40:00+05:00",
        })
        other = deepcopy(item)
        other["ref"] = "beta-private-2"
        self.partner.beta = [beta_flight(other)]
        body = self.await_result(self.start(**params), "ready")
        for path in ("/alpha/search", "/beta/search"):
            [request] = self.partner.requests(path)
            self.assertEqual({name: request[name] for name in params}, params)
            self.assertEqual(request["cabin"], "economy")
            self.assertEqual(int(request["travelers"]), 1)
        first, second = body["offers"]
        self.assertEqual(first.keys(), second.keys())
        self.assertEqual(first["segments"], second["segments"])
        self.assertEqual(first["segments"][1]["arrival_airport"], "SVX")
        self.assertEqual(first["price"], second["price"])

    def test_s3_a2_individual_and_combined_filters(self):
        self.partner.beta = [beta_flight(flight(
            "beta-private-2", "Вечерний рейс", carrier="АвиаПартнёр",
            departure_airport="AER", departure_hour="08", baggage="", stopovers=1,
        ))]
        results = self.start()
        self.await_result(results, "ready")
        for filter_params, expected in (
            ({"stopovers": 0}, "Утренний рейс"),
            ({"carrier": "АвиаПартнёр"}, "Вечерний рейс"),
            ({"airport": "SVX"}, "Утренний рейс"),
            ({"time_to": "09:00"}, "Вечерний рейс"),
            ({"baggage": "included"}, "Утренний рейс"),
            ({"airport": "SVX", "baggage": "included"}, "Утренний рейс"),
        ):
            with self.subTest(filters=filter_params):
                [offer] = self.read(results, **filter_params)["offers"]
                self.assertEqual(offer["title"], expected)
        self.assertEqual(self.read(results, airport="SVX", carrier="АвиаПартнёр")["offers"], [])
        self.assertEqual(len(self.read(results)["offers"]), 2)

    def test_s3_b1_invalid_dates_preserve_input_and_skip_partners(self):
        for changed, field in (
            ({"departure": ""}, "departure"),
            ({"trip": "round_trip", "return_date": "2027-01-29"}, "return_date"),
        ):
            with self.subTest(changed=changed):
                response = self.client.post("/avia/search/", QUERY | changed, headers=JSON_ACCEPT)
                body = self.payload(response, 400)
                self.assertIn(field, body["errors"])
                self.assertEqual(body["values"]["origin"], QUERY["origin"])
                self.assertEqual(body["values"]["destination"], QUERY["destination"])
        self.assertEqual(self.partner.requests("/alpha/search"), [])
        self.assertEqual(self.partner.requests("/beta/search"), [])

    def test_s3_b2_empty_result_has_recovery_suggestion(self):
        self.partner.alpha = []
        self.partner.beta = []
        body = self.await_result(self.start(), "empty")
        self.assertEqual(body["offers"], [])
        self.assertIn("Попробуйте изменить", body["message"])

    def test_s3_b3_show_first_result_then_timeout_and_retry(self):
        self.partner.release_beta.clear()
        with override_settings(TPS_FLIGHT_PARTNERS=self.partner.config(beta_timeout=1.5)):
            results = self.start()
            self.assertTrue(self.partner.beta_received.wait(timeout=2))
            partial = self.await_result(results, "partial")
            self.assertEqual([item["state"] for item in partial["sources"]], ["ready", "waiting"])
            self.assertEqual(len(partial["offers"]), 1)
            completed = self.await_result(results, "ready")
            self.assertEqual([item["state"] for item in completed["sources"]], ["ready", "unavailable"])
            self.assertEqual(completed["offers"], partial["offers"])
            self.partner.release_beta.set()
            retry = self.payload(self.client.post(results + "retry/", headers=JSON_ACCEPT), 202)
            recovered = self.await_result(retry["results"], "ready")
        self.assertEqual(recovered["criteria"], completed["criteria"])
        self.assertEqual(len(recovered["offers"]), 2)

    def test_s3_b3_all_partners_fail(self):
        self.partner.offline.update({"/alpha/search", "/beta/search"})
        body = self.await_result(self.start(), "unavailable")
        self.assertEqual(body["offers"], [])
        self.assertIn("Партнёры временно недоступны", body["message"])
        self.assertEqual(body["criteria"]["origin"], QUERY["origin"])

    def test_s3_c1_orders_by_known_total_and_preserves_additional_fees(self):
        charges = (
            {"label": "Сервисный сбор", "amount_minor": 80_000, "mandatory": True},
            {"label": "Выбор места", "amount_minor": 80_000, "mandatory": False},
            {"label": "Топливный сбор", "amount_minor": None, "mandatory": True},
        )
        self.partner.alpha = [
            flight("a1", "Утренний рейс", charges=charges),
            flight("a2", "Дневной рейс", base=2_150_000),
            flight("a3", "Вечерний рейс", base=2_170_000),
        ]
        self.partner.beta = []
        body = self.await_result(self.start(), "ready")
        self.assertEqual([offer["title"] for offer in body["offers"]],
                         ["Дневной рейс", "Утренний рейс", "Вечерний рейс"])
        price = body["offers"][1]["price"]
        self.assertEqual(price["total_minor"], 2_170_000)
        self.assertEqual(price["base_minor"], 2_090_000)
        self.assertEqual([(x["label"], x["amount_minor"]) for x in price["included"]],
                         [("Сервисный сбор", 80_000)])
        self.assertEqual([(x["label"], x["amount_minor"]) for x in price["additional"]],
                         [("Выбор места", 80_000), ("Топливный сбор", None)])

    def test_s3_c2_eur_conversion_and_expired_rate_fallback(self):
        fee = {"label": "Сервисный сбор", "amount_minor": 49, "mandatory": True}
        self.partner.alpha = [flight("a", "Утренний рейс", base=49, charges=(fee,))]
        self.partner.beta = []
        results = self.start()
        body = self.await_result(results, "ready", currency="EUR")
        price = body["offers"][0]["price"]
        self.assertEqual((price["original_currency"], price["original_total_minor"]), ("RUB", 98))
        self.assertEqual((price["currency"], price["total_minor"]), ("EUR", 1))
        self.assertEqual(price["base_minor"], 1)
        self.assertEqual(price["included"][0]["amount_minor"], 0)
        self.assertEqual(price["rate"]["source"], RATE["source"])
        self.assertEqual(price["rate"]["published_at"], RATE["published_at"])

        boundary = datetime.fromisoformat(RATE["expires_at"])
        with override_settings(TPS_FLIGHT_CLOCK=lambda: boundary):
            fallback = self.read(results, currency="EUR")["offers"][0]["price"]
        self.assertEqual((fallback["currency"], fallback["total_minor"]), ("RUB", 98))
        self.assertIn("курс", fallback["notice"].lower())

    def test_s3_c2_compares_offers_from_different_source_currencies(self):
        self.partner.alpha = [flight("a", "Утренний рейс", base=2_170_000)]
        self.partner.beta = [beta_flight(flight(
            "b", "Вечерний рейс", base=22_000, currency="EUR",
        ))]
        body = self.await_result(self.start(), "ready", currency="EUR")
        prices = [offer["price"] for offer in body["offers"]]
        self.assertEqual(
            [(price["original_currency"], price["total_minor"]) for price in prices],
            [("RUB", 21_191), ("EUR", 22_000)],
        )

    def test_s3_c3_displays_only_verifiable_discount(self):
        self.partner.alpha = [
            flight("a1", "Утренний рейс", base=90_000,
                   discount={"original_total_minor": 100_000, "rule": "percent", "percent": 10}),
            flight("a2", "Вечерний рейс", base=85_000,
                   discount={"rule": "percent", "percent": 10}),
        ]
        self.partner.beta = []
        body = self.await_result(self.start(), "ready")
        by_title = {offer["title"]: offer for offer in body["offers"]}
        self.assertEqual(by_title["Утренний рейс"]["discount"]["percent"], 10)
        self.assertIsNone(by_title["Вечерний рейс"]["discount"])

    def test_s3_d1_recheck_warning_and_allowed_redirect_for_both_capabilities(self):
        results = self.start()
        offers = self.await_result(results, "ready")["offers"]
        for offer, code, expected, ref in zip(
            offers, ("alpha", "beta"), ("unchanged", "unsupported"),
            ("alpha-private-1", "beta-private-2"), strict=True,
        ):
            with self.subTest(partner=code):
                url = self.handoff_url(results, offer)
                warning = self.client.get(url)
                self.assertEqual(warning.status_code, 200)
                self.assertIn("Окончательные цену и условия подтверждает партнёр",
                              warning.content.decode())
                url, quote = self.route(results, offer)
                self.assertEqual(quote["state"], expected)
                self.assertEqual(self.partner.requests(f"/{code}/book"), [])
                with self.assertLogs("tps.flight_handoff", level="INFO") as events:
                    response = self.continue_to_partner(url, quote["confirmation"])
                self.assertEqual(response.status_code, 303, response.content)
                self.assertTrue(response["Location"].startswith(self.partner.url))
                with urlopen(response["Location"], timeout=2) as page:
                    self.assertEqual(json.load(page), {"ref": [ref]})
                self.assertEqual(len(events.records), 1)
        self.assertTrue(self.partner.requests("/alpha/quote"))
        self.assertFalse(self.partner.requests("/beta/quote"))

    def test_s3_d2_new_change_requires_a_new_confirmation(self):
        self.partner.beta = []
        results = self.start()
        [offer] = self.await_result(results, "ready")["offers"]
        self.partner.quoted_items[:] = [
            {"available": True, "flight": flight("alpha-private-1", "Утренний рейс", base=2_100_000)},
            {"available": True, "flight": flight("alpha-private-1", "Утренний рейс", base=2_200_000)},
        ]
        url, quote = self.route(results, offer)
        self.assertEqual(quote["state"], "changed")
        self.assertEqual(quote["price"]["total_minor"], 2_100_000)
        self.assertEqual(self.partner.requests("/alpha/book"), [])
        response = self.continue_to_partner(url, quote["confirmation"])
        body = self.payload(response, 409)
        self.assertNotIn("Location", response)
        self.assertEqual(body["state"], "changed")
        self.assertEqual(body["price"]["total_minor"], 2_200_000)
        self.assertNotEqual(body["confirmation"], quote["confirmation"])
        self.partner.default_quote = {
            "available": True,
            "flight": flight("alpha-private-1", "Утренний рейс", base=2_200_000),
        }
        with self.assertLogs("tps.flight_handoff", level="INFO"):
            allowed = self.continue_to_partner(url, body["confirmation"])
        self.assertEqual(allowed.status_code, 303, allowed.content)

    def test_s3_d2_sold_out_and_recheck_failure_block_redirect(self):
        self.partner.beta = []
        results = self.start()
        [offer] = self.await_result(results, "ready")["offers"]
        url, quote = self.route(results, offer)
        self.partner.quoted_items[:] = [{"available": False}]
        response = self.continue_to_partner(url, quote["confirmation"])
        self.assertEqual(self.payload(response, 409)["state"], "sold_out")
        self.assertNotIn("Location", response)
        self.partner.offline.add("/alpha/quote")
        _, failed = self.route(results, offer)
        self.assertEqual(failed["state"], "unavailable")
        self.assertIsNone(failed.get("confirmation"))
        self.assertEqual(self.partner.requests("/alpha/book"), [])

    def test_s3_d2_timed_out_confirmation_does_not_redirect(self):
        self.partner.beta = []
        with override_settings(TPS_FLIGHT_PARTNERS=self.partner.config(alpha_timeout=0.5)):
            results = self.start()
            [offer] = self.await_result(results, "ready")["offers"]
            url, quote = self.route(results, offer)
            self.partner.release_quote.clear()
            try:
                response = self.continue_to_partner(url, quote["confirmation"])
            finally:
                self.partner.release_quote.set()
        self.assertEqual(self.payload(response, 409)["state"], "unavailable")
        self.assertNotIn("Location", response)
        self.assertEqual(self.partner.requests("/alpha/book"), [])

    def test_s3_d3_internal_references_hidden_and_choice_bound_to_session(self):
        results = self.start()
        offer = self.await_result(results, "ready")["offers"][0]
        self.assertNotIn("alpha-private-1", json.dumps(self.read(results)))
        other = Client()
        for url in (results, self.card_url(results, offer), self.handoff_url(results, offer)):
            response = other.get(url, headers=JSON_ACCEPT)
            self.assertEqual(response.status_code, 404, response.content)
            self.assertNotIn("alpha-private-1", response.content.decode())
            self.assertNotIn("Traceback", response.content.decode())
        self.assertEqual(self.partner.requests("/alpha/quote"), [])
