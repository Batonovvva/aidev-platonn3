"""S5 acceptance checks through Django and loopback transport providers."""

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
    "origin": "Екатеринбург", "destination": "Казань",
    "departure": "2027-01-30", "travelers": "2",
}
HTML_ACCEPT = {"Accept": "text/html"}


def train_offer(amount=2_400_000):
    return {
        "ref": "train-private-101", "title": "Утренний поезд", "transport": "train",
        "carrier": "Учебная железная дорога", "stopovers": 0, "duration_minutes": 720,
        "segments": [{
            "origin": "Екатеринбург-Пассажирский", "destination": "Казань-Пассажирская",
            "departure_at": "2027-01-30T09:00:00+05:00",
            "arrival_at": "2027-01-30T19:00:00+03:00",
        }],
        "travel_class": "Купе", "baggage": "36 кг", "fare": "Полный тариф",
        "cancellation": "Возврат по правилам тарифа", "updated_at": "2027-01-29T10:40:00Z",
        "amount_minor": amount, "currency": "RUB",
        "charges": [
            {"label": "Обязательный сбор", "amount_minor": 300_000, "mandatory": True},
            {"label": "Дополнительный багаж", "amount_minor": None, "mandatory": False},
        ],
    }


def bus_offer():
    return {
        "code": "bus-private-201", "title": "Дневной автобус", "transport": "bus",
        "carrier": "Учебный автоперевозчик", "stopovers": 1, "duration_minutes": 1020,
        "segments": [
            {"origin": "Южный автовокзал", "destination": "Пермь, автовокзал",
             "departure_at": "2027-01-30T14:00:00+05:00",
             "arrival_at": "2027-01-30T21:00:00+05:00"},
            {"origin": "Пермь, автовокзал", "destination": "Казань, Центральный автовокзал",
             "departure_at": "2027-01-30T22:00:00+05:00",
             "arrival_at": "2027-01-31T05:00:00+03:00"},
        ],
        "seat": "Место 12", "baggage": "Ручная кладь",
        "fare": "Тариф без обмена", "cancellation": "Тариф без возврата",
        "updated_at": "2027-01-29T10:50:00Z",
        "cost": {"amount_minor": 2_600_000, "currency": "RUB", "charges": []},
    }


class GroundPartnerHttpServer:
    def __init__(self):
        self.lock = Lock()
        self.calls = []
        self.rows = {"alpha": [train_offer()], "beta": [bus_offer()]}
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
                        status, data = 200, {"trips": fixture.rows[source]}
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
            {"code": "alpha", "name": "Партнёр поездов", "schema": "alpha",
             "search_url": self.url + "/alpha/search", "quote_url": self.url + "/alpha/quote",
             "booking_url": self.url + "/alpha/book", "timeout_seconds": 2},
            {"code": "beta", "name": "Партнёр автобусов", "schema": "beta",
             "search_url": self.url + "/beta/search", "quote_url": None,
             "booking_url": self.url + "/beta/book", "timeout_seconds": 2},
        )


