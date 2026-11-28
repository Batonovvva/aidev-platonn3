"""Нормализованные предложения; контракт: docs/api.md, задание T-002."""
from dataclasses import dataclass

from backend.app.pricing import Charge, Money


@dataclass(frozen=True)
class Offer:
    """Предложение с исходной базой и отдельными сборами."""

    offer_id: str
    base: Money
    charges: tuple[Charge, ...]


def sort_offers_by_price(offers: tuple[Offer, ...]) -> tuple[Offer, ...]:
    """Устойчиво упорядочить предложения по известной итоговой цене."""
    raise NotImplementedError('T-002: sorting is not implemented yet')
