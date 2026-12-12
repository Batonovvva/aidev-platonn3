"""S7 guest catalogue acceptance with a separate loopback HTTP supplier."""

from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Lock, Thread
from unittest import TestCase
from urllib.parse import urlsplit

from django.test import Client, override_settings

from test_mvp_s3_flights import JSON_ACCEPT, NOW, RATE


CATALOG = "/excursions/"
HTML_ACCEPT = {"Accept": "text/html"}


def session(ref, time, amount, *, available=True, charges=()):
    return {
        "ref": ref, "starts_at": time, "available": available,
        "updated_at": "2027-01-29T10:50:00Z", "currency": "RUB",
        "amount_minor": amount, "charges": list(charges),
    }


def excursions():
    galata = {
        "slug": "galata-bosphorus", "ref": "private-excursion-101",
        "title": "Стамбул: Галата и Босфор", "country": "Турция", "city": "Стамбул",
        "organizer": "Гид Стамбула", "language": "Русский", "format": "Пешая",
        "duration_minutes": 180, "description": "Прогулка по Галате и набережной Босфора",
        "program": ["Галатская башня", "Набережная Босфора"],
        "meeting_point": "Галатская башня", "restrictions": ["Участники старше 6 лет"],
        "included_services": ["Сопровождение гида"], "cancellation": "100 % за 48 часов",
        "sessions": [
            session("private-session-102", "2027-01-30T14:00:00+03:00", 420_000),
            session("private-session-101", "2027-01-30T10:00:00+03:00", 400_000, charges=(
                {"label": "Обязательный сбор", "amount_minor": 20_000, "mandatory": True},
                {"label": "Входной билет", "amount_minor": None, "mandatory": False},
            )),
        ],
    }
    bazaar = galata | {
        "slug": "bazaar-coffee", "ref": "private-excursion-102",
        "title": "Стамбул: базар и кофейни", "duration_minutes": 150,
        "sessions": [session("private-session-201", "2027-01-31T11:00:00+03:00", 310_000)],
    }
    sunset = galata | {
        "slug": "bosphorus-sunset", "ref": "private-excursion-103",
        "title": "Стамбул: Босфор на закате", "organizer": "Босфор-тур",
        "format": "Морская", "duration_minutes": 120,
        "sessions": [session("private-session-301", "2027-01-30T18:30:00+03:00", 560_000)],
    }
    return [galata, bazaar, sunset]


class ExcursionCatalogHttpServer:
    def __init__(self):
        self.rows = excursions()
        self.requests = []
        self.offline = False
        self.lock = Lock()
        fixture = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                pass

            def do_GET(self):
                path = urlsplit(self.path).path.rstrip("/")
                with fixture.lock:
                    fixture.requests.append(path)
                    if fixture.offline:
                        status, payload = 503, {"debug": "private-upstream-error"}
                    elif path == "/catalog":
                        status, payload = 200, {"excursions": fixture.rows}
                    else:
                        item = next((row for row in fixture.rows
                                     if path == f"/catalog/{row['slug']}"), None)
                        status, payload = (200, item) if item else (404, {})
                raw = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = Thread(target=self.server.serve_forever,
                             kwargs={"poll_interval": 0.02}, daemon=True)
        self.thread.start()
        self.catalog_url = f"http://127.0.0.1:{self.server.server_port}/catalog"

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()


