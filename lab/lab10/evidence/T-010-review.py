"""Reproduce S8 review cases through the Django routes and worker command."""

from datetime import datetime, timedelta

from django.core.management import call_command
from django.core.management.base import CommandError
import unittest

from test_mvp_s8_orders import SESSION_START, OrderAcceptanceTests


class ReviewCases(OrderAcceptanceTests):
    def sweep(self):
        try:
            call_command("reconcile_orders", once=True, verbosity=0)
        except CommandError as error:
            self.fail(f"Сверка без участия пользователя недоступна: {error}")

    def test_order_keeps_source_local_time_on_read(self):
        path = self.order_path()
        self.assertEqual(self.get(path)["starts_at"], SESSION_START)

    def test_booking_uses_supplier_wire_amount_field(self):
        path = self.order_path()
        self.assertEqual(self.pay(path)["status"], "confirmed")
        request, = self.partners.bookings.values()
        self.assertEqual(request.get("total_minor"), self.partners.quote["total_minor"])
        self.assertNotIn("amount_minor", request)

    def test_payment_rejects_session_started_during_quote(self):
        path = self.order_path()
        start = datetime.fromisoformat(SESSION_START)
        self.now = start - timedelta(seconds=1)
        original = self.partners.answer

        def crosses_boundary(method, route, data):
            if route == "/supplier/quote":
                self.now = start
            return original(method, route, data)

        self.partners.answer = crosses_boundary
        reply = self.post(path + "pay/", expected=409)
        self.assertNotIn("payment_url", reply)
        self.assertFalse(self.partners.payments)

    def test_worker_recovers_booking_intent_from_previous_payload(self):
        from backend.web.models import Operation

        path = self.order_path()
        key = self.start_payment(path)
        self.partners.payments[key]["status"] = "succeeded"
        original = self.partners.answer
        blocked = True

        def strict_booking(method, route, data):
            if route == "/supplier/bookings" and (blocked or "total_minor" not in data):
                return 503, {}
            return original(method, route, data)

        self.partners.answer = strict_booking
        self.assertEqual(self.post(path + "reconcile/")["status"], "checking")
        operation = Operation.objects.get(kind="booking", order__key=self.get(path)["order"])
        operation.request["amount_minor"] = operation.request.pop("total_minor")
        operation.save(update_fields=["request"])
        blocked = False
        self.sweep()
        self.assertEqual(self.get(path)["status"], "confirmed")
        self.assertEqual(list(self.partners.bookings), [str(operation.key)])

    def test_worker_confirms_order_without_browser_callback(self):
        path = self.order_path()
        key = self.start_payment(path)
        self.partners.payments[key]["status"] = "succeeded"
        self.assertEqual(self.get(path)["status"], "paying")
        self.sweep()
        self.assertEqual(self.get(path)["status"], "confirmed")
        self.assert_mail("confirmed")

    def test_worker_retries_mail_after_losing_response_to_notification(self):
        path = self.order_path()
        key = self.start_payment(path)
        self.partners.payments[key]["status"] = "succeeded"
        self.partners.drop_after_record.add("/mail")
        self.assertEqual(self.post(path + "reconcile/")["status"], "confirmed")
        self.sweep()
        self.sweep()
        attempts = [row for method, route, row in self.partners.requests
                    if route == "/mail" and method == "POST" and row["event"] == "confirmed"]
        self.assertEqual(len(attempts), 2)
        self.assertEqual(attempts[0]["key"], attempts[1]["key"])
        self.assert_mail("confirmed")


if __name__ == "__main__":
    import sys

    suite = unittest.TestSuite(ReviewCases(case) for case in (sys.argv[1:] or (
        "test_order_keeps_source_local_time_on_read",
        "test_booking_uses_supplier_wire_amount_field",
        "test_worker_confirms_order_without_browser_callback",
        "test_worker_retries_mail_after_losing_response_to_notification",
        "test_payment_rejects_session_started_during_quote",
        "test_worker_recovers_booking_intent_from_previous_payload",
    )))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(0 if result.wasSuccessful() else 1)
