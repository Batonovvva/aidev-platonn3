from copy import deepcopy
from dataclasses import FrozenInstanceError, replace
import unittest

from backend.app.flight_prices import FlightPriceOption, format_price_comparison
from backend.app.offers import Offer
from backend.app.pricing import Charge, Money


class FlightPriceComparisonTests(unittest.TestCase):
    def test_a01_model_preserves_fields_and_is_frozen(self):
        base = Money(0, 'RUB')
        option = FlightPriceOption('fixture-101', base, (), 'Утренний рейс')

        self.assertEqual('fixture-101', option.offer_id)
        self.assertEqual(base, option.base)
        self.assertEqual((), option.charges)
        self.assertEqual('Утренний рейс', option.label)
        with self.assertRaises(FrozenInstanceError):
            option.label = 'Дневной рейс'

    def test_a01_invalid_label_and_inherited_id(self):
        base = Money(0, 'RUB')
        for label in ('', '  ', 'Рейс\nА', 42):
            with self.subTest(label=label), self.assertRaises(ValueError):
                FlightPriceOption('fixture-101', base, (), label)

        with self.assertRaises(ValueError):
            FlightPriceOption('', base, (), 'Утренний рейс')

    def test_a02_orders_by_total_and_keeps_separate_charges(self):
        morning = FlightPriceOption(
            'fixture-101',
            Money(850000, 'RUB'),
            (
                Charge('Аэропортовый сбор', Money(200000, 'RUB'), True),
                Charge('Выбор места', Money(25050, 'RUB'), False),
                Charge('Топливный сбор', None, True),
            ),
            'Утренний рейс',
        )
        daytime = FlightPriceOption('fixture-102', Money(990010, 'RUB'), (), 'Дневной рейс')
        evening = FlightPriceOption(
            'fixture-103',
            Money(1000000, 'RUB'),
            (Charge('Аэропортовый сбор', Money(50000, 'RUB'), True),),
            'Вечерний рейс',
        )
        daytime_line = 'Дневной рейс — известный итог: 9900,10 RUB'
        evening_line = 'Вечерний рейс — известный итог: 10500,00 RUB'
        morning_lines = (
            'Утренний рейс — известный итог: 10500,00 RUB',
            '  Доплата: Выбор места — 250,50 RUB',
            '  Доплата: Топливный сбор — сумма неизвестна',
        )
        cases = (
            ((morning, daytime, evening), (daytime_line, *morning_lines, evening_line)),
            ((evening, daytime, morning), (daytime_line, evening_line, *morning_lines)),
        )
        for offers, expected_lines in cases:
            with self.subTest(first_offer=offers[0].label):
                self.assertEqual('\n'.join(expected_lines), format_price_comparison(offers))

    def test_a03_empty_set_and_zero_price(self):
        zero_price = FlightPriceOption('fixture-zero', Money(0, 'RUB'), (), 'Нулевая цена')
        cases = (
            ((), 'Нет предложений для сравнения.'),
            ((zero_price,), 'Нулевая цена — известный итог: 0,00 RUB'),
        )
        for offers, expected in cases:
            with self.subTest(offer_count=len(offers)):
                self.assertEqual(expected, format_price_comparison(offers))

    def test_a04_rejects_invalid_input_without_changing_it(self):
        option = FlightPriceOption('fixture-101', Money(100, 'RUB'), (), 'Утренний рейс')
        usd_option = replace(option, offer_id='fixture-102', base=Money(100, 'USD'))
        invalid_charge = replace(option, charges=(Charge('Сбор\nА', None, True),))
        cases = (
            ('список', [option]),
            ('базовый Offer', (Offer(option.offer_id, option.base, option.charges),)),
            ('только USD', (usd_option,)),
            ('разные валюты', (option, usd_option)),
            ('многострочная доплата', (invalid_charge,)),
        )
        for name, offers in cases:
            with self.subTest(case=name):
                snapshot = deepcopy(offers)
                with self.assertRaises(ValueError):
                    format_price_comparison(offers)
                self.assertEqual(snapshot, offers)
