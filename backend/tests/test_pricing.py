"""Приёмочные примеры P01–P11, зафиксированные до реализации."""
from dataclasses import FrozenInstanceError, asdict
import unittest

from backend.app.pricing import Charge, Money, PriceBreakdown, calculate_price


class PricingTests(unittest.TestCase):
    def test_p01_mandatory_fees_and_separate_additional_charges(self):
        base = Money(100000, 'RUB')
        charges = (
            Charge('Налог', Money(12000, 'RUB'), True),
            Charge('Сервисный сбор', Money(3000, 'RUB'), True),
            Charge('Дополнительная услуга', Money(5000, 'RUB'), False),
            Charge('Сбор на месте', None, True),
            Charge('Доплата по выбору', None, False),
        )
        result = calculate_price(base, charges)
        self.assertEqual(result, PriceBreakdown(base, Money(115000, 'RUB'), charges[2:]))

    def test_p02_no_charges(self):
        base = Money(100000, 'RUB')
        self.assertEqual(calculate_price(base, ()), PriceBreakdown(base, base, ()))

    def test_p03_zero_amounts(self):
        base = Money(0, 'RUB')
        required = Charge('Включено', Money(0, 'RUB'), True)
        optional = Charge('Бесплатная опция', Money(0, 'RUB'), False)
        self.assertEqual(calculate_price(base, (required, optional)),
                         PriceBreakdown(base, base, (optional,)))

    def test_p04_exact_large_integer(self):
        base = Money(10**30, 'RUB')
        result = calculate_price(base, (Charge('Сбор', Money(1, 'RUB'), True),))
        self.assertEqual(result.total, Money(10**30 + 1, 'RUB'))

    def test_p05_currency_mismatch(self):
        for mandatory in (True, False):
            with self.subTest(mandatory=mandatory), self.assertRaises(ValueError):
                calculate_price(Money(100, 'RUB'),
                                (Charge('Сбор', Money(1, 'USD'), mandatory),))

    def test_p06_invalid_amounts(self):
        for amount in (-1, 1.5, True, '100', None):
            with self.subTest(amount=amount), self.assertRaises(ValueError):
                Money(amount, 'RUB')

    def test_p07_invalid_currency(self):
        for currency in ('rub', 'RU', 'RUBB', 'РУБ', '', None, 123):
            with self.subTest(currency=currency), self.assertRaises(ValueError):
                Money(100, currency)

    def test_p08_invalid_charge_fields(self):
        for label in ('', '   ', None, 1):
            with self.subTest(label=label), self.assertRaises(ValueError):
                Charge(label, None, True)
        for mandatory in (1, 'yes', None):
            with self.subTest(mandatory=mandatory), self.assertRaises(ValueError):
                Charge('Сбор', None, mandatory)
        for amount in (1, '100'):
            with self.subTest(amount=amount), self.assertRaises(ValueError):
                Charge('Сбор', amount, True)

    def test_p09_invalid_operation_arguments(self):
        base = Money(100, 'RUB')
        for invalid_base in (None, 100):
            with self.subTest(base=invalid_base), self.assertRaises(ValueError):
                calculate_price(invalid_base, ())
        for charges in ([], None, (None,), (1,)):
            with self.subTest(charges=charges), self.assertRaises(ValueError):
                calculate_price(base, charges)

    def test_p10_pure_and_immutable(self):
        base = Money(100000, 'RUB')
        charges = (Charge('Налог', Money(12000, 'RUB'), True),
                   Charge('Сервисный сбор', Money(3000, 'RUB'), True),
                   Charge('Дополнительная услуга', Money(5000, 'RUB'), False),
                   Charge('Сбор на месте', None, True),
                   Charge('Доплата по выбору', None, False))
        snapshot = (asdict(base), tuple(asdict(charge) for charge in charges))
        result = calculate_price(base, charges)
        self.assertEqual(snapshot, (asdict(base), tuple(asdict(c) for c in charges)))
        repeated = calculate_price(base, charges)
        self.assertEqual(snapshot, (asdict(base), tuple(asdict(c) for c in charges)))
        self.assertEqual(result, repeated)
        self.assertEqual(base, Money(100000, 'RUB'))
        self.assertEqual(charges[0].amount, Money(12000, 'RUB'))
        for obj, field, value in ((base, 'amount_minor', 1),
                                  (charges[0], 'label', 'Изменено'),
                                  (result, 'total', Money(1, 'RUB'))):
            with self.subTest(type=type(obj)), self.assertRaises(FrozenInstanceError):
                setattr(obj, field, value)

    def test_p11_unknown_required_amount_remains_visible(self):
        base = Money(100, 'RUB')
        charge = Charge('Неизвестный сбор', None, True)
        self.assertEqual(calculate_price(base, (charge,)),
                         PriceBreakdown(base, base, (charge,)))


if __name__ == '__main__':
    unittest.main()
