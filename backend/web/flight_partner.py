"""Normalize the two HTTP formats used by the Avia test partners."""

from dataclasses import dataclass

from backend.app.offers import Offer
from backend.web.partner import Partner, aware_time, nonnegative, printable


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


class FlightPartner(Partner[Flight]):
    quote_key = "flight"

    @property
    def search_key(self):
        return "flights" if self.schema == "alpha" else "results"

    def normalize(self, row):
        offer, discount = self.tariff(row)
        segments = tuple(self.segment(segment) for segment in row["segments"])
        if not segments:
            raise ValueError("missing segments")
        aware_time(row["updated_at"])
        return Flight(
            offer,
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