class GroundSearchAcceptanceTests(TestCase):
    def setUp(self):
        self.partner = GroundPartnerHttpServer()
        self.addCleanup(self.partner.close)
        config = override_settings(
            TPS_GROUND_PARTNERS=self.partner.configuration(),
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
        response = self.client.post("/ground/search/", QUERY | changes, headers=JSON_ACCEPT)
        payload = self.json_response(response, 202)
        self.assertEqual(payload["results"], f"/ground/search/{payload['search']}/")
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

    def test_s5_a1_browser_form_accepts_initial_values_and_checks_csrf(self):
        client = Client(enforce_csrf_checks=True)
        form = client.get("/ground/", QUERY, headers=HTML_ACCEPT)
        self.assertEqual(form.status_code, 200, form.content)
        html = form.content.decode()
        for label in ("Поезда и автобусы", "Откуда", "Куда", "Дата", "Путешественники"):
            self.assertIn(label, html)
        self.assertIn('value="Екатеринбург"', html)
        self.assertIn('value="Казань"', html)
        denied = client.post("/ground/search/", QUERY, headers=HTML_ACCEPT)
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(self.partner.requests("/alpha/search"), [])
        response = client.post(
            "/ground/search/", QUERY | {"csrfmiddlewaretoken": client.cookies["csrftoken"].value},
            headers=HTML_ACCEPT | {"Origin": "http://testserver"},
        )
        self.assertEqual(response.status_code, 303, response.content)
        self.assertTrue(response.headers["Location"].startswith("/ground/search/"))

    def test_s5_a1_partner_queries_and_sorted_train_and_bus_results(self):
        results = self.start()
        body = self.await_results(results)
        for path in ("/alpha/search", "/beta/search"):
            [request] = self.partner.requests(path)
            self.assertEqual({name: str(request[name]) for name in QUERY}, QUERY)
        bus, train = body["offers"]
        self.assertEqual([bus["transport"], train["transport"]], ["bus", "train"])
        self.assertEqual([bus["partner"], train["partner"]], ["Партнёр автобусов", "Партнёр поездов"])
        self.assertEqual(bus["price"]["total_minor"], 2_600_000)
        self.assertEqual(train["price"]["total_minor"], 2_700_000)
        self.assertEqual(train["price"]["included"][0]["amount_minor"], 300_000)
        self.assertEqual(train["price"]["additional"][0]["label"], "Дополнительный багаж")
        self.assertIsNone(train["price"]["additional"][0]["amount_minor"])
        self.assertEqual(train["updated_at"], "2027-01-29T10:40:00Z")

    def test_s5_a1_cards_show_shared_and_transport_specific_fields(self):
        results = self.start()
        offers = self.await_results(results)["offers"]
        for offer, raw, expected in (
            (offers[0], bus_offer(), ("Автобус", "Место 12", "Южный автовокзал", "Пермь, автовокзал")),
            (offers[1], train_offer(), ("Поезд", "Купе", "Екатеринбург-Пассажирский", "Казань-Пассажирская")),
        ):
            with self.subTest(transport=offer["transport"]):
                url = self.offer_url(results, offer)
                card = self.json_response(self.client.get(url, headers=JSON_ACCEPT), 200)
                for key in ("transport", "carrier", "title", "segments", "stopovers",
                            "duration_minutes", "baggage", "fare", "cancellation"):
                    self.assertEqual(card[key], raw[key])
                if "seat" in raw:
                    self.assertEqual(card["seat"], raw["seat"])
                if "travel_class" in raw:
                    self.assertEqual(card["travel_class"], raw["travel_class"])
                response = self.client.get(url, headers=HTML_ACCEPT)
                self.assertEqual(response.status_code, 200)
                html = response.content.decode()
                for label in expected + (raw["carrier"], raw["baggage"], raw["fare"], raw["cancellation"]):
                    self.assertIn(label, html)
                self.assertIn("Перейти к партнёру", html)
                self.assertNotIn(raw.get("ref", raw.get("code")), html)

    def test_s5_a2_filters_use_local_departure_and_combine(self):
        results = self.start()
        self.await_results(results)
        for filters, expected in (
            ({"transport": "train"}, "train"),
            ({"time_to": "10:00"}, "train"),
            ({"time_from": "13:00"}, "bus"),
            ({"stopovers": "1"}, "bus"),
            ({"carrier": "Учебная железная дорога"}, "train"),
            ({"transport": "bus", "stopovers": "1", "time_from": "14:00"}, "bus"),
        ):
            with self.subTest(filters=filters):
                [offer] = self.read(results, **filters)["offers"]
                self.assertEqual(offer["transport"], expected)
        self.assertEqual(self.read(results, transport="train", stopovers="1")["offers"], [])
        self.assertEqual(len(self.read(results)["offers"]), 2)

    def test_s5_a2_browser_filters_are_relevant_to_trains_and_buses(self):
        results = self.start()
        response = self.client.get(results, headers=HTML_ACCEPT)
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        for control in ("Вид транспорта", "Поезд", "Автобус", "Перевозчик", "Пересадки", "Время"):
            self.assertIn(control, html)
        for control in ("Аэропорт", "Номера", "Питание", "Туда-обратно"):
            self.assertNotIn(control, html)

    def test_s5_a3_invalid_fields_preserve_input_and_skip_partners(self):
        for changes, invalid in (
            ({"departure": ""}, "departure"),
            ({"departure": "2027-02-31"}, "departure"),
            ({"travelers": "0"}, "travelers"),
            ({"destination": ""}, "destination"),
        ):
            with self.subTest(changes=changes):
                response = self.client.post("/ground/search/", QUERY | changes, headers=JSON_ACCEPT)
                payload = self.json_response(response, 400)
                self.assertIn(invalid, payload["errors"])
                self.assertEqual(payload["values"]["origin"], QUERY["origin"])
        self.assertEqual(self.partner.requests("/alpha/search"), [])
        self.assertEqual(self.partner.requests("/beta/search"), [])

    def test_s5_a1_currency_conversion_retains_source_price(self):
        self.partner.rows["beta"][0]["cost"].update(currency="EUR", amount_minor=28_000)
        offers = self.await_results(self.start(), currency="EUR")["offers"]
        train, bus = offers
        self.assertEqual(train["transport"], "train")
        self.assertEqual(train["price"]["total_minor"], 26_367)
        self.assertEqual(train["price"]["original_total_minor"], 2_700_000)
        self.assertEqual(train["price"]["original_currency"], "RUB")
        self.assertEqual(train["price"]["rate"]["source"], RATE["source"])
        self.assertEqual(train["price"]["rate"]["published_at"], RATE["published_at"])
        self.assertEqual(bus["price"]["currency"], "EUR")
        self.assertEqual(bus["price"]["total_minor"], 28_000)

    def test_s5_a1_unverifiable_discount_is_not_displayed(self):
        self.partner.rows["alpha"][0]["discount"] = {
            "original_total_minor": 3_000_000, "rule": "percent", "percent": 10,
        }
        self.partner.rows["beta"][0]["discount"] = {"rule": "percent", "percent": 25}
        bus, train = self.await_results(self.start())["offers"]
        self.assertIsNone(bus["discount"])
        self.assertEqual(train["discount"]["original_total_minor"], 3_000_000)
        self.assertEqual(train["discount"]["percent"], 10)

    def test_s5_b1_warning_and_redirect_open_the_selected_bus(self):
        results = self.start()
        bus, _ = self.await_results(results)["offers"]
        handoff = self.offer_url(results, bus) + "handoff/"
        response = self.client.get(handoff, headers=HTML_ACCEPT)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Окончательные цену и условия подтверждает партнёр", response.content.decode())
        offered = self.read(handoff)
        self.assertEqual(offered["state"], "unsupported")
        with self.assertLogs("tps.ground_handoff", level="INFO") as events:
            redirect = self.client.post(
                handoff, {"confirmation": offered["confirmation"]}, headers=JSON_ACCEPT,
            )
        self.assertEqual(redirect.status_code, 303, redirect.content)
        self.assertEqual(urlsplit(redirect.headers["Location"]).path, "/beta/book")
        with urlopen(redirect.headers["Location"], timeout=2) as page:
            self.assertEqual(json.load(page), {"ref": ["bus-private-201"]})
        self.assertEqual(len(events.records), 1)
        self.assertEqual(self.partner.requests("/alpha/quote"), [])
        self.assertEqual(self.partner.requests("/alpha/book"), [])

    def test_s5_b1_train_price_change_requires_fresh_confirmation(self):
        results = self.start()
        _, train = self.await_results(results)["offers"]
        handoff = self.offer_url(results, train) + "handoff/"
        self.partner.quote_sequence[:] = [
            {"available": True, "offer": train_offer(2_500_000)},
            {"available": True, "offer": train_offer(2_600_000)},
            {"available": True, "offer": train_offer(2_600_000)},
        ]
        first = self.read(handoff)
        self.assertEqual(first["state"], "changed")
        self.assertEqual(first["price"]["total_minor"], 2_800_000)
        self.assertEqual(first["previous"]["total_minor"], 2_700_000)
        self.assertEqual(first["terms"]["transport"], "train")
        response = self.client.post(handoff, {"confirmation": first["confirmation"]}, headers=JSON_ACCEPT)
        conflict = self.json_response(response, 409)
        self.assertEqual(conflict["state"], "changed")
        self.assertEqual(conflict["price"]["total_minor"], 2_900_000)
        self.assertNotIn("Location", response)
        self.assertNotEqual(conflict["confirmation"], first["confirmation"])
        self.assertEqual(self.partner.requests("/alpha/book"), [])
        with self.assertLogs("tps.ground_handoff", level="INFO"):
            allowed = self.client.post(
                handoff, {"confirmation": conflict["confirmation"]}, headers=JSON_ACCEPT,
            )
        self.assertEqual(allowed.status_code, 303)
        self.assertEqual(self.partner.requests("/alpha/quote"), [{"ref": "train-private-101"}] * 3)
        with urlopen(allowed.headers["Location"], timeout=2) as page:
            self.assertEqual(json.load(page), {"ref": ["train-private-101"]})

    def test_s5_b1_sold_out_blocks_confirmed_redirect(self):
        results = self.start()
        _, train = self.await_results(results)["offers"]
        handoff = self.offer_url(results, train) + "handoff/"
        first = self.read(handoff)
        self.assertEqual(first["state"], "unchanged")
        self.partner.quote_sequence[:] = [{"available": False}]
        response = self.client.post(handoff, {"confirmation": first["confirmation"]}, headers=JSON_ACCEPT)
        sold_out = self.json_response(response, 409)
        self.assertEqual(sold_out["state"], "sold_out")
        self.assertIsNone(sold_out["confirmation"])
        self.assertNotIn("Location", response)
        self.assertEqual(self.partner.requests("/alpha/book"), [])

    def test_s5_b2_partial_failure_and_empty_retry_keep_input(self):
        self.partner.offline.add("beta")
        results = self.start()
        failed = self.await_results(results)
        self.assertEqual([source["state"] for source in failed["sources"]], ["ready", "unavailable"])
        self.assertEqual([offer["transport"] for offer in failed["offers"]], ["train"])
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

    def test_s5_b2_all_outage_is_distinct_from_empty_search(self):
        self.partner.offline.update({"alpha", "beta"})
        failed = self.await_results(self.start(), "unavailable")
        self.assertEqual(failed["offers"], [])
        self.assertIn("Партнёры временно недоступны", failed["message"])

    def test_s5_b2_other_session_cannot_access_route_or_handoff(self):
        results = self.start()
        _, train = self.await_results(results)["offers"]
        details = self.offer_url(results, train)
        other = Client()
        for path in (results, details, details + "handoff/"):
            response = other.get(path, headers=JSON_ACCEPT)
            self.assertEqual(response.status_code, 404, response.content)
            self.assertNotIn("train-private-101", response.content.decode())
        self.assertEqual(self.partner.requests("/alpha/quote"), [])
