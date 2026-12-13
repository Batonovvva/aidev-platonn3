"""One loopback backup-and-restore drill with a confirmed synthetic order."""

from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from time import perf_counter
import unittest

from test_mvp_s8_orders import PASSWORD, OrderAcceptanceTests

from django.db import connection
from backend.web.models import Account, Order


class RecoveryCase(OrderAcceptanceTests):
    def test_restore_confirmed_order_and_check_password_storage(self):
        path = self.order_path()
        result = self.pay(path)
        self.assertEqual(result["status"], "confirmed")
        orders = list(Order.objects.order_by("pk").values_list("number", "status", "total_minor", "currency"))
        self.assertEqual(len(orders), 1)
        self.assertEqual(orders[0][0], result["number"])
        account = Account.objects.get(email=self.email)
        peer = Account.objects.create_user(email="recovery-peer@example.test", password=PASSWORD)
        algorithm, count, salt, _ = account.password.split("$")
        self.assertEqual(algorithm, "pbkdf2_sha256")
        self.assertGreaterEqual(int(count), 600_000)
        self.assertTrue(salt)
        self.assertNotEqual(peer.password.split("$")[2], salt)
        self.assertTrue(account.check_password(PASSWORD))
        self.assertNotEqual(account.password, PASSWORD)

        started = perf_counter()
        with TemporaryDirectory(prefix="tps-s10-recovery-") as directory:
            saved = Path(directory) / "backup.sqlite3"
            restored = Path(directory) / "restored.sqlite3"
            with sqlite3.connect(saved) as backup:
                connection.connection.backup(backup)
                with sqlite3.connect(restored) as target:
                    backup.backup(target)
                    self.assertEqual(target.execute("PRAGMA integrity_check").fetchone(), ("ok",))
                    self.assertEqual(target.execute(
                        "SELECT number, status, total_minor, currency FROM web_order ORDER BY id"
                    ).fetchall(), orders)
                    self.assertEqual(target.execute("SELECT COUNT(*) FROM web_operation").fetchone(), (2,))
                    self.assertEqual(target.execute(
                        "SELECT COUNT(*) FROM web_orderevent WHERE result = 'confirmed'"
                    ).fetchone(), (1,))
        print(f"PASS one synthetic order restored with operations and audit in {perf_counter() - started:.3f} s")
        print(f"PASS password hash {algorithm}, iterations {count}, distinct salt per account")


if __name__ == "__main__":
    suite = unittest.TestSuite([RecoveryCase("test_restore_confirmed_order_and_check_password_storage")])
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(0 if result.wasSuccessful() else 1)
