"""Load synthetic published and withdrawn ideas for the TPS loopback stand."""

from datetime import datetime, timezone

from django.core.management.base import BaseCommand
from django.db import transaction

from backend.web.models import Account, Idea


class Command(BaseCommand):
    help = "Добавить учебный пример идеи из экрана Э-11"

    def handle(self, *args, **options):
        with transaction.atomic():
            author, _ = Account.objects.get_or_create(
                email="idea-demo@example.test", defaults={"is_active": False, "password": "!"},
            )
            example = {
                "author": author, "author_name": "Анна П.", "author_verified_guide": True,
                "title": "Стамбул за 3 дня: Галата, Босфор, базары", "destination": "Стамбул",
                "description": "", "season": "зима", "duration_days": 3, "theme": "город",
                "itinerary": ["Галата и башня", "Босфор и Ортакёй", "базары и кофейни"],
                "budget_minor": 6_000_000, "currency": "RUB",
                "updated_at": datetime(2027, 1, 12, tzinfo=timezone.utc),
                "search_parameters": {"departure": "2027-01-30", "return_date": "2027-02-02", "travelers": 1},
            }
            Idea.objects.get_or_create(slug="istanbul-in-three-days",
                                       defaults=example | {"status": Idea.Status.PUBLISHED})
            Idea.objects.get_or_create(slug="withdrawn-idea",
                                       defaults=example | {"status": Idea.Status.WITHDRAWN})
        self.stdout.write("Учебные записи доступны. Каталог: /ideas/")
