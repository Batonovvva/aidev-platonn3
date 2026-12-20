"""Public idea queries and links to the existing search forms."""

from datetime import date
import re

from django.db import OperationalError

from backend.web.metasearch import page_url
from backend.web.models import Idea


def published_ideas():
    return Idea.objects.filter(status=Idea.Status.PUBLISHED)


def idea_summary(idea):
    return {
        "slug": idea.slug, "title": idea.title, "destination": idea.destination,
        "season": idea.season, "duration_days": idea.duration_days, "theme": idea.theme,
        "author": {"name": idea.author_name, "verified_guide": idea.author_verified_guide},
        "updated_at": idea.updated_at.isoformat(),
        "budget": {"amount_minor": idea.budget_minor, "currency": idea.currency, "approximate": True},
    }


def idea_catalogue(filters):
    queryset = published_ideas().order_by("-updated_at", "slug")
    if "max_days" in filters:
        queryset = queryset.filter(duration_days__lte=filters["max_days"])
    # SQLite's default case-insensitive comparison covers ASCII only.
    query = filters.get("q", "").casefold()
    text = {key: value.casefold() for key, value in filters.items() if key not in ("max_days", "q")}
    return [
        idea_summary(idea) for idea in queryset
        if query in idea.title.casefold()
        and all(getattr(idea, key).casefold() == value for key, value in text.items())
    ]


def iso_day(value):
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        return None


def search_links(idea):
    params = idea.search_parameters if isinstance(idea.search_parameters, dict) else {}
    first_day = iso_day(params.get("departure"))
    last_day = iso_day(params.get("return_date"))
    travelers = params.get("travelers")
    common = {"destination": idea.destination, "idea": idea.slug}
    if type(travelers) is int and travelers > 0:
        common["travelers"] = travelers
    flight = common | {"trip": "one_way"}
    hotel = common.copy()
    if first_day:
        flight["departure"] = hotel["check_in"] = first_day
    if first_day and last_day and last_day >= first_day:
        flight |= {"trip": "round_trip", "return_date": last_day}
        if last_day > first_day:
            hotel["check_out"] = last_day
    return {"flight": page_url("flight_form", filters=flight), "hotel": page_url("hotel_form", filters=hotel)}


def text_items(values):
    if not isinstance(values, list):
        return []
    return [value for value in values if isinstance(value, str) and value.strip()]


def idea_detail(idea):
    images = [path for path in text_items(idea.images)
              if re.fullmatch(r"/ideas/media/[0-9a-f]{32}/", path)]
    return idea_summary(idea) | {
        "description": idea.description, "itinerary": text_items(idea.itinerary), "images": images,
        "search_links": search_links(idea),
    }


def search_idea(key):
    if not key or len(key) > 100 or not re.fullmatch(r"[-a-zA-Z0-9_]+", key):
        return None
    try:
        row = published_ideas().filter(slug=key).values("slug", "title").first()
    except OperationalError:
        return None
    if row:
        row["url"] = page_url("idea_detail", idea=row["slug"])
    return row