class ExcursionCatalogAcceptanceTests(TestCase):
    def setUp(self):
        self.supplier = ExcursionCatalogHttpServer()
        self.addCleanup(self.supplier.close)
        config = override_settings(
            TPS_EXCURSION_SOURCE_URL=self.supplier.catalog_url,
            TPS_EXCURSION_CLOCK=lambda: NOW,
            TPS_FLIGHT_RATE=RATE,
            TPS_FLIGHT_CLOCK=lambda: NOW,
        )
        config.enable()
        self.addCleanup(config.disable)
        self.client = Client()

    def json_response(self, response, status):
        self.assertEqual(response.status_code, status, response.content[:200])
        return response.json()

    def catalog(self, status=200, **filters):
        return self.json_response(self.client.get(CATALOG, filters, headers=JSON_ACCEPT), status)

    def card(self, slug="galata-bosphorus", status=200, **filters):
        return self.json_response(self.client.get(f"{CATALOG}{slug}/", filters, headers=JSON_ACCEPT), status)

    def test_s7_a1_guest_catalog_shows_public_summary_and_nearest_session(self):
        payload = self.catalog()
        self.assertEqual(payload["state"], "ready")
        self.assertEqual(len(payload["excursions"]), 3)
        galata = next(item for item in payload["excursions"] if item["slug"] == "galata-bosphorus")
        self.assertEqual(galata["title"], "Стамбул: Галата и Босфор")
        self.assertEqual(galata["organizer"], "Гид Стамбула")
        self.assertEqual(galata["language"], "Русский")
        self.assertEqual(galata["duration_minutes"], 180)
        self.assertEqual(galata["next_session"], "2027-01-30T10:00:00+03:00")
        self.assertEqual(galata["price"]["total_minor"], 420_000)
        self.assertIn("/catalog", self.supplier.requests)

    def test_s7_a1_browser_catalog_shows_relevant_controls(self):
        response = self.client.get(CATALOG, headers=HTML_ACCEPT)
        self.assertEqual(response.status_code, 200, response.content)
        html = response.content.decode()
        for label in ("Экскурсии", "Страна", "Город", "Дата", "Язык", "Формат", "Длительность",
                      "Цена", "Применить", "Сбросить фильтры", "Стамбул: Галата и Босфор", "Подробнее"):
            self.assertIn(label, html)
        self.assertNotIn("Найти билеты", html)
        self.assertNotIn("Номера", html)

    def test_s7_a1_city_and_country_filters_match_without_case(self):
        for filters in ({"city": "стамбул"}, {"country": "ТУРЦИЯ"}, {"country": "Турция", "city": "Стамбул"}):
            self.assertEqual(len(self.catalog(**filters)["excursions"]), 3)
        self.assertEqual(self.catalog(city="Москва")["state"], "empty")
        self.assertEqual(self.catalog(country="Россия")["excursions"], [])

    def test_s7_a2_filters_work_independently_and_in_combination(self):
        for filters, expected in (
            ({"date": "2027-01-31"}, {"bazaar-coffee"}),
            ({"language": "Русский"}, {"galata-bosphorus", "bazaar-coffee", "bosphorus-sunset"}),
            ({"language": "Английский"}, set()),
            ({"format": "Морская"}, {"bosphorus-sunset"}),
            ({"max_duration_minutes": "150"}, {"bazaar-coffee", "bosphorus-sunset"}),
            ({"max_price": "4200"}, {"bazaar-coffee", "galata-bosphorus"}),
            ({"date": "2027-01-30", "language": "русский", "format": "пешая",
              "max_duration_minutes": "180", "max_price": "5000"}, {"galata-bosphorus"}),
        ):
            with self.subTest(filters=filters):
                actual = self.catalog(**filters)
                self.assertEqual({row["slug"] for row in actual["excursions"]}, expected)
        self.assertEqual(len(self.catalog()["excursions"]), 3)

    def test_s7_a2_date_filter_uses_local_session_date(self):
        self.supplier.rows[0]["sessions"] = [
            session("private-session-midnight", "2027-01-31T00:25:00+03:00", 420_000),
        ]
        rows = self.catalog(date="2027-01-31")["excursions"]
        galata = next(row for row in rows if row["slug"] == "galata-bosphorus")
        self.assertEqual(galata["next_session"], "2027-01-31T00:25:00+03:00")
        other = self.catalog(date="2027-01-30")["excursions"]
        self.assertNotIn("galata-bosphorus", {row["slug"] for row in other})

    def test_s7_a3_card_shows_program_location_terms_and_all_sessions(self):
        card = self.card()
        original = self.supplier.rows[0]
        for field in ("description", "program", "meeting_point", "organizer", "language",
                      "restrictions", "included_services", "cancellation"):
            self.assertEqual(card[field], original[field])
        self.assertEqual([item["starts_at"] for item in card["sessions"]], [
            "2027-01-30T10:00:00+03:00", "2027-01-30T14:00:00+03:00",
        ])
        self.assertIn("/catalog/galata-bosphorus", self.supplier.requests)
        response = self.client.get(f"{CATALOG}galata-bosphorus/", headers=HTML_ACCEPT)
        self.assertEqual(response.status_code, 200, response.content)
        html = response.content.decode()
        for label in ("Программа", "Галатская башня", "Набережная Босфора", "Гид Стамбула",
                      "Русский", "Участники старше 6 лет", "Сопровождение гида", "100 % за 48 часов",
                      "10:00", "14:00", "за человека"):
            self.assertIn(label, html)
        self.assertNotIn("Продолжить к оплате", html)

    def test_s7_a3_known_mandatory_fee_and_unknown_extra_are_separate(self):
        first = self.card()["sessions"][0]
        price = first["price"]
        self.assertEqual(price["currency"], "RUB")
        self.assertEqual(price["total_minor"], 420_000)
        self.assertEqual(price["included"], [{"label": "Обязательный сбор", "amount_minor": 20_000}])
        self.assertEqual(price["additional"], [{"label": "Входной билет", "amount_minor": None}])
        self.assertEqual(first["updated_at"], "2027-01-29T10:50:00Z")
        html = self.client.get(f"{CATALOG}galata-bosphorus/", headers=HTML_ACCEPT).content.decode()
        self.assertIn("Входной билет", html)
        self.assertIn("сумма неизвестна", html)

    def test_s7_b1_catalog_and_card_distinguish_absent_sessions(self):
        self.supplier.rows[0]["sessions"] = []
        galata = next(row for row in self.catalog()["excursions"] if row["slug"] == "galata-bosphorus")
        self.assertIsNone(galata["next_session"])
        self.assertIsNone(galata["price"])
        self.assertEqual(self.card()["sessions"], [])
        response = self.client.get(f"{CATALOG}galata-bosphorus/", headers=HTML_ACCEPT)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Нет доступных сеансов", response.content.decode())
        self.assertNotIn("galata-bosphorus", {row["slug"] for row in self.catalog(date="2027-01-30")["excursions"]})

    def test_s7_b1_nearest_available_session_excludes_past_and_sold_out(self):
        self.supplier.rows[0]["sessions"].append(
            session("private-session-sold-out", "2027-01-30T12:30:00+03:00", 1, available=False)
        )
        clock = datetime(2027, 1, 30, 8, 0, tzinfo=timezone.utc)
        with override_settings(TPS_EXCURSION_CLOCK=lambda: clock):
            galata = next(row for row in self.catalog()["excursions"] if row["slug"] == "galata-bosphorus")
        self.assertEqual(galata["next_session"], "2027-01-30T14:00:00+03:00")
        self.assertEqual(galata["price"]["total_minor"], 420_000)

    def test_s7_b1_outage_retries_with_same_filters_and_empty_is_success(self):
        filters = {"city": "Стамбул", "date": "2027-01-30", "format": "Пешая"}
        self.supplier.offline = True
        failed = self.catalog(status=503, **filters)
        self.assertEqual(failed["state"], "unavailable")
        self.assertEqual({field: failed["filters"][field] for field in filters}, filters)
        self.assertEqual(failed["excursions"], [])
        response = self.client.get(CATALOG, filters, headers=HTML_ACCEPT)
        self.assertEqual(response.status_code, 503)
        self.assertIn("Повторить", response.content.decode())
        self.supplier.offline = False
        self.assertEqual([row["slug"] for row in self.catalog(**filters)["excursions"]],
                         ["galata-bosphorus"])
        self.supplier.rows.clear()
        empty = self.catalog(**filters)
        self.assertEqual(empty["state"], "empty")
        self.assertEqual(empty["excursions"], [])

    def test_s7_b2_filter_uses_rounded_per_person_price_in_display_currency(self):
        filters = {"city": "Стамбул", "format": "Пешая", "date": "2027-01-30", "currency": "EUR"}
        [galata] = self.catalog(**filters, max_price="41.02")["excursions"]
        self.assertEqual(galata["price"]["total_minor"], 4_102)
        self.assertEqual(galata["price"]["currency"], "EUR")
        self.assertEqual(galata["price"]["original_total_minor"], 420_000)
        self.assertEqual(galata["price"]["rate"]["source"], RATE["source"])
        self.assertEqual(self.catalog(**filters, max_price="41.01")["excursions"], [])

    def test_s7_b2_expired_rate_preserves_source_prices_and_reports_filter(self):
        self.supplier.rows[1]["sessions"][0].update(currency="EUR", amount_minor=3_000)
        expired = datetime.fromisoformat(RATE["expires_at"])
        with override_settings(TPS_FLIGHT_CLOCK=lambda: expired):
            result = self.catalog(currency="EUR", max_price="1")
            detail = self.card(currency="EUR")
        self.assertIsNone(result["currency"])
        self.assertEqual({row["price"]["currency"] for row in result["excursions"]}, {"RUB", "EUR"})
        self.assertIn("курс", result["price_filter_notice"].lower())
        self.assertEqual(detail["sessions"][0]["price"]["currency"], "RUB")

    def test_s7_b2_only_verifiable_session_discount_is_visible(self):
        self.supplier.rows[0]["sessions"][1]["discount"] = {
            "original_total_minor": 500_000, "rule": "percent", "percent": 16,
        }
        self.supplier.rows[0]["sessions"][0]["discount"] = {"rule": "percent", "percent": 16}
        early, late = self.card()["sessions"]
        self.assertEqual(early["discount"]["percent"], 16)
        self.assertEqual(early["discount"]["original_total_minor"], 500_000)
        self.assertIsNone(late["discount"])

    def test_s7_b3_plain_public_not_found_and_sanitized_errors(self):
        self.card(slug="missing-excursion", status=404)
        self.supplier.offline = True
        for response in (
            self.client.get(CATALOG, headers=JSON_ACCEPT),
            self.client.get(f"{CATALOG}galata-bosphorus/", headers=HTML_ACCEPT),
        ):
            self.assertEqual(response.status_code, 503)
            self.assertNotIn("private-upstream-error", response.content.decode())
            self.assertNotIn("Traceback", response.content.decode())

    def test_s7_b3_internal_supplier_refs_never_appear_in_guest_responses(self):
        for path in (CATALOG, f"{CATALOG}galata-bosphorus/"):
            for headers in (JSON_ACCEPT, HTML_ACCEPT):
                response = self.client.get(path, headers=headers)
                self.assertEqual(response.status_code, 200)
                body = response.content.decode()
                self.assertNotIn("private-excursion-", body)
                self.assertNotIn("private-session-", body)
                self.assertNotIn(self.supplier.catalog_url, body)
