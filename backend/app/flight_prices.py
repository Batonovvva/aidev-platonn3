"""Локальное сравнение цен авиапредложений."""

from dataclasses import dataclass

from backend.app.offers import Offer


@dataclass(frozen=True)
class FlightPriceOption(Offer):
    label: str


def format_price_comparison(offers: tuple[FlightPriceOption, ...]) -> str:
    raise NotImplementedError
