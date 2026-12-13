"""Synthetic train and bus routes for the loopback partner service."""

from datetime import date, timedelta


def segment(origin, destination, departure_at, arrival_at):
    return {"origin": origin, "destination": destination,
            "departure_at": departure_at, "arrival_at": arrival_at}


def trip_offer(source, ref, updated_at, *, changed=False):
    departure, travelers = ref.split("|")
    group = int(travelers)
    day = date.fromisoformat(departure)
    if group < 1:
        raise ValueError("invalid test group size")
    if source == "alpha":
        fields = {
            "title": "Утренний поезд", "transport": "train", "carrier": "Учебная железная дорога",
            "segments": [segment(
                "Екатеринбург-Пассажирский", "Казань-Пассажирская",
                f"{day}T09:00:00+05:00", f"{day}T19:00:00+03:00",
            )],
            "stopovers": 0, "duration_minutes": 720, "travel_class": "Купе",
            "baggage": "36 кг", "fare": "Полный тариф", "cancellation": "Возврат по правилам тарифа",
        }
        base = 1_250_000 if changed else 1_200_000
        return fields | {
            "ref": ref, "updated_at": updated_at, "currency": "RUB", "amount_minor": group * base,
            "charges": [
                {"label": "Обязательный сбор", "amount_minor": 150_000 * group, "mandatory": True},
                {"label": "Дополнительный багаж", "amount_minor": None, "mandatory": False},
            ],
        }

    next_day = day + timedelta(days=1)
    return {
        "code": ref, "title": "Дневной автобус", "transport": "bus",
        "carrier": "Учебный автоперевозчик",
        "segments": [
            segment("Южный автовокзал", "Пермь, автовокзал",
                    f"{day}T14:00:00+05:00", f"{day}T21:00:00+05:00"),
            segment("Пермь, автовокзал", "Казань, Центральный автовокзал",
                    f"{day}T22:00:00+05:00", f"{next_day}T05:00:00+03:00"),
        ],
        "stopovers": 1, "duration_minutes": 1020, "seat": "Место 12",
        "baggage": "Ручная кладь", "fare": "Тариф без обмена", "cancellation": "Тариф без возврата",
        "updated_at": updated_at,
        "cost": {"amount_minor": group * 1_300_000, "currency": "RUB", "charges": []},
    }


def trip_results(source, criteria, updated_at):
    ref = f"{criteria['departure']}|{criteria['travelers']}"
    offer = trip_offer(source, ref, updated_at)
    first, last = offer["segments"][0], offer["segments"][-1]
    origin = criteria["origin"].strip().casefold()
    destination = criteria["destination"].strip().casefold()
    if origin not in {"екатеринбург", first["origin"].casefold()}:
        return []
    if destination not in {"казань", last["destination"].casefold()}:
        return []
    return [offer]
