"""Read and present public excursion data without exposing supplier references."""

from dataclasses import dataclass
from datetime import datetime
import re
from urllib.parse import quote

from backend.app.offers import Offer
from backend.web.flight_pricing import comparison_currency, discounted, display_price, price_limit
from backend.web.partner import aware_time, nonnegative, normalize_tariff, printable, request_json


PUBLIC_SLUG = re.compile(r"[-a-zA-Z0-9_]+")


class InvalidPublicKey(ValueError):
    """The source violated the public excursion identity contract."""


@dataclass(frozen=True)
class Session:
    offer: Offer
    starts_at: datetime
    available: bool
    updated_at: str
    discount: dict | None


@dataclass(frozen=True)
class Excursion:
    slug: str
    supplier_ref: str
    title: str
    country: str
    city: str
    organizer: str
    language: str
    format: str
    duration_minutes: int
    description: str
    program: tuple[str, ...]
    meeting_point: str
    restrictions: tuple[str, ...]
    included_services: tuple[str, ...]
    cancellation: str
    sessions: tuple[Session, ...]


def normalized_list(values, item):
    if not isinstance(values, list):
        raise ValueError("expected a list from catalogue source")
    return tuple(item(value) for value in values)


def read_session(row):
    offer, discount = normalize_tariff(row["ref"], row, row.get("discount"))
    starts_at = aware_time(row["starts_at"])
    aware_time(row["updated_at"])
    available = row["available"]
    if type(available) is not bool:
        raise ValueError("invalid session availability")
    return Session(offer, starts_at, available, row["updated_at"], discount)


def read_excursion(row):
    slug = printable(row["slug"])
    if not PUBLIC_SLUG.fullmatch(slug):
        raise InvalidPublicKey("invalid public excursion key")
    sessions = normalized_list(row["sessions"], read_session)
    supplier_ref = printable(row["ref"])
    private_refs = (supplier_ref, *(session.offer.offer_id for session in sessions))
    if any(slug.casefold() == ref.casefold() for ref in private_refs):
        raise InvalidPublicKey("supplier reference used as public key")
    return Excursion(
        slug=slug, supplier_ref=supplier_ref, title=printable(row["title"]),
        country=printable(row["country"]), city=printable(row["city"]),
        organizer=printable(row["organizer"]), language=printable(row["language"]),
        format=printable(row["format"]), duration_minutes=nonnegative(row["duration_minutes"]),
        description=printable(row["description"]), program=normalized_list(row["program"], printable),
        meeting_point=printable(row["meeting_point"]),
        restrictions=normalized_list(row["restrictions"], printable),
        included_services=normalized_list(row["included_services"], printable),
        cancellation=printable(row["cancellation"]),
        sessions=tuple(sorted(sessions, key=lambda session: session.starts_at)),
    )


class ExcursionSource:
    def __init__(self, base_url, timeout):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def catalogue(self):
        data = request_json(self.base_url, None, self.timeout)
        return normalized_list(data["excursions"], read_excursion)

    def excursion(self, slug):
        data = request_json(f"{self.base_url}/{quote(slug, safe='')}", None, self.timeout)
        excursion = read_excursion(data)
        if excursion.slug != slug:
            raise InvalidPublicKey("source returned a different excursion")
        return excursion


def upcoming(item, filters, now):
    return [
        session for session in item.sessions
        if session.starts_at >= now
        and (not filters.get("date") or session.starts_at.date().isoformat() == filters["date"])
    ]


def matches(item, filters):
    if any(filters.get(name) and getattr(item, name).casefold() != filters[name].strip().casefold()
           for name in ("country", "city", "language", "format")):
        return False
    maximum = filters.get("max_duration_minutes")
    return not maximum or item.duration_minutes <= int(maximum)


def public_summary(item):
    return {
        "slug": item.slug, "title": item.title, "country": item.country, "city": item.city,
        "organizer": item.organizer, "language": item.language, "format": item.format,
        "duration_minutes": item.duration_minutes,
    }


def session_payload(session, currency, rate):
    return {
        "starts_at": session.starts_at.isoformat(),
        "available": session.available,
        "updated_at": session.updated_at,
        "price": display_price(session.offer, currency, rate) if session.available else None,
        "discount": discounted(session) if session.available else None,
    }


def results(items, filters, requested, rate, now):
    candidates = [
        (item, [session for session in upcoming(item, filters, now) if session.available])
        for item in items if matches(item, filters)
    ]
    currency = comparison_currency(
        (session for _, sessions in candidates for session in sessions), requested, rate,
    )
    price_filter = filters.get("max_price")
    maximum, notice = price_limit(price_filter, requested)
    requires_session = bool(filters.get("date")) or maximum is not None
    if maximum is not None and currency is None:
        maximum, notice = price_limit(price_filter, None)
    rows = []
    for item, sessions in candidates:
        prices = [session_payload(session, currency, rate) for session in sessions]
        if maximum is not None:
            prices = [session for session in prices if session["price"]["total_minor"] <= maximum]
        if requires_session and not prices:
            continue
        first = prices[0] if prices else None
        rows.append({
            **public_summary(item),
            "next_session": first["starts_at"] if first else None,
            "price": first["price"] if first else None,
            "discount": first["discount"] if first else None,
        })
    return {
        "state": "ready" if rows else "empty",
        "filters": filters, "currency": currency, "excursions": rows, "price_filter_notice": notice,
    }


def details(item, filters, requested, rate, now, original_prices=False):
    sessions = upcoming(item, filters, now)
    currency = None if original_prices else comparison_currency(
        (session for session in sessions if session.available), requested, rate,
    )
    return {
        **public_summary(item),
        "description": item.description, "program": item.program,
        "meeting_point": item.meeting_point, "restrictions": item.restrictions,
        "included_services": item.included_services, "cancellation": item.cancellation,
        "sessions": [session_payload(session, currency, rate) for session in sessions],
    }
