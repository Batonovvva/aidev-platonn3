"""Synthetic packages and group prices for the loopback partner service."""

from datetime import date


DEMO_PACKAGES = {
    "alpha": ("2027-01-30", 7, "Стамбул с завтраком", "Прямой перелёт",
              "Отель в Галате", 4, "Завтрак включён", ["Трансфер из аэропорта", "Обзорная экскурсия"]),
    "beta": ("2027-02-02", 5, "Стамбул без питания", "Перелёт с пересадкой",
             "Отель в центре", 3, "Без питания", ["Трансфер"]),
}


def tour_offer(source, ref, updated_at, *, changed=False, changed_category=False):
    group = int(ref)
    if group < 1:
        raise ValueError("invalid test group size")
    start, days, title, transport, hotel, category, meal, services = DEMO_PACKAGES[source]
    offer = {
        "title": title, "start_date": start, "duration_days": days, "travelers": group,
        "transport": transport, "accommodation": hotel, "hotel_category": 3 if changed_category else category,
        "meal": meal, "included_services": services, "updated_at": updated_at,
        "cancellation": "Отмена по условиям тура" if source == "alpha" else "Тариф без возврата",
    }
    if source == "beta":
        return offer | {
            "code": ref, "cost": {"amount_minor": group * 2_600_000 + 100_000,
                                  "currency": "RUB", "charges": []},
        }
    return offer | {
        "ref": ref, "currency": "RUB", "amount_minor": group * 2_600_000 + (200_000 if changed else 0),
        "charges": [
            {"label": "Обязательный сбор", "amount_minor": group * 100_000, "mandatory": True},
            {"label": "Посещение хаммама", "amount_minor": 150_000, "mandatory": False},
            {"label": "Дополнительная поездка", "amount_minor": None, "mandatory": False},
        ],
    }


def tour_results(source, criteria, updated_at):
    origin = criteria["origin"].strip().casefold()
    destination = criteria["destination"].strip().casefold()
    if origin not in {"екатеринбург", "svx"} or destination not in {"стамбул", "ist"}:
        return []
    offer = tour_offer(source, str(criteria["travelers"]), updated_at)
    date_start = date.fromisoformat(offer["start_date"])
    if criteria.get("start_from") and date_start < date.fromisoformat(criteria["start_from"]):
        return []
    if criteria.get("start_to") and date_start > date.fromisoformat(criteria["start_to"]):
        return []
    if criteria.get("duration_days") and offer["duration_days"] != int(criteria["duration_days"]):
        return []
    return [offer]
