"""Нормализованные предложения; контракт: docs/api.md, задание T-002."""
from dataclasses import dataclass

from backend.app.pricing import Charge, Money, calculate_price


@dataclass(frozen=True)
class Offer:
    """Предложение с исходной базой и отдельными сборами."""

    offer_id: str
    base: Money
    charges: tuple[Charge, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.offer_id, str) or not self.offer_id.strip():
            raise ValueError('offer_id must contain non-whitespace characters')
        calculate_price(self.base, self.charges)


def sort_offers_by_price(offers: tuple[Offer, ...]) -> tuple[Offer, ...]:
    """Устойчиво упорядочить предложения по известной итоговой цене."""
    if not isinstance(offers, tuple):
        raise ValueError('offers must be a tuple')

    priced = []
    currency = None
    for offer in offers:
        if not isinstance(offer, Offer):
            raise ValueError('each offer must be Offer')
        total = calculate_price(offer.base, offer.charges).total
        if currency is None:
            currency = total.currency
        elif total.currency != currency:
            raise ValueError('offer currencies must match')
        priced.append((total.amount_minor, offer))

    return tuple(offer for _, offer in sorted(priced, key=lambda item: item[0]))
