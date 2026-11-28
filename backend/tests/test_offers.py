"""Приёмочные O01–O07 из tasks/T-002.md, до реализации поведения."""
from dataclasses import FrozenInstanceError, asdict
import unittest

from backend.app.offers import Offer, sort_offers_by_price
from backend.app.pricing import Charge, Money, calculate_price


class OfferTests(unittest.TestCase):
    def test_o01_sort_by_real_total_with_fees(self):
        a = Offer('A', Money(100, 'RUB'),
                  (Charge('Налог', Money(50, 'RUB'), True),))
        b = Offer('B', Money(120, 'RUB'), ())
        c = Offer('C', Money(110, 'RUB'),
                  (Charge('Опция', Money(1000, 'RUB'), False),))
        result = sort_offers_by_price((a, b, c))
        self.assertEqual(result, (c, b, a))
        self.assertEqual(tuple(calculate_price(o.base, o.charges).total.amount_minor
                               for o in result), (110, 120, 150))
        self.assertEqual(calculate_price(result[0].base, result[0].charges)
                         .additional_charges, c.charges)

    def test_o02_stable_order_and_no_deduplication(self):
        z = Offer('Z', Money(100, 'RUB'), ())
        a = Offer('A', Money(100, 'RUB'), ())
        duplicate_id = Offer('Z', Money(90, 'RUB'), ())
        self.assertEqual(sort_offers_by_price((z, a)), (z, a))
        self.assertEqual(sort_offers_by_price((z, a, duplicate_id, z)),
                         (duplicate_id, z, a, z))

    def test_o03_empty_zero_and_large_integers(self):
        self.assertEqual(sort_offers_by_price(()), ())
        zero = Offer('zero', Money(0, 'RUB'), ())
        self.assertEqual(sort_offers_by_price((zero,)), (zero,))
        larger = Offer('large', Money(10**30 + 1, 'RUB'), ())
        smaller = Offer('small', Money(10**30, 'RUB'), ())
        self.assertEqual(sort_offers_by_price((larger, smaller)),
                         (smaller, larger))

    def test_o04_unknown_required_charge_is_preserved(self):
        a = Offer('A', Money(100, 'RUB'), (Charge('На месте', None, True),))
        b = Offer('B', Money(90, 'RUB'), ())
        result = sort_offers_by_price((a, b))
        self.assertEqual(result, (b, a))
        self.assertIsNone(result[1].charges[0].amount)
        self.assertTrue(result[1].charges[0].mandatory)
        self.assertEqual(calculate_price(a.base, a.charges).additional_charges,
                         a.charges)

    def test_o05_invalid_input(self):
        for invalid in ([], None, (None,), (1,)):
            with self.subTest(offers=invalid), self.assertRaises(ValueError):
                sort_offers_by_price(invalid)
        for invalid_id in ('', '  ', None, 1):
            with self.subTest(offer_id=invalid_id), self.assertRaises(ValueError):
                Offer(invalid_id, Money(100, 'RUB'), ())
        for invalid_base in (None, 100):
            with self.subTest(base=invalid_base), self.assertRaises(ValueError):
                Offer('A', invalid_base, ())
        for invalid_charges in ([], None, (None,), (1,),
                                (Charge('Сбор', Money(1, 'USD'), True),)):
            with self.subTest(charges=invalid_charges), self.assertRaises(ValueError):
                Offer('A', Money(100, 'RUB'), invalid_charges)

    def test_o06_mixed_offer_currencies(self):
        rub = Offer('R', Money(100, 'RUB'), ())
        usd = Offer('U', Money(100, 'USD'), ())
        with self.assertRaises(ValueError):
            sort_offers_by_price((rub, usd))

    def test_o07_pure_immutable_and_returns_original_objects(self):
        a = Offer('A', Money(100, 'RUB'),
                  (Charge('Налог', Money(50, 'RUB'), True),))
        b = Offer('B', Money(110, 'RUB'),
                  (Charge('Опция', None, False),))
        original = (a, b)
        snapshot = tuple(asdict(o) for o in original)
        first = sort_offers_by_price(original)
        self.assertEqual(tuple(asdict(o) for o in original), snapshot)
        second = sort_offers_by_price(original)
        self.assertEqual(tuple(asdict(o) for o in original), snapshot)
        self.assertEqual(first, second)
        self.assertIsInstance(first, tuple)
        self.assertIs(first[0], b)
        self.assertIs(first[1], a)
        with self.assertRaises(FrozenInstanceError):
            a.offer_id = 'changed'


if __name__ == '__main__':
    unittest.main()
