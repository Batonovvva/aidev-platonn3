"""HTTP transport and shared tariff normalization for the test partners."""

from datetime import datetime
from http.client import HTTPException
import json
from urllib.parse import urlencode, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from backend.app.offers import Offer
from backend.app.pricing import Charge, Money


PARTNER_ERRORS = (OSError, HTTPException, ValueError, KeyError, TypeError)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request_json(url, payload, timeout):
    headers = {"Accept": "application/json"}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    request = Request(url, data=data, headers=headers)
    with build_opener(NoRedirect()).open(request, timeout=timeout) as response:
        raw = response.read(1_048_577)
        if len(raw) > 1_048_576:
            raise ValueError("partner response too large")
        return json.loads(raw)


def printable(value, *, optional=False):
    if not isinstance(value, str) or not (value.isprintable() or optional and value == ""):
        raise ValueError("invalid text")
    if not optional and not value.strip():
        raise ValueError("empty text")
    return value


def aware_time(value):
    parsed = datetime.fromisoformat(value)
    if parsed.utcoffset() is None:
        raise ValueError("missing timezone")
    return parsed


def nonnegative(value):
    if type(value) is not int or value < 0:
        raise ValueError("invalid count")
    return value


class Partner[Entry]:
    def __init__(self, config):
        self.code = config["code"]
        self.name = config["name"]
        self.schema = config["schema"]
        self.search_url = config["search_url"]
        self.quote_url = config["quote_url"]
        self.booking_url = config["booking_url"]
        self.timeout = config["timeout_seconds"]

    def search(self, criteria) -> tuple[Entry, ...]:
        response = request_json(self.search_url, criteria, self.timeout)
        rows = response[self.search_key]
        if not isinstance(rows, list):
            raise ValueError("expected a list of offers")
        return tuple(self.normalize(row) for row in rows)

    def quote(self, previous: Entry) -> Entry | None:
        ref = previous.offer.offer_id
        response = request_json(self.quote_url, {"ref": ref}, self.timeout)
        available = response["available"]
        if type(available) is not bool:
            raise ValueError("invalid availability")
        if not available:
            return None
        entry = self.normalize(response[self.quote_key])
        if entry.offer.offer_id != ref:
            raise ValueError("quote for a different offer")
        return entry

    def destination(self, ref):
        url = urlsplit(self.booking_url)
        if url.scheme not in {"http", "https"} or not url.netloc:
            raise ValueError("invalid partner URL")
        return urlunsplit((url.scheme, url.netloc, url.path, urlencode({"ref": ref}), ""))

    def tariff(self, row):
        money = row if self.schema == "alpha" else row["cost"]
        ref = row["ref" if self.schema == "alpha" else "code"]
        return normalize_tariff(ref, money, row.get("discount"))


def normalize_tariff(ref, money, discount):
    currency = money["currency"]
    charges = tuple(
        Charge(
            printable(raw["label"]),
            None if raw["amount_minor"] is None else Money(raw["amount_minor"], currency),
            raw["mandatory"],
        )
        for raw in money["charges"]
    )
    if isinstance(discount, dict):
        discount = {key: discount.get(key) for key in ("original_total_minor", "rule", "percent")}
    else:
        discount = None
    return Offer(printable(ref), Money(money["amount_minor"], currency), charges), discount
