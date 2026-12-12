"""Public idea queries and links to the existing search forms."""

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
    text = {key: value.casefold() for key, value in filters.items() if key != "max_days"}
    return [
        idea_summary(idea) for idea in queryset
        if all(getattr(idea, key).casefold() == value for key, value in text.items())
    ]


def search_links(idea):
    params = idea.search_parameters
    common = {"destination": idea.destination, "idea": idea.slug}
    if "travelers" in params:
        common["travelers"] = params["travelers"]
    flight = common | {"trip": "round_trip" if params.get("return_date") else "one_way"}
    hotel = common.copy()
    for flight_key, hotel_key in (("departure", "check_in"), ("return_date", "check_out")):
        if params.get(flight_key):
            flight[flight_key] = hotel[hotel_key] = params[flight_key]
    return {"flight": page_url("flight_form", filters=flight), "hotel": page_url("hotel_form", filters=hotel)}


def idea_detail(idea):
    return idea_summary(idea) | {
        "description": idea.description, "itinerary": idea.itinerary, "images": idea.images,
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
