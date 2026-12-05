"""Локальное сравнение цен авиапредложений."""

from dataclasses import dataclass
from decimal import Decimal
import sys
from typing import cast

from backend.app.offers import Offer, sort_offers_by_price
from backend.app.pricing import Charge, Money, calculate_price


@dataclass(frozen=True)
class FlightPriceOption(Offer):
    label: str

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.label, str) or not self.label.strip() or not self.label.isprintable():
            raise ValueError('label must contain printable text on one line')


def format_price_comparison(offers: tuple[FlightPriceOption, ...]) -> str:
    if not isinstance(offers, tuple):
        raise ValueError('offers must be a tuple')
    if any(
        not isinstance(offer, FlightPriceOption) or offer.base.currency != 'RUB'
        for offer in offers
    ):
        raise ValueError('offers must be flight price options in RUB')
    if not offers:
        return 'Нет предложений для сравнения.'

    # Сортировка возвращает исходные экземпляры, сохраняя поля подкласса.
    ordered = cast(tuple[FlightPriceOption, ...], sort_offers_by_price(offers))
    lines = []
    for offer in ordered:
        price = calculate_price(offer.base, offer.charges)
        lines.append(f'{offer.label} — известный итог: {_format_rubles(price.total)}')
        for charge in price.additional_charges:
            if not charge.label.isprintable():
                raise ValueError('visible charge labels must be printable')
            amount = 'сумма неизвестна' if charge.amount is None else _format_rubles(charge.amount)
            lines.append(f'  Доплата: {charge.label} — {amount}')
    return '\n'.join(lines)


def _format_rubles(money: Money) -> str:
    rubles, kopecks = divmod(money.amount_minor, 100)
    # Decimal выводит целые суммы длиннее лимита преобразования int в строку.
    return f'{Decimal(rubles):f},{kopecks:02d} RUB'


def _load_demo_offers() -> tuple[FlightPriceOption, ...]:
    return (
        FlightPriceOption(
            'fixture-101',
            Money(850000, 'RUB'),
            (
                Charge('Аэропортовый сбор', Money(200000, 'RUB'), True),
                Charge('Выбор места', Money(25050, 'RUB'), False),
                Charge('Топливный сбор', None, True),
            ),
            'Утренний рейс',
        ),
        FlightPriceOption('fixture-102', Money(990010, 'RUB'), (), 'Дневной рейс'),
        FlightPriceOption(
            'fixture-103',
            Money(1000000, 'RUB'),
            (Charge('Аэропортовый сбор', Money(50000, 'RUB'), True),),
            'Вечерний рейс',
        ),
    )


def main(argv: list[str]) -> int:
    if argv:
        print('Запустите команду без аргументов.', file=sys.stderr)
        return 2
    try:
        comparison = format_price_comparison(_load_demo_offers())
    except ValueError:
        print('Не удалось сравнить цены: неверные данные предложений.', file=sys.stderr)
        return 1
    print('Екатеринбург → Стамбул · 1 путешественник · учебные данные')
    print(comparison)
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
