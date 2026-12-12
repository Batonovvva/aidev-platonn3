"""Synthetic catalogue rows for the loopback excursion supplier."""

from datetime import datetime


EXCURSION_DEMO_TIME = datetime.fromisoformat("2027-01-30T09:00:00+03:00")


def slot(ref, starts_at, amount, available=True, charges=()):
    return {
        "ref": ref, "starts_at": starts_at, "amount_minor": amount,
        "available": available, "currency": "RUB",
        "updated_at": EXCURSION_DEMO_TIME.isoformat(), "charges": list(charges),
    }


def demo_excursions(*, sold_out=False):
    return [
        {
            "slug": "galata-bosphorus", "ref": "supplier-galata", "title": "Стамбул: Галата и Босфор",
            "country": "Турция", "city": "Стамбул", "organizer": "Гид Стамбула",
            "language": "Русский", "format": "Пешая", "duration_minutes": 180,
            "description": "Прогулка по Галате и набережной Босфора",
            "program": ["Галатская башня", "Набережная Босфора"], "meeting_point": "Галатская башня",
            "restrictions": ["Участники старше 6 лет"], "included_services": ["Сопровождение гида"],
            "cancellation": "100 % за 48 часов",
            "sessions": [
                slot("supplier-galata-1000", "2027-01-30T10:00:00+03:00", 400_000, not sold_out, (
                    {"label": "Обязательный сбор", "amount_minor": 20_000, "mandatory": True},
                    {"label": "Входной билет", "amount_minor": None, "mandatory": False},
                )),
                slot("supplier-galata-1400", "2027-01-30T14:00:00+03:00", 420_000, not sold_out),
            ],
        },
        {
            "slug": "bazaar-coffee", "ref": "supplier-bazaar", "title": "Стамбул: базар и кофейни",
            "country": "Турция", "city": "Стамбул", "organizer": "Гид Стамбула",
            "language": "Русский", "format": "Пешая", "duration_minutes": 150,
            "description": "Учебная экскурсия по базару и кофейням",
            "program": ["Базар", "Кофейни"], "meeting_point": "Вход на базар",
            "restrictions": [], "included_services": ["Сопровождение гида"],
            "cancellation": "100 % за 48 часов",
            "sessions": [slot("supplier-bazaar-1100", "2027-01-31T11:00:00+03:00", 310_000)],
        },
        {
            "slug": "bosphorus-sunset", "ref": "supplier-sunset", "title": "Стамбул: Босфор на закате",
            "country": "Турция", "city": "Стамбул", "organizer": "Босфор-тур",
            "language": "Русский", "format": "Морская", "duration_minutes": 120,
            "description": "Учебная прогулка по Босфору на закате",
            "program": ["Посадка", "Прогулка по Босфору"], "meeting_point": "Причал",
            "restrictions": [], "included_services": ["Прогулка на катере"],
            "cancellation": "100 % за 48 часов",
            "sessions": [slot("supplier-sunset-1830", "2027-01-30T18:30:00+03:00", 560_000)],
        },
    ]
