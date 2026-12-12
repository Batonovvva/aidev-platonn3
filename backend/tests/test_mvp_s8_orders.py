"""S8 acceptance through Django and separate loopback HTTP partners."""

from datetime import datetime, timedelta
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Thread
from unittest import TestCase
from urllib.parse import urlsplit

from django.conf import settings
from django.test import Client, override_settings
from django.test.utils import setup_databases, teardown_databases

from test_mvp_s3_flights import JSON_ACCEPT
from test_mvp_s7_excursions import ExcursionCatalogHttpServer


CHECKOUT = "/excursions/galata-bosphorus/checkout/"
SESSION_START = "2027-01-30T10:00:00+03:00"
BEFORE_CANCELLATION_LIMIT = datetime.fromisoformat(SESSION_START) - timedelta(hours=49)
RULES = "demo-48h-v1"
EMAIL = "traveller@example.test"
PASSWORD = "tps-excursion-fixture-only"
TOTAL_MINOR = 840_000


class OrderPartners:
    def __init__(self):
        self.quote = {
            "available": True, "total_minor": TOTAL_MINOR, "currency": "RUB",
            "rules_version": RULES,
        }
        self.booking_status = "confirmed"
        self.drop_after_record = set()
        self.requests = []
        self.payments = {}
        self.bookings = {}
        self.refunds = {}
        self.cancellations = {}
        self.mail = {}
        fixture = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                pass

            def do_GET(self):
                self.respond(None)

            def do_POST(self):
                self.respond(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))

            def respond(self, data):
                path = urlsplit(self.path).path.rstrip("/")
                fixture.requests.append((self.command, path, data))
                status, payload = fixture.answer(self.command, path, data)
                if self.command == "POST" and path in fixture.drop_after_record:
                    fixture.drop_after_record.remove(path)
                    self.close_connection = True
                    return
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
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def answer(self, method, path, data):
        if method == "POST":
            if path == "/supplier/quote":
                return 200, self.quote
            key = data["key"]
            if path == "/payments":
                url = f"http://localhost:{self.server.server_port}/payment/{key}"
                result = data | {"status": "pending", "payment_url": url}
                return 200, self.payments.setdefault(key, result)
            if path == "/supplier/bookings":
                result = data | {"status": self.booking_status}
                return 200, self.bookings.setdefault(key, result)
            if path == "/supplier/cancellations":
                return 200, self.cancellations.setdefault(key, data | {"status": "cancelled"})
            if path == "/refunds":
                return 200, self.refunds.setdefault(key, data | {"status": "succeeded"})
            if path == "/mail":
                self.mail.setdefault(key, data)
                return 200, {}
        for prefix, rows in (("/payments/", self.payments),
                             ("/supplier/bookings/", self.bookings),
                             ("/refunds/", self.refunds)):
            if method == "GET" and path.startswith(prefix):
                row = rows.get(path.removeprefix(prefix))
                return (200, row) if row is not None else (404, {})
        return 404, {}


class OrderAcceptanceTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # RED routes run before an ORM app is installed. On GREEN use Django's isolated test DB.
        if settings.DATABASES.get("default", {}).get("ENGINE") == "django.db.backends.sqlite3":
            databases = setup_databases(verbosity=0, interactive=False)
            cls.addClassCleanup(teardown_databases, databases, verbosity=0)

    def setUp(self):
        self.catalog = ExcursionCatalogHttpServer()
        self.addCleanup(self.catalog.close)
        self.partners = OrderPartners()
        self.addCleanup(self.partners.close)
        self.now = BEFORE_CANCELLATION_LIMIT
        config = override_settings(
            TPS_EXCURSION_SOURCE_URL=self.catalog.catalog_url,
            TPS_EXCURSION_CLOCK=lambda: self.now,
            TPS_ORDER_CLOCK=lambda: self.now,
            TPS_ORDER_SUPPLIER_URL=self.partners.base,
            TPS_ORDER_PAYMENT_URL=self.partners.base,
            TPS_ORDER_MAIL_URL=self.partners.base,
        )
        config.enable()
        self.addCleanup(config.disable)
        self.client = Client()
        suffix = sha256(self._testMethodName.encode()).hexdigest()[:12]
        self.email = EMAIL.replace("traveller", f"traveller-{suffix}")

    def get(self, path, expected=200, client=None):
        response = (client or self.client).get(path, headers=JSON_ACCEPT)
        self.assertEqual(response.status_code, expected, response.content[:200])
        return response.json()

    def post(self, path, data=None, expected=200, client=None):
        response = (client or self.client).post(
            path, data or {}, content_type="application/json", headers=JSON_ACCEPT,
        )
        self.assertEqual(response.status_code, expected, response.content[:200])
        return response.json()

    def register(self, email=None, client=None):
        email = email or self.email
        self.post("/account/register/", {"email": email, "password": PASSWORD}, 201, client)
        letters = [row for row in self.partners.mail.values()
                   if row["event"] == "verification" and row["to"] == email]
        self.assertEqual(len(letters), 1)
        return letters[0]["code"]

    def sign_in(self, email=None, client=None):
        email = email or self.email
        code = self.register(email, client)
        self.post("/account/verify/", {"email": email, "code": code}, client=client)
        self.post("/account/login/", {"email": email, "password": PASSWORD}, client=client)

    def checkout_data(self):
        form = self.get(CHECKOUT)
        self.assertEqual(form["rules_version"], RULES)
        token = next(slot["token"] for slot in form["sessions"] if slot["starts_at"] == SESSION_START)
        self.assertNotIn("private-session-101", json.dumps(form))
        return {"session": token, "participants": ["Первый гость", "Второй гость"],
                "accepted_rules": RULES, "checkout_key": form["checkout_key"]}

    def order_path(self):
        self.sign_in()
        order = self.post(CHECKOUT, self.checkout_data(), 201)
        return f"/orders/{order['order']}/"

    def start_payment(self, path):
        payment = self.post(path + "pay/")
        self.assertEqual(urlsplit(payment["payment_url"]).hostname, "localhost")
        key = urlsplit(payment["payment_url"]).path.rsplit("/", 1)[-1]
        return key

    def pay(self, path):
        key = self.start_payment(path)
        self.partners.payments[key]["status"] = "succeeded"
        return self.post(path + "reconcile/")

    def assert_mail(self, *expected):
        events = [row["event"] for row in self.partners.mail.values()
                  if row["to"] == self.email and row["event"] != "verification"]
        self.assertCountEqual(events, expected)

    def test_browser_can_start_checkout_from_the_excursion_card(self):
        card = self.client.get("/excursions/galata-bosphorus/")
        self.assertEqual(card.status_code, 200)
        links_to_checkout = CHECKOUT.encode() in card.content
        self.assertTrue(links_to_checkout, "Карточка не содержит ссылку на оформление")

    def test_booking_audit_records_result_without_participant_names_or_email(self):
        path = self.order_path()
        key = self.start_payment(path)
        self.partners.payments[key]["status"] = "succeeded"
        with self.assertLogs("tps.order", level="INFO") as records:
            self.assertEqual(self.post(path + "reconcile/")["status"], "confirmed")
        entries = " ".join(records.output)
        self.assertIn(path.split("/")[-2], entries)
        self.assertIn("confirmed", entries)
        for private in (self.email, PASSWORD, "Первый гость", "Второй гость"):
            self.assertNotIn(private, entries)

    def test_guest_requires_login_and_registration_verifies_address(self):
        self.get(CHECKOUT, 401)
        self.get("/orders/", 401)
        code = self.register()
        credentials = {"email": self.email, "password": PASSWORD}
        self.post("/account/login/", credentials, 403)
        self.post("/account/verify/", {"email": self.email, "code": code + "bad"}, 400)
        self.post("/account/verify/", {"email": self.email, "code": code})
        self.post("/account/verify/", {"email": self.email, "code": code}, 400)
        self.post("/account/login/", credentials)
        self.assertEqual(self.get("/orders/")["orders"], [])

    def test_checkout_validates_participants_and_consent_and_creates_once(self):
        self.sign_in()
        data = self.checkout_data()
        self.post(CHECKOUT, data | {"participants": ["Первый гость", ""]}, 400)
        self.post(CHECKOUT, data | {"participants": []}, 400)
        self.post(CHECKOUT, data | {"accepted_rules": ""}, 400)
        self.post(CHECKOUT, data | {"session": "bad-token"}, 400)
        self.assertEqual(self.get("/orders/")["orders"], [])
        order = self.post(CHECKOUT, data, 201)
        self.assertEqual(order["rules_version"], RULES)
        self.assertEqual((order["total_minor"], order["currency"]), (TOTAL_MINOR, "RUB"))
        self.assertEqual(self.post(CHECKOUT, data)["order"], order["order"])
        self.assertEqual(len(self.get("/orders/")["orders"]), 1)

    def test_supplier_price_change_requires_confirming_the_new_amount(self):
        path = self.order_path()
        self.partners.quote["total_minor"] = 900_000
        changed = self.post(path + "pay/", expected=409)
        self.assertEqual(changed["total_minor"], 900_000)
        self.assertFalse(self.partners.payments)
        self.post(path + "pay/", {"confirmation": changed["confirmation"]})
        self.assertEqual([row["amount_minor"] for row in self.partners.payments.values()], [900_000])
        self.assert_mail("changed")

    def test_sold_out_charges_nothing(self):
        path = self.order_path()
        self.partners.quote["available"] = False
        reply = self.post(path + "pay/", expected=409)
        self.assertFalse(reply.get("payment_url"))
        self.assertFalse(self.partners.payments)

    def test_payment_and_supplier_must_both_confirm(self):
        path = self.order_path()
        key = self.start_payment(path)
        still_waiting = self.post(path + "reconcile/")
        self.assertFalse(still_waiting.get("number"))
        self.assertFalse(self.partners.bookings)
        self.partners.payments[key]["status"] = "succeeded"
        result = self.post(path + "reconcile/")
        self.assertEqual(result["status"], "confirmed")
        self.assertTrue(result["number"])
        self.assertEqual(self.get(path)["number"], result["number"])
        self.assert_mail("confirmed")

    def test_wrong_payment_amount_cannot_confirm_the_order(self):
        path = self.order_path()
        key = self.start_payment(path)
        self.partners.payments[key].update(status="succeeded", amount_minor=TOTAL_MINOR - 1)
        result = self.post(path + "reconcile/")
        self.assertFalse(result.get("number"))
        self.assertFalse(self.partners.bookings)
        self.assert_mail()

    def test_payment_decline_can_retry_once_without_duplicate_order(self):
        path = self.order_path()
        original = self.start_payment(path)
        self.partners.payments[original]["status"] = "failed"
        self.assertEqual(self.post(path + "reconcile/")["status"], "payment_failed")
        second = self.start_payment(path)
        self.assertNotEqual(second, original)
        self.assertEqual(self.start_payment(path), second)
        self.assertEqual(len(self.partners.payments), 2)
        self.partners.payments[second]["status"] = "succeeded"
        self.assertEqual(self.post(path + "reconcile/")["status"], "confirmed")
        self.assertEqual(len(self.get("/orders/")["orders"]), 1)

    def test_lost_http_replies_reconcile_existing_payment_and_booking(self):
        path = self.order_path()
        self.partners.drop_after_record.update(("/payments", "/supplier/bookings"))
        self.post(path + "pay/")
        original_key, = self.partners.payments
        self.assertEqual(self.start_payment(path), original_key)
        self.partners.payments[original_key]["status"] = "succeeded"
        self.post(path + "reconcile/")
        confirmed = self.post(path + "reconcile/")
        self.assertEqual(confirmed["status"], "confirmed")
        self.assertEqual(self.get(path)["number"], confirmed["number"])
        self.assertEqual(len(self.partners.payments), 1)
        self.assertEqual(len(self.partners.bookings), 1)
        self.assert_mail("confirmed")

    def test_paid_supplier_pending_then_confirms(self):
        path = self.order_path()
        self.partners.booking_status = "pending"
        pending = self.pay(path)
        self.assertEqual(pending["status"], "checking")
        self.assertFalse(pending.get("number"))
        self.assert_mail()
        booking, = self.partners.bookings.values()
        booking["status"] = "confirmed"
        self.assertEqual(self.post(path + "reconcile/")["status"], "confirmed")
        self.assert_mail("confirmed")

    def test_paid_supplier_pending_then_fails_and_refunds_once(self):
        path = self.order_path()
        self.partners.booking_status = "pending"
        self.assertEqual(self.pay(path)["status"], "checking")
        booking, = self.partners.bookings.values()
        booking["status"] = "failed"
        self.partners.drop_after_record.add("/refunds")
        self.post(path + "reconcile/")
        result = self.post(path + "reconcile/")
        self.assertEqual(result["status"], "refunded")
        self.assertFalse(result.get("number"))
        refund, = self.partners.refunds.values()
        self.assertEqual((refund["amount_minor"], refund["currency"]), (TOTAL_MINOR, "RUB"))
        self.assert_mail("refunded")

    def test_owner_only_can_view_pay_and_cancel(self):
        path = self.order_path()
        self.pay(path)
        outsider = Client()
        self.sign_in(self.email.replace("@", "+other@"), outsider)
        self.assertEqual(self.get("/orders/", client=outsider)["orders"], [])
        self.get(path, 404, outsider)
        self.get(path + "cancel/", 404, outsider)
        self.post(path + "cancel/", {}, 404, outsider)
        self.post(path + "pay/", {}, 404, outsider)
        self.post(path + "reconcile/", {}, 404, outsider)
        self.assertFalse(self.partners.cancellations)

    def test_at_exact_limit_cancellation_previews_and_refunds_once(self):
        path = self.order_path()
        self.pay(path)
        self.now = datetime.fromisoformat(SESSION_START) - timedelta(hours=48)
        preview = self.get(path + "cancel/")
        self.assertEqual((preview["refund_minor"], preview["currency"]), (TOTAL_MINOR, "RUB"))
        self.assertFalse(self.partners.cancellations)
        self.assertFalse(self.partners.refunds)
        data = {"confirmation": preview["confirmation"]}
        self.post(path + "cancel/", data)
        self.post(path + "cancel/", data)
        refund, = self.partners.refunds.values()
        self.assertEqual((refund["amount_minor"], refund["currency"]), (TOTAL_MINOR, "RUB"))
        self.assertEqual(len(self.partners.cancellations), 1)
        self.assert_mail("confirmed", "cancelled", "refunded")

    def test_cancellation_rejects_stale_preview_and_recalculates_zero(self):
        path = self.order_path()
        self.pay(path)
        before = self.get(path + "cancel/")
        self.now = datetime.fromisoformat(SESSION_START) - timedelta(hours=48) + timedelta(seconds=1)
        self.post(path + "cancel/", {"confirmation": before["confirmation"]}, 409)
        self.assertFalse(self.partners.cancellations)
        later = self.get(path + "cancel/")
        self.assertEqual(later["refund_minor"], 0)
        self.post(path + "cancel/", {"confirmation": later["confirmation"]})
        self.assertEqual(len(self.partners.cancellations), 1)
        self.assertFalse(self.partners.refunds)
        self.assert_mail("confirmed", "cancelled")
