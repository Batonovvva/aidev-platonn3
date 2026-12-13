"""Synthetic payment, supplier and mailbox state for the loopback partner process."""

import json
from os import O_APPEND, O_CREAT, O_WRONLY, fdopen, open as open_fd
from threading import Lock
from uuid import UUID

from django.utils.html import format_html

from backend.web.excursion_demo import demo_excursions


WRITE_ROUTES = {
    "/supplier/bookings": "confirmed",
    "/supplier/cancellations": "cancelled",
    "/payments": "pending",
    "/refunds": "succeeded",
    "/mail": "accepted",
}


class OrderDemo:
    def __init__(self, scenario, port, mail_spool=None):
        self.scenario = scenario
        self.port = port
        self.mail_spool = mail_spool
        self.lock = Lock()
        self.rows = {route: {} for route in WRITE_ROUTES}

    def post(self, path, values):
        if path == "/supplier/quote":
            return self.quote(values)
        if path not in WRITE_ROUTES:
            return 404, {}
        key = str(UUID(values["key"]))
        status = WRITE_ROUTES[path]
        with self.lock:
            if key in self.rows[path]:
                return 200, {} if path == "/mail" else self.rows[path][key]
            if path == "/supplier/bookings":
                if self.scenario == "booking-failed":
                    status = "failed"
                _, accepted = self.quote(values | {"participants_count": len(values["participants"])})
                if not accepted.get("available") or any(accepted[field] != values[field]
                                                         for field in ("total_minor", "currency", "rules_version")):
                    status = "failed"
            if path == "/supplier/cancellations":
                booking = self.rows["/supplier/bookings"].get(values["booking_key"])
                if not booking or booking["status"] != "confirmed":
                    return 409, {}
            if path == "/refunds":
                attempted = self.rows["/payments"].get(values["payment_key"])
                if (not attempted or attempted["status"] != "succeeded"
                        or attempted["amount_minor"] < values["amount_minor"]
                        or attempted["currency"] != values["currency"]):
                    return 409, {}
            row = values | {"status": status, "key": key}
            if path == "/payments":
                row["payment_url"] = f"http://localhost:{self.port}/payment/{key}"
            if path == "/mail" and self.mail_spool:
                with fdopen(open_fd(self.mail_spool, O_CREAT | O_WRONLY | O_APPEND, 0o600), "a") as spool:
                    spool.write(json.dumps(row, ensure_ascii=False) + "\n")
            self.rows[path][key] = row
            return 200, row if path != "/mail" else {"status": status}

    def get(self, path):
        collection, _, key = path.rpartition("/")
        if collection == "/mail":
            return 404, {}
        with self.lock:
            row = self.rows.get(collection, {}).get(key)
            return (200, dict(row)) if row else (404, {})

    def quote(self, values):
        count = values["participants_count"]
        if type(count) is not int or not 1 <= count <= 30:
            return 400, {}
        for item in demo_excursions(sold_out=self.scenario == "sold-out"):
            if item["ref"] != values["excursion_ref"]:
                continue
            for slot in item["sessions"]:
                if slot["ref"] != values["session_ref"] or not slot["available"]:
                    continue
                total = slot["amount_minor"] + sum(
                    charge["amount_minor"] for charge in slot["charges"]
                    if charge["mandatory"] and charge["amount_minor"] is not None
                )
                if self.scenario == "changed-price":
                    total += 10_000
                return 200, {"available": True, "total_minor": total * count,
                             "currency": slot["currency"], "rules_version": "demo-48h-v1"}
        return 200, {"available": False}

    def settle(self, key, status):
        if status not in {"succeeded", "failed"}:
            return False
        with self.lock:
            row = self.rows["/payments"].get(key)
            if row is None:
                return False
            if row["status"] == "pending":
                row["status"] = status
            return True

    def payment_page(self, key):
        status, row = self.get(f"/payments/{key}")
        if status == 404:
            return 404, b"Payment not found"
        money, remainder = divmod(row["amount_minor"], 100)
        controls = ""
        if row["status"] == "pending":
            controls = format_html(
                '<form method="post" action="/payment/{}/">'
                '<button name="result" value="succeeded">Смоделировать успех</button> '
                '<button name="result" value="failed">Смоделировать отказ</button></form>', key)
        labels = {"pending": "Ожидает решения", "succeeded": "Оплата прошла", "failed": "Оплата отклонена"}
        body = format_html(
            '<!doctype html><html lang="ru"><meta charset="utf-8"><title>Учебная оплата</title>'
            '<h1>Учебная страница оплаты</h1><p>{}.{} {}</p><p>{}</p>{}'
            '<p>После выбора вернитесь к заказу в TPS и проверьте статус.</p></html>',
            money, str(remainder).zfill(2), row["currency"], labels[row["status"]], controls,
        )
        return 200, str(body).encode()
