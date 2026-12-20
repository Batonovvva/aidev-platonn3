"""Lab 11 acceptance at the existing public idea catalogue boundary."""

from datetime import datetime, timezone
from html import escape
import json
from unittest import TestCase
from unittest.mock import patch

from django.db import OperationalError
from django.test import Client
from django.test.utils import setup_databases, teardown_databases

from test_mvp_s3_flights import JSON_ACCEPT
from backend.web.models import Account, Idea


CATALOG = "/ideas/"


class IdeaTitleSearchTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        databases = setup_databases(verbosity=0, interactive=False)
        cls.addClassCleanup(teardown_databases, databases, verbosity=0)
        author = Account.objects.create(email="lab11-author@example.test", is_active=False)
        example = {
            "author": author, "author_name": "Учебный автор", "title": "Галата и Босфор",
            "description": "Описание маршрута", "destination": "Стамбул", "season": "зима",
            "duration_days": 3, "theme": "город", "itinerary": [], "budget_minor": 10000,
            "currency": "RUB", "status": Idea.Status.PUBLISHED,
            "updated_at": datetime(2027, 1, 12, tzinfo=timezone.utc),
        }
        records = [
            ("bosphorus", {}),
            ("other-city", {"destination": "Казань"}),
            ("other-season", {"season": "лето"}),
            ("long-route", {"duration_days": 5}),
            ("other-theme", {"theme": "природа"}),
            ("no-title-match", {"title": "Базары", "description": "Босфор в описании"}),
            ("latin", {"title": "Istanbul City Walk"}),
            ("length-100", {"title": "я" * 100}),
        ]
        cls.public_slugs = sorted(slug for slug, _ in records)
        for slug, changes in records:
            Idea.objects.create(slug=slug, **(example | changes))
        for status, _ in Idea.Status.choices:
            if status != Idea.Status.PUBLISHED:
                Idea.objects.create(slug="hidden-" + status, **(example | {"status": status}))

    def setUp(self):
        self.client = Client()

    def get_json(self, status=200, **query):
        response = self.client.get(CATALOG, query, headers=JSON_ACCEPT)
        self.assertEqual(response.status_code, status, response.content[:200])
        return response.json()

    def slugs(self, **query):
        return [row["slug"] for row in self.get_json(**query)["ideas"]]

    def test_substring_search_ignores_cyrillic_and_latin_case(self):
        for query, expected in (
            ("БОСФ", ["bosphorus", "long-route", "other-city", "other-season", "other-theme"]),
            ("cItY", ["latin"]),
        ):
            with self.subTest(q=query):
                self.assertEqual(self.slugs(q=query), expected)

    def test_query_is_trimmed_and_returned_in_json_and_html(self):
        query = "  БОСФОР  "
        result = self.get_json(q=query)
        self.assertEqual(result["filters"], {"q": "БОСФОР"})
        response = self.client.get(CATALOG, {"q": query})
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn('name="q"', html)
        self.assertIn('value="БОСФОР"', html)
        self.assertIn("Название", html)

    def test_search_combines_with_all_existing_filters(self):
        self.assertEqual(self.slugs(
            q="бОсФоР", destination="СТАМБУЛ", season="ЗИМА", max_days=3, theme="ГОРОД",
        ), ["bosphorus"])
        self.assertEqual(self.slugs(q="Базары", destination="Казань"), [])

    def test_no_match_and_description_only_match_are_empty(self):
        for query in ("Нет такого названия", "в описании", "%", "_"):
            with self.subTest(q=query):
                result = self.get_json(q=query)
                self.assertEqual(result["state"], "empty")
                self.assertEqual(result["ideas"], [])
        response = self.client.get(CATALOG, {"q": "Нет такого названия"})
        self.assertIn("Идей пока нет", response.content.decode())

    def test_missing_empty_and_whitespace_queries_preserve_catalogue_and_order(self):
        for query in ({}, {"q": ""}, {"q": "   "}):
            with self.subTest(query=query):
                result = self.get_json(**query)
                self.assertEqual([row["slug"] for row in result["ideas"]], self.public_slugs)
                self.assertEqual(result["filters"], {})
        self.assertEqual(self.slugs(destination="Казань", max_days=3), ["other-city"])

    def test_one_and_one_hundred_characters_are_accepted(self):
        for query in ("я", "Я" * 100):
            with self.subTest(length=len(query)):
                self.assertEqual(self.slugs(q=query), ["length-100"])

    def test_one_hundred_and_one_characters_are_invalid_in_html_and_json(self):
        query = "я" * 101
        result = self.get_json(400, q=query)
        self.assertEqual(result["state"], "invalid")
        self.assertEqual(result["ideas"], [])
        self.assertIn("q", result["errors"])
        response = self.client.get(CATALOG, {"q": query})
        self.assertEqual(response.status_code, 400)
        self.assertIn("Проверьте параметры поиска", response.content.decode())

    def test_matching_nonpublic_records_and_account_data_are_not_disclosed(self):
        result = self.get_json(q="Босфор")
        self.assertEqual([row["slug"] for row in result["ideas"]], [
            "bosphorus", "long-route", "other-city", "other-season", "other-theme",
        ])
        serialized = json.dumps(result, ensure_ascii=False)
        self.assertNotIn("hidden-", serialized)
        self.assertNotIn("lab11-author@example.test", serialized)
        self.assertNotIn('"author_id"', serialized)

    def test_query_is_escaped_and_reset_link_clears_search(self):
        query = '\"><script>alert(1)</script>'
        response = self.client.get(CATALOG, {"q": query})
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn('value="' + escape(query) + '"', html)
        self.assertNotIn(query, html)
        self.assertIn('href="/ideas/">Сбросить фильтры</a>', html)
        reset = self.client.get(CATALOG)
        self.assertEqual(reset.status_code, 200)
        self.assertIn('name="q"', reset.content.decode())
        self.assertNotIn(escape(query), reset.content.decode())

    def test_read_failure_preserves_query_in_retry_and_hides_internal_error(self):
        with patch.object(Idea.objects, "get_queryset", side_effect=OperationalError("private-detail")):
            response = self.client.get(CATALOG, {"q": "Босфор"})
        self.assertEqual(response.status_code, 503)
        html = response.content.decode()
        self.assertIn("Повторить", html)
        self.assertIn("?q=", html)
        self.assertIn('value="Босфор"', html)
        self.assertNotIn("private-detail", html)
