"""Normalize and compare train and bus tariffs for the ground section."""

from dataclasses import dataclass

from backend.app.offers import Offer
from backend.web.flight_pricing import comparison_currency, discounted, display_price, ordered_offers
from backend.web.partner import Partner, aware_time, nonnegative, printable
from backend.web.search_sessions import SearchStore, presentation_state


TRANSPORT_LABELS = {"train": "Поезд", "bus": "Автобус"}


@dataclass(frozen=True)
class GroundTrip:
    offer: Offer
    title: str
    transport: str
    carrier: str
    segments: tuple[dict, ...]
    stopovers: int
    duration_minutes: int
    travel_class: str | None
    seat: str | None
    baggage: str
    fare: str
    cancellation: str
    updated_at: str
    discount: dict | None


class GroundPartner(Partner[GroundTrip]):
    search_key = "trips"
    quote_key = "offer"

    def normalize(self, row):
        offer, discount = self.tariff(row)
        transport = row["transport"]
        if transport not in TRANSPORT_LABELS:
            raise ValueError("invalid transport")
        raw_segments = row["segments"]
        if not isinstance(raw_segments, list) or not raw_segments:
            raise ValueError("missing segments")
        segments = tuple(self.segment(segment) for segment in raw_segments)
        travel_class = row.get("travel_class")
        seat = row.get("seat")
        aware_time(row["updated_at"])
        return GroundTrip(
            offer, printable(row["title"]), transport, printable(row["carrier"]), segments,
            nonnegative(row["stopovers"]), nonnegative(row["duration_minutes"]),
            printable(travel_class) if travel_class is not None else None,
            printable(seat) if seat is not None else None,
            printable(row["baggage"], optional=True), printable(row["fare"]),
            printable(row["cancellation"], optional=True), row["updated_at"], discount,
        )

    @staticmethod
    def segment(row):
        departure = aware_time(row["departure_at"])
        arrival = aware_time(row["arrival_at"])
        if arrival < departure:
            raise ValueError("arrival before departure")
        return {
            "origin": printable(row["origin"]), "destination": printable(row["destination"]),
            "departure_at": row["departure_at"], "arrival_at": row["arrival_at"],
        }


SEARCHES = SearchStore[GroundTrip]()


def start_search(owner, criteria, configs):
    return SEARCHES.start(owner, criteria, (GroundPartner(config) for config in configs))


def present_trip(choice, trip, currency, rate):
    return {
        "selection": choice.key, "title": trip.title, "partner": choice.partner.name,
        "transport": trip.transport, "transport_label": TRANSPORT_LABELS[trip.transport],
        "carrier": trip.carrier, "segments": trip.segments, "stopovers": trip.stopovers,
        "duration_minutes": trip.duration_minutes, "travel_class": trip.travel_class,
        "seat": trip.seat, "baggage": trip.baggage, "fare": trip.fare,
        "cancellation": trip.cancellation, "updated_at": trip.updated_at,
        "price": display_price(trip.offer, currency, rate), "discount": discounted(trip),
    }


def matches(trip, filters):
    if any(filters.get(name) and getattr(trip, name).casefold() != filters[name].strip().casefold()
           for name in ("transport", "carrier")):
        return False
    if filters.get("stopovers") and str(trip.stopovers) != filters["stopovers"]:
        return False
    departure = aware_time(trip.segments[0]["departure_at"]).strftime("%H:%M")
    return (filters.get("time_from") or "00:00") <= departure <= (filters.get("time_to") or "23:59")


def presentation(search, filters, requested, rate):
    sources, selections = search.snapshot()
    currency = comparison_currency([choice.entry for choice in selections], requested, rate)
    offers = ordered_offers([
        present_trip(choice, choice.entry, currency, rate)
        for choice in selections if matches(choice.entry, filters)
    ])
    state, message = presentation_state(sources, offers)
    return {
        "criteria": search.criteria, "state": state, "sources": sources,
        "offers": offers, "currency": currency, "message": message,
    }
