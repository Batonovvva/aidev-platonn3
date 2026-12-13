"""Reproduce the outstanding M-2 case with no final supplier response."""

from datetime import timedelta
import unittest

from django.core.management import call_command

from test_mvp_s8_orders import OrderAcceptanceTests


class DeadlineCase(OrderAcceptanceTests):
    def test_paid_order_should_reach_a_terminal_state_when_supplier_stays_pending(self):
        path = self.order_path()
        self.partners.booking_status = "pending"
        self.assertEqual(self.pay(path)["status"], "checking")
        self.now += timedelta(minutes=16)
        call_command("reconcile_orders", once=True, verbosity=0)
        self.assertIn(self.get(path)["status"], ("confirmed", "refunded"))


if __name__ == "__main__":
    suite = unittest.TestSuite([DeadlineCase(
        "test_paid_order_should_reach_a_terminal_state_when_supplier_stays_pending",
    )])
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(0 if result.wasSuccessful() else 1)
