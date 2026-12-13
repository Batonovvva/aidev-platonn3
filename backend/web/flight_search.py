"""Avia presentation and filtering over the common search store."""

from backend.web.flight_partner import FlightPartner
from backend.web.flight_pricing import comparison_currency, discounted, display_price, ordered_offers
from backend.web.partner import aware_time
from backend.web.search_sessions import SearchStore, presentation_state


SEARCHES = SearchStore()


def present_flight(choice, flight, currency, rate):
    return {
        "selection": choice.key,
        "title": flight.title,
        "partner": choice.partner.name,
        "segments": flight.segments,
        "baggage": flight.baggage,
        "stopovers": flight.stopovers,
        "duration_minutes": flight.duration_minutes,
        "fare": flight.fare,
        "cancellation": flight.cancellation,
        "updated_at": flight.updated_at,
        "price": display_price(flight.offer, currency, rate),
        "discount": discounted(flight),
    }


def presentation(search, filters, requested, rate):
    sources, results = search.snapshot()
    selected = (choice for choice in results if matches(choice.entry, filters))
    currency = comparison_currency([choice.entry for choice in results], requested, rate)
    offers = ordered_offers([present_flight(choice, choice.entry, currency, rate) for choice in selected])
    if filters.get("sort") == "time":
        offers.sort(key=lambda offer: offer["duration_minutes"])
    state, message = presentation_state(sources, offers)
    return {
        "criteria": search.criteria, "state": state, "sources": sources,
        "offers": offers, "currency": currency, "message": message,
    }


def matches(flight, filters):
    stopovers = filters.get("stopovers")
    if stopovers not in (None, "") and str(flight.stopovers) != stopovers:
        return False
    carrier = filters.get("carrier")
    if carrier and not any(segment["carrier"] == carrier for segment in flight.segments):
        return False
    airport = filters.get("airport")
    if airport and not any(
        airport.upper() in (segment["departure_airport"], segment["arrival_airport"])
        for segment in flight.segments
    ):
        return False
    if filters.get("baggage") == "included" and not flight.baggage:
        return False
    departure = aware_time(flight.segments[0]["departure_at"]).strftime("%H:%M")
    return (filters.get("time_from") or "00:00") <= departure <= (filters.get("time_to") or "23:59")


def start_search(owner, criteria, configs):
    return SEARCHES.start(owner, criteria, (FlightPartner(config) for config in configs))


def get_search(owner, key):
    return SEARCHES.get(owner, key)
