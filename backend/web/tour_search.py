"""Normalize and compare tour tariffs belonging to the requested group."""

from dataclasses import dataclass
from datetime import date
import re

from backend.app.offers import Offer
from backend.web.flight_pricing import comparison_currency, discounted, display_price, ordered_offers
from backend.web.partner import Partner, aware_time, nonnegative, printable
from backend.web.search_sessions import SearchStore, presentation_state


PRICE_LIMIT = re.compile(r"([0-9]+)(?:[.,]([0-9]{1,2}))?")


@dataclass(frozen=True)
class Tour:
    offer: Offer
    title: str
    start_date: str
    duration_days: int
    travelers: int
    transport: str
    accommodation: str
    hotel_category: int
    meal: str
    included_services: tuple[str, ...]
    cancellation: str
    updated_at: str
    discount: dict | None


class TourPartner(Partner[Tour]):
    search_key = "tours"
    quote_key = "offer"

    def normalize(self, row):
        offer, discount = self.tariff(row)
        included = row["included_services"]
        duration = nonnegative(row["duration_days"])
        travelers = nonnegative(row["travelers"])
        if not isinstance(included, list) or not duration or not travelers:
            raise ValueError("invalid tour package")
        aware_time(row["updated_at"])
        return Tour(
            offer, printable(row["title"]), date.fromisoformat(row["start_date"]).isoformat(),
            duration, travelers, printable(row["transport"]), printable(row["accommodation"]),
            nonnegative(row["hotel_category"]), printable(row["meal"]),
            tuple(printable(service) for service in included),
            printable(row["cancellation"], optional=True), row["updated_at"], discount,
        )

    def search(self, criteria):
        entries = super().search(criteria)
        if any(tour.travelers != criteria["travelers"] for tour in entries):
            raise ValueError("tariff for a different group")
        return tuple(
            tour for tour in entries
            if (not criteria["start_from"] or tour.start_date >= criteria["start_from"])
            and (not criteria["start_to"] or tour.start_date <= criteria["start_to"])
            and (not criteria["duration_days"] or tour.duration_days == criteria["duration_days"])
        )

    def quote(self, previous):
        result = super().quote(previous)
        if result is not None and result.travelers != previous.travelers:
            raise ValueError("quote for a different group")
        return result


SEARCHES = SearchStore[Tour]()


def start_search(owner, criteria, configs):
    return SEARCHES.start(owner, criteria, (TourPartner(config) for config in configs))


def present_tour(choice, tour, currency, rate):
    return {
        "selection": choice.key, "title": tour.title, "partner": choice.partner.name,
        "start_date": tour.start_date, "duration_days": tour.duration_days,
        "travelers": tour.travelers, "transport": tour.transport,
        "accommodation": tour.accommodation, "hotel_category": tour.hotel_category,
        "meal": tour.meal, "included_services": tour.included_services,
        "cancellation": tour.cancellation, "updated_at": tour.updated_at,
        "price": display_price(tour.offer, currency, rate), "discount": discounted(tour),
    }


def matches(tour, filters):
    if filters.get("date_from") and tour.start_date < filters["date_from"]:
        return False
    if filters.get("date_to") and tour.start_date > filters["date_to"]:
        return False
    if filters.get("meal") and tour.meal.casefold() != filters["meal"].strip().casefold():
        return False
    return all(
        str(getattr(tour, name)) == filters[name]
        for name in ("duration_days", "hotel_category") if filters.get(name)
    )


def price_limit(value, currency):
    if not value:
        return None, None
    if currency is None:
        return None, "Ценовой фильтр не применён: курс недоступен."
    matched = PRICE_LIMIT.fullmatch(value.strip())
    if matched is None:
        return None, "Укажите предельную цену с точностью до двух знаков после запятой."
    whole, fractional = matched.groups()
    try:
        return int(whole) * 100 + int((fractional or "").ljust(2, "0")), None
    except ValueError:
        return None, "Укажите меньшую предельную цену."


def matching_selections(selections, filters):
    return [choice for choice in selections if matches(choice.entry, filters)]


def presentation(search, filters, requested, rate):
    sources, selections = search.snapshot()
    selected = matching_selections(selections, filters)
    currency = comparison_currency([choice.entry for choice in selected], requested, rate)
    maximum, notice = price_limit(filters.get("max_price"), currency)
    offers = [present_tour(choice, choice.entry, currency, rate) for choice in selected]
    if maximum is not None:
        offers = [offer for offer in offers if offer["price"]["total_minor"] <= maximum]
    offers = ordered_offers(offers)
    state, message = presentation_state(sources, offers)
    return {
        "criteria": search.criteria, "state": state, "sources": sources,
        "offers": offers, "currency": currency, "message": message,
        "price_filter_notice": notice,
    }
