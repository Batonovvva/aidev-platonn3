"""Search snapshots shared by the test web process and independent partner jobs."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from http.client import HTTPException
from secrets import token_urlsafe
from threading import Lock
from time import monotonic

from backend.web.flight_partner import Flight, FlightPartner, aware_time
from backend.web.flight_pricing import comparison_currency, discounted, display_price, ordered_offers


SEARCH_LIFETIME = 15 * 60
MAX_SEARCHES = 256
PARTNER_ERRORS = (OSError, HTTPException, ValueError, KeyError, TypeError)
WORKERS = ThreadPoolExecutor(max_workers=12, thread_name_prefix="flight-partner")
SEARCHES = {}
SEARCH_LOCK = Lock()


@dataclass(frozen=True)
class Selection:
    key: str
    partner: FlightPartner
    flight: Flight

    def present(self, currency, rate):
        flight = self.flight
        return {
            "selection": self.key,
            "title": flight.title,
            "partner": self.partner.name,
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


@dataclass
class Source:
    partner: FlightPartner
    state: str = "waiting"
    offers: tuple[Selection, ...] = ()


@dataclass
class Search:
    owner: str
    criteria: dict
    sources: tuple[Source, ...]
    expires: float
    lock: Lock = field(default_factory=Lock)

    def selection(self, key):
        with self.lock:
            for source in self.sources:
                for choice in source.offers:
                    if choice.key == key:
                        return choice
        return None

    def presentation(self, filters, requested, rate):
        with self.lock:
            sources = [{"name": source.partner.name, "state": source.state} for source in self.sources]
            results = tuple(choice for source in self.sources for choice in source.offers)
        selected = tuple(choice for choice in results if matches(choice.flight, filters))
        currency = comparison_currency([choice.flight for choice in results], requested, rate)
        offers = ordered_offers([choice.present(currency, rate) for choice in selected])
        source_states = {source["state"] for source in sources}
        message = None
        if "waiting" in source_states:
            state = "partial" if len(source_states) > 1 else "loading"
        elif "ready" not in source_states:
            state = "unavailable"
            message = "Партнёры временно недоступны. Попробуйте ещё раз через минуту"
        elif offers:
            state = "ready"
        else:
            state = "empty"
            message = (
                "Ничего не найдено. Попробуйте изменить даты, направление, "
                "число путешественников или фильтры"
            )
        return {
            "criteria": self.criteria, "state": state, "sources": sources,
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


def populate(search, source):
    try:
        choices = tuple(
            Selection(token_urlsafe(18), source.partner, flight)
            for flight in source.partner.search(search.criteria)
        )
        state = "ready"
    except PARTNER_ERRORS:
        choices, state = (), "unavailable"
    with search.lock:
        source.offers = choices
        source.state = state


def start_search(owner, criteria, configs):
    now = monotonic()
    key = token_urlsafe(18)
    search = Search(
        owner, criteria, tuple(Source(FlightPartner(config)) for config in configs),
        now + SEARCH_LIFETIME,
    )
    with SEARCH_LOCK:
        for expired in [key for key, current in SEARCHES.items() if current.expires <= now]:
            del SEARCHES[expired]
        if len(SEARCHES) >= MAX_SEARCHES:
            return None
        SEARCHES[key] = search
        for source in search.sources:
            WORKERS.submit(populate, search, source)
    return key


def get_search(owner, key):
    with SEARCH_LOCK:
        search = SEARCHES.get(key)
        if search and search.owner == owner and search.expires > monotonic():
            return search
    return None
