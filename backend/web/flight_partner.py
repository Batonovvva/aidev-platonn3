"""Normalize the two HTTP formats used by the S3 test partners."""

from dataclasses import dataclass
from datetime import datetime
import json
from urllib.parse import urlencode, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from backend.app.offers import Offer
from backend.app.pricing import Charge, Money


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request_json(url, payload, timeout):
    request = Request(
        url, data=json.dumps(payload).encode(),
        headers={"Accept": "application/json", "Content-Type": "application/json"},
    )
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


@dataclass(frozen=True)
class Flight:
    offer: Offer
    title: str
    segments: tuple[dict, ...]
    baggage: str
    stopovers: int
    duration_minutes: int
    fare: str
    cancellation: str
    updated_at: str
    discount: dict | None


class FlightPartner:
    def __init__(self, config):
        self.code = config["code"]
        self.name = config["name"]
        self.schema = config["schema"]
        self.search_url = config["search_url"]
        self.quote_url = config["quote_url"]
        self.booking_url = config["booking_url"]
        self.timeout = config["timeout_seconds"]

    def search(self, criteria):
        response = request_json(self.search_url, criteria, self.timeout)
        rows = response["flights" if self.schema == "alpha" else "results"]
        if not isinstance(rows, list):
            raise ValueError("expected a list of flights")
        return tuple(self.normalize(row) for row in rows)

    def quote(self, ref):
        response = request_json(self.quote_url, {"ref": ref}, self.timeout)
        available = response["available"]
        if type(available) is not bool:
            raise ValueError("invalid availability")
        if not available:
            return None
        flight = self.normalize(response["flight"])
        if flight.offer.offer_id != ref:
            raise ValueError("quote for a different flight")
        return flight

    def destination(self, ref):
        url = urlsplit(self.booking_url)
        if url.scheme not in {"http", "https"} or not url.netloc:
            raise ValueError("invalid partner URL")
        return urlunsplit((url.scheme, url.netloc, url.path, urlencode({"ref": ref}), ""))

    def normalize(self, row):
        money = row if self.schema == "alpha" else row["cost"]
        currency = money["currency"]
        ref = printable(row["ref" if self.schema == "alpha" else "code"])
        charges = tuple(
            Charge(
                printable(raw["label"]),
                None if raw["amount_minor"] is None else Money(raw["amount_minor"], currency),
                raw["mandatory"],
            )
            for raw in money["charges"]
        )
        segments = tuple(self.segment(segment) for segment in row["segments"])
        if not segments:
            raise ValueError("missing segments")
        aware_time(row["updated_at"])
        discount = row.get("discount")
        if isinstance(discount, dict):
            discount = {key: discount.get(key) for key in ("original_total_minor", "rule", "percent")}
        else:
            discount = None
        return Flight(
            Offer(ref, Money(money["amount_minor"], currency), charges),
            printable(row["title"]), segments, printable(row["baggage"], optional=True),
            nonnegative(row["stopovers"]), nonnegative(row["duration_minutes"]),
            printable(row["fare"]), printable(row["cancellation"], optional=True),
            row["updated_at"], discount,
        )

    @staticmethod
    def segment(row):
        departure = aware_time(row["departure_at"])
        arrival = aware_time(row["arrival_at"])
        if arrival < departure:
            raise ValueError("arrival before departure")
        return {
            "carrier": printable(row["carrier"]), "flight": printable(row["flight"]),
            "departure_airport": printable(row["departure_airport"]),
            "arrival_airport": printable(row["arrival_airport"]),
            "departure_at": row["departure_at"], "arrival_at": row["arrival_at"],
        }
