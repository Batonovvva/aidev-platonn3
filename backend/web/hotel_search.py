"""Normalize and compare hotel tariffs without guessing property identity."""

from dataclasses import dataclass
import json
import re
from sys import float_info

from django.utils.crypto import salted_hmac

from backend.app.offers import Offer
from backend.web.flight_pricing import comparison_currency, discounted, display_price, ordered_offers
from backend.web.partner import Partner, aware_time, printable
from backend.web.search_sessions import SearchStore, presentation_state


HOTEL_PHOTO = re.compile(r"/hotels/photos/[a-z0-9-]+\.jpg", re.ASCII)


@dataclass(frozen=True)
class Hotel:
    ref: str
    title: str
    address: str
    photos: tuple[str, ...]
    amenities: tuple[str, ...]
    rating: float | None

    def present(self):
        return {
            "title": self.title, "address": self.address, "photos": self.photos,
            "amenities": self.amenities, "rating": self.rating,
        }


@dataclass(frozen=True)
class HotelTariff:
    hotel: Hotel
    offer: Offer
    room_type: str
    meal: str
    cancellation: str
    updated_at: str
    discount: dict | None


class HotelPartner(Partner[HotelTariff]):
    search_key = "hotels"
    quote_key = "offer"

    def normalize(self, row):
        offer, discount = self.tariff(row)
        raw_hotel = row["hotel"]
        photo_urls = raw_hotel["photos"]
        amenities = raw_hotel["amenities"]
        if not isinstance(photo_urls, list) or not isinstance(amenities, list):
            raise ValueError("invalid hotel photos or amenities")
        photos = tuple(photo for photo in photo_urls
                       if isinstance(photo, str) and HOTEL_PHOTO.fullmatch(photo))
        raw_rating = raw_hotel.get("rating")
        valid_rating = type(raw_rating) in (float, int) and 0 <= raw_rating <= float_info.max
        rating = raw_rating if valid_rating else None
        address = raw_hotel.get("address") or raw_hotel["district"]
        hotel = Hotel(
            printable(raw_hotel["ref"]), printable(raw_hotel["title"]), printable(address),
            photos, tuple(printable(item) for item in amenities), rating,
        )
        aware_time(row["updated_at"])
        return HotelTariff(
            hotel, offer, printable(row["room_type"]), printable(row["meal"]),
            printable(row["cancellation"], optional=True), row["updated_at"], discount,
        )

    def quote(self, previous):
        result = super().quote(previous)
        if result is not None and result.hotel.ref != previous.hotel.ref:
            raise ValueError("quote for a different hotel")
        return result


SEARCHES = SearchStore[HotelTariff]()


def start_search(owner, criteria, configs):
    return SEARCHES.start(owner, criteria, (HotelPartner(config) for config in configs))


def present_tariff(choice, tariff, currency, rate):
    return {
        "selection": choice.key, "partner": choice.partner.name,
        "hotel_title": tariff.hotel.title, "room_type": tariff.room_type,
        "meal": tariff.meal, "cancellation": tariff.cancellation,
        "updated_at": tariff.updated_at, "price": display_price(tariff.offer, currency, rate),
        "discount": discounted(tariff),
    }


def hotel_key(search_key, choice, identities):
    source_and_ref = (choice.partner.code, choice.entry.hotel.ref)
    canonical_id = identities.get(source_and_ref)
    identity = ["catalog", canonical_id] if canonical_id is not None else ["partner", *source_and_ref]
    return salted_hmac("tps.hotel-group", json.dumps([search_key, *identity])).hexdigest()


def matches(tariff, filters):
    return all(
        getattr(tariff, field).casefold() == filters[field].casefold()
        for field in ("meal", "room_type") if filters.get(field)
    )


def presentation(search, search_key, identities, filters, requested, rate):
    sources, selections = search.snapshot()
    currency = comparison_currency([choice.entry for choice in selections], requested, rate)
    hotels, hotel_keys, offers = {}, {}, []
    for choice in selections:
        if not matches(choice.entry, filters):
            continue
        key = hotel_key(search_key, choice, identities)
        hotel_keys[choice.key] = key
        metadata = choice.entry.hotel.present()
        if key not in hotels:
            hotels[key] = {"hotel": key, **metadata, "offers": []}
        else:
            group = hotels[key]
            if group["rating"] is None:
                group["rating"] = metadata["rating"]
            if not group["photos"]:
                group["photos"] = metadata["photos"]
        offers.append(present_tariff(choice, choice.entry, currency, rate))

    ordered = {}
    for offer in ordered_offers(offers):
        key = hotel_keys[offer["selection"]]
        group = hotels[key]
        group["offers"].append(offer)
        ordered[key] = group
    state, message = presentation_state(sources, ordered)
    return {
        "criteria": search.criteria, "state": state, "sources": sources,
        "hotels": list(ordered.values()), "currency": currency, "message": message,
    }
