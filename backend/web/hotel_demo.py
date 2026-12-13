"""Synthetic hotel catalog for the loopback partner service."""

from datetime import date


HOTELS = {
    ("alpha", "galata"): ("alpha-galata", "Отель Галата", "Стамбул, Галата, 1", 4.7),
    ("beta", "galata"): ("beta-galata", "Галата", "Стамбул, Галата, 1", None),
    ("beta", "other"): ("beta-galata-other", "Отель Галата", "Стамбул, Галата, 8", None),
}

DEMO_HOTEL_IDENTITY = {
    ("alpha", "alpha-galata"): "galata-1",
    ("beta", "beta-galata"): "galata-1",
}


def hotel_offer(source, ref, updated_at, *, changed=False):
    key, check_in, check_out, travelers, rooms = ref.split("|")
    ref_hotel, title, address, rating = HOTELS[(source, key)]
    nights = (date.fromisoformat(check_out) - date.fromisoformat(check_in)).days
    guests, room_count = int(travelers), int(rooms)
    if nights < 1 or guests < 1 or room_count < 1:
        raise ValueError("invalid test reservation parameters")
    room_nights = nights * room_count
    nightly = 300_000 if source == "alpha" else 350_000 if key == "galata" else 450_000
    if changed:
        nightly += 20_000
    charges = []
    if source == "alpha":
        charges = [
            {"label": "Обязательный сбор", "amount_minor": 60_000 * room_nights, "mandatory": True},
            {"label": "Дополнительная кровать", "amount_minor": None, "mandatory": False},
        ]
    money = {"amount_minor": nightly * room_nights, "currency": "RUB", "charges": charges}
    fields = {
        "hotel": {
            "ref": ref_hotel, "title": title, "address": address, "rating": rating,
            "photos": ["/hotels/photos/galata.jpg"], "amenities": ["Wi-Fi", "Лифт"],
        },
        "room_type": "Двухместный" if source == "alpha" else "Стандарт",
        "meal": "Завтрак включён" if source == "alpha" else "Без питания",
        "cancellation": "Бесплатная отмена до заезда" if source == "alpha" else "Тариф без возврата",
        "updated_at": updated_at,
    }
    return fields | (money | {"ref": ref} if source == "alpha" else {"cost": money, "code": ref})


def hotel_results(source, criteria, updated_at):
    if criteria["destination"].casefold() not in {"стамбул", "istanbul"}:
        return []
    params = "|".join(str(criteria[field]) for field in ("check_in", "check_out", "travelers", "rooms"))
    return [
        hotel_offer(source, f"{key}|{params}", updated_at)
        for partner, key in HOTELS if partner == source
    ]
