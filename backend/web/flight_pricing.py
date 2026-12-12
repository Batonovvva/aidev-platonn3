"""Display and compare prices while retaining original partner values."""

from decimal import Decimal, InvalidOperation
from fractions import Fraction
import re

from backend.app.offers import Offer, sort_offers_by_price
from backend.app.pricing import Money, calculate_price
from backend.web.partner import aware_time


PRICE_LIMIT = re.compile(r"([0-9]+)(?:[.,]([0-9]{1,2}))?")

def active_rate(snapshot, now):
    if snapshot is None:
        return None
    try:
        multiplier = Decimal(snapshot["eur_in_rub"])
        if (
            not multiplier.is_finite() or multiplier <= 0
            or not aware_time(snapshot["published_at"]) <= now < aware_time(snapshot["expires_at"])
        ):
            return None
    except (InvalidOperation, KeyError, TypeError, ValueError):
        return None
    return snapshot


def round_half_up(value):
    return int(value + Fraction(1, 2))


def discounted(entry):
    terms = entry.discount
    if not terms or terms["rule"] != "percent":
        return None
    original = terms["original_total_minor"]
    percent = terms["percent"]
    offer = entry.offer
    current = calculate_price(offer.base, offer.charges).total.amount_minor
    if (
        type(original) is int and original > current
        and type(percent) is int and 0 < percent <= 100
        and round_half_up(Fraction(original * (100 - percent), 100)) == current
    ):
        return terms
    return None


def comparison_currency(entries, requested, rate):
    currencies = {entry.offer.base.currency for entry in entries}
    if not currencies or currencies == {requested}:
        return requested
    if rate is not None and currencies <= {"RUB", "EUR"}:
        return requested
    return None


def distribute_cents(amounts, factor):
    exact = [amount * factor for amount in amounts]
    rounded = [int(amount) for amount in exact]
    total = round_half_up(sum(exact, Fraction()))
    remainder_order = sorted(
        range(len(amounts)), key=lambda index: exact[index] - rounded[index], reverse=True,
    )
    for index in remainder_order[:total - sum(rounded)]:
        rounded[index] += 1
    return rounded


def display_price(offer, currency, rate):
    breakdown = calculate_price(offer.base, offer.charges)
    original = breakdown.base.currency
    included = [charge for charge in offer.charges if charge.mandatory and charge.amount is not None]
    amounts = [offer.base.amount_minor, *(charge.amount.amount_minor for charge in included)]
    rate_used = currency is not None and currency != original
    factor = Fraction(1)
    if rate_used:
        rubles_per_euro = Fraction(Decimal(rate["eur_in_rub"]))
        factor = rubles_per_euro if currency == "RUB" else 1 / rubles_per_euro
        amounts = distribute_cents(amounts, factor)
    result = {
        "original_currency": original,
        "original_total_minor": breakdown.total.amount_minor,
        "currency": currency or original,
        "total_minor": sum(amounts),
        "base_minor": amounts[0],
        "included": [
            {"label": charge.label, "amount_minor": amount}
            for charge, amount in zip(included, amounts[1:], strict=True)
        ],
        "additional": [
            {"label": charge.label, "amount_minor": (
                None if charge.amount is None else round_half_up(charge.amount.amount_minor * factor)
            )}
            for charge in breakdown.additional_charges
        ],
    }
    if rate_used:
        result["rate"] = rate
    if currency is None:
        result["notice"] = "Не удалось пересчитать цену: курс недоступен. Показана исходная валюта."
    return result


def ordered_offers(offers):
    by_currency = {}
    by_selection = {}
    for offer in offers:
        selection = offer["selection"]
        price = offer["price"]
        currency = price["currency"]
        comparable = Offer(selection, Money(price["total_minor"], currency), ())
        by_currency.setdefault(currency, []).append(comparable)
        by_selection[selection] = offer
    return [
        by_selection[offer.offer_id]
        for group in by_currency.values()
        for offer in sort_offers_by_price(tuple(group))
    ]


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
