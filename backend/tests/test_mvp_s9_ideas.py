"""S9 acceptance at the public catalogue, detail and search form routes."""

from datetime import datetime
import json
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.db import OperationalError
from django.test import Client, override_settings
from django.test.utils import setup_databases, teardown_databases

from test_mvp_s3_flights import JSON_ACCEPT, NOW
from test_mvp_s7_excursions import ExcursionCatalogHttpServer

from backend.web.models import Account, Idea


CATALOG = "/ideas/"
SLUG = "istanbul-in-three-days"
TITLE = "Стамбул за 3 дня: Галата, Босфор, базары"
AUTHOR = "Анна П."
EMAIL = "idea-author@example.test"
UPDATED = "2027-01-12T10:00:00+00:00"
ROUTE = ["Галата и башня", "Босфор и Ортакёй", "базары и кофейни"]
HIDDEN_TITLE = "Содержимое закрытой записи"
SEARCH = {"departure": "2027-01-30", "return_date": "2027-02-02", "travelers": 1}


class IdeaAcceptanceTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        databases = setup_databases(verbosity=0, interactive=False)
        cls.addClassCleanup(teardown_databases, databases, verbosity=0)
        author = Account.objects.create(email=EMAIL, is_active=False)
        example = {
            "author": author, "author_name": AUTHOR, "author_verified_guide": True,
            "title": TITLE, "description": "Три дня в Стамбуле",
            "destination": "Стамбул", "season": "зима", "duration_days": 3, "theme": "город",
            "itinerary": ROUTE, "budget_minor": 6_000_000, "currency": "RUB",
            "search_parameters": SEARCH, "updated_at": datetime.fromisoformat(UPDATED),
            "status": Idea.Status.PUBLISHED,
        }
        Idea.objects.create(slug=SLUG, **example)
        Idea.objects.create(slug="another-direction", **(example | {"destination": "Екатеринбург"}))
        Idea.objects.create(slug="different-season", **(example | {"season": "лето"}))
        Idea.objects.create(slug="longer-route", **(example | {"duration_days": 5}))
        Idea.objects.create(slug="different-theme", **(example | {"theme": "природа"}))
        Idea.objects.create(slug="withdrawn-idea", **(example | {
            "status": Idea.Status.WITHDRAWN, "title": HIDDEN_TITLE,
        }))
        Idea.objects.create(slug="draft-idea", **(example | {
            "status": Idea.Status.DRAFT, "title": HIDDEN_TITLE,
        }))

    def setUp(self):
        self.client = Client()

    def get_json(self, path, status=200, **query):
        response = self.client.get(path, query, headers=JSON_ACCEPT)
        self.assertEqual(response.status_code, status, response.content[:200])
        return response.json()

    def test_guest_catalogue_lists_only_published_ideas(self):
        result = self.get_json(CATALOG)
        self.assertEqual(result["state"], "ready")
        self.assertCountEqual([row["slug"] for row in result["ideas"]], [
            SLUG, "another-direction", "different-season", "longer-route", "different-theme",
        ])
        self.assertNotIn(HIDDEN_TITLE, json.dumps(result, ensure_ascii=False))
        self.assertNotIn(EMAIL, json.dumps(result))

    def test_filters_apply_together_and_include_duration_boundary(self):
        result = self.get_json(CATALOG, destination="стамбул", season="ЗИМА", max_days=3, theme="ГОРОД")
        self.assertEqual([row["slug"] for row in result["ideas"]], [SLUG])
        for name, value, excluded in (
            ("destination", "Стамбул", "another-direction"), ("season", "зима", "different-season"),
            ("max_days", 4, "longer-route"), ("theme", "город", "different-theme"),
        ):
            with self.subTest(filter=name):
                matches = self.get_json(CATALOG, **{name: value})
                self.assertNotIn(excluded, [row["slug"] for row in matches["ideas"]])
                self.assertIn(SLUG, [row["slug"] for row in matches["ideas"]])

    def test_card_has_public_metadata_itinerary_and_approximate_budget(self):
        result = self.get_json(CATALOG + SLUG + "/")
        self.assertEqual(result["title"], TITLE)
        self.assertEqual(result["author"], {"name": AUTHOR, "verified_guide": True})
        self.assertEqual(datetime.fromisoformat(result["updated_at"]), datetime.fromisoformat(UPDATED))
        self.assertEqual(result["itinerary"], ROUTE)
        self.assertEqual(result["budget"], {"amount_minor": 6_000_000, "currency": "RUB", "approximate": True})
        self.assertNotIn(EMAIL, json.dumps(result))
        self.assertNotIn("author_id", result)

    def test_browser_card_shows_disclaimers_and_search_actions(self):
        response = self.client.get(CATALOG + SLUG + "/")
        self.assertEqual(response.status_code, 200, response.content[:200])
        html = response.content.decode()
        for text in (TITLE, AUTHOR, "Проверенный гид", "Бюджет ориентировочный",
                     "Цены и наличие проверяются при поиске", "Найти билеты", "Найти отель"):
            self.assertIn(text, html)

    def test_idea_links_prefill_native_search_forms_without_submitting(self):
        result = self.get_json(CATALOG + SLUG + "/")
        for kind, route, dates in (
            ("flight", "/avia/", {"departure": ["2027-01-30"], "return_date": ["2027-02-02"]}),
            ("hotel", "/hotels/", {"check_in": ["2027-01-30"], "check_out": ["2027-02-02"]}),
        ):
            with self.subTest(kind=kind):
                link = result["search_links"][kind]
                parts = urlsplit(link)
                self.assertFalse(parts.scheme or parts.netloc)
                self.assertEqual(parts.path, route)
                query = parse_qs(parts.query)
                for name, expected in (dates | {"destination": ["Стамбул"], "travelers": ["1"]}).items():
                    self.assertEqual(query[name], expected)
                if kind == "flight":
                    self.assertEqual(query["trip"], ["round_trip"])
                response = self.client.get(link)
                self.assertEqual(response.status_code, 200)
                html = response.content.decode()
                self.assertIn('id="search-form"', html)
                self.assertIn('name="destination" value="Стамбул"', html)
                self.assertIn("Из идеи", html)
                self.assertIn(CATALOG + SLUG + "/", html)

    def test_guest_reaches_all_search_sections_from_ideas(self):
        response = self.client.get(CATALOG)
        self.assertEqual(response.status_code, 200, response.content[:200])
        source = ExcursionCatalogHttpServer()
        self.addCleanup(source.close)
        html = response.content.decode()
        with override_settings(TPS_EXCURSION_SOURCE_URL=source.catalog_url, TPS_EXCURSION_CLOCK=lambda: NOW):
            for path in ("/avia/", "/hotels/", "/ground/", "/tours/", "/excursions/", CATALOG):
                with self.subTest(path=path):
                    self.assertIn(f'href="{path}"', html)
                    self.assertEqual(self.client.get(path).status_code, 200)

    def test_empty_filter_replies_with_reset(self):
        result = self.get_json(CATALOG, destination="неизвестное направление")
        self.assertEqual(result["state"], "empty")
        self.assertEqual(result["ideas"], [])
        response = self.client.get(CATALOG, {"destination": "неизвестное направление"})
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn("Идей пока нет", html)
        self.assertIn("Сбросить фильтры", html)

    def test_invalid_duration_is_distinct_from_empty_result(self):
        result = self.get_json(CATALOG, 400, max_days="0")
        self.assertEqual(result["state"], "invalid")
        self.assertEqual(result["ideas"], [])

    def test_nonpublic_and_unknown_ideas_share_the_unavailable_page(self):
        for slug in ("withdrawn-idea", "draft-idea", "unknown-idea"):
            with self.subTest(slug=slug):
                response = self.client.get(CATALOG + slug + "/")
                self.assertEqual(response.status_code, 404, response.content[:200])
                html = response.content.decode()
                self.assertIn("Идея больше недоступна", html)
                self.assertIn(f'href="{CATALOG}"', html)
                for private in (HIDDEN_TITLE, EMAIL, *ROUTE):
                    self.assertNotIn(private, html)

    def test_read_failure_offers_retry_with_the_same_filters(self):
        with patch.object(Idea.objects, "get_queryset", side_effect=OperationalError("private-storage-detail")):
            response = self.client.get(CATALOG, {"theme": "город", "max_days": "4"})
        self.assertEqual(response.status_code, 503, response.content[:200])
        html = response.content.decode()
        self.assertIn("Не удалось загрузить идеи", html)
        self.assertIn("Повторить", html)
        self.assertIn("theme=", html)
        self.assertIn("max_days=4", html)
        self.assertNotIn("private-storage-detail", html)
