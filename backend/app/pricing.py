"""Чистый расчёт известной цены по FR-062/063; контракт: docs/api.md."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Money:
    """Сумма в минимальных единицах одной валюты, без округления."""

    amount_minor: int
    currency: str

    def __post_init__(self) -> None:
        if type(self.amount_minor) is not int or self.amount_minor < 0:
            raise ValueError('amount_minor must be a non-negative integer')
        if (not isinstance(self.currency, str) or len(self.currency) != 3
                or not all('A' <= char <= 'Z' for char in self.currency)):
            raise ValueError('currency must contain three uppercase ASCII letters')


@dataclass(frozen=True)
class Charge:
    """Известный либо неизвестный сбор; None не означает нулевую сумму."""

    label: str
    amount: Money | None
    mandatory: bool

    def __post_init__(self) -> None:
        if not isinstance(self.label, str) or not self.label.strip():
            raise ValueError('label must contain non-whitespace characters')
        if self.amount is not None and not isinstance(self.amount, Money):
            raise ValueError('amount must be Money or None')
        if type(self.mandatory) is not bool:
            raise ValueError('mandatory must be a boolean')


@dataclass(frozen=True)
class PriceBreakdown:
    """Результат: исходная база, известный итог и отдельные доплаты."""

    base: Money
    total: Money
    additional_charges: tuple[Charge, ...]


def calculate_price(base: Money, charges: tuple[Charge, ...]) -> PriceBreakdown:
    """Прибавить известные обязательные сборы; остальные вернуть отдельно.

    ValueError отклоняет невалидный ввод, включая смешанные валюты.
    Входная цена уже относится ко всему предложению, а не к одному участнику.
    """
    if not isinstance(base, Money):
        raise ValueError('base must be Money')
    if not isinstance(charges, tuple):
        raise ValueError('charges must be a tuple')

    total_minor = base.amount_minor
    additional = []
    for charge in charges:
        if not isinstance(charge, Charge):
            raise ValueError('each charge must be Charge')
        if charge.amount is not None and charge.amount.currency != base.currency:
            raise ValueError('charge currency must match base currency')
        if charge.mandatory and charge.amount is not None:
            total_minor += charge.amount.amount_minor
        else:
            additional.append(charge)

    return PriceBreakdown(base, Money(total_minor, base.currency), tuple(additional))
