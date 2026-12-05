from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from dataclasses import FrozenInstanceError, replace
from io import StringIO
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from backend.app import flight_prices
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


class FlightPriceCommandTests(unittest.TestCase):
    def test_a05_command_shows_complete_comparison(self):
        result = self.run_command()

        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual('', result.stderr)
        self.assertEqual(
            'Екатеринбург → Стамбул · 1 путешественник · учебные данные\n'
            'Дневной рейс — известный итог: 9900,10 RUB\n'
            'Утренний рейс — известный итог: 10500,00 RUB\n'
            '  Доплата: Выбор места — 250,50 RUB\n'
            '  Доплата: Топливный сбор — сумма неизвестна\n'
            'Вечерний рейс — известный итог: 10500,00 RUB\n',
            result.stdout,
        )

    def test_a06_invalid_offers_and_argument_priority(self):
        offers = (
            FlightPriceOption('fixture-101', Money(850000, 'RUB'), (), 'Утренний рейс'),
            FlightPriceOption('fixture-102', Money(990010, 'USD'), (), 'Дневной рейс'),
        )
        cases = (
            ([], 1, 'Не удалось сравнить цены: неверные данные предложений.\n'),
            (['extra'], 2, 'Запустите команду без аргументов.\n'),
        )
        for args, expected_exit, expected_error in cases:
            with self.subTest(args=args):
                stdout = StringIO()
                stderr = StringIO()
                with (
                    patch.object(flight_prices, '_load_demo_offers', return_value=offers),
                    patch.object(
                        flight_prices, 'format_price_comparison', wraps=format_price_comparison
                    ) as comparison,
                    redirect_stdout(stdout),
                    redirect_stderr(stderr),
                ):
                    exit_code = flight_prices.main(args)
                self.assertEqual(expected_exit, exit_code)
                self.assertEqual('', stdout.getvalue())
                self.assertEqual(expected_error, stderr.getvalue())
                if args:
                    comparison.assert_not_called()
                else:
                    comparison.assert_called_once_with(offers)

    def test_a06_command_rejects_an_extra_argument(self):
        result = self.run_command('extra')

        self.assertEqual(2, result.returncode, result.stderr)
        self.assertEqual('', result.stdout)
        self.assertEqual('Запустите команду без аргументов.\n', result.stderr)

    def test_a06_handles_an_error_while_creating_demo_offers(self):
        script = (
            'from runpy import run_module\n'
            'from unittest.mock import patch\n'
            "with patch('backend.app.pricing.Money', side_effect=ValueError('bad demo amount')):\n"
            "    run_module('backend.app.flight_prices', run_name='__main__')\n"
        )
        cases = (
            ((), 1, 'Не удалось сравнить цены: неверные данные предложений.\n'),
            (('extra',), 2, 'Запустите команду без аргументов.\n'),
        )
        for args, expected_exit, expected_error in cases:
            with self.subTest(args=args):
                result = subprocess.run(
                    [sys.executable, '-c', script, *args],
                    cwd=Path(__file__).resolve().parents[2],
                    capture_output=True,
                    encoding='utf-8',
                    timeout=10,
                )
                self.assertEqual(expected_exit, result.returncode, result.stderr)
                self.assertEqual('', result.stdout)
                self.assertEqual(expected_error, result.stderr)

    def run_command(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, '-m', 'backend.app.flight_prices', *args],
            cwd=Path(__file__).resolve().parents[2],
            capture_output=True,
            encoding='utf-8',
            timeout=10,
        )
