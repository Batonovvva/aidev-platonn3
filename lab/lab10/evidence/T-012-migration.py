"""Verify migration of a temporary SQLite database from the previous release."""

import os
from tempfile import TemporaryDirectory
from pathlib import Path

import django
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone


OLD_STATE = [("web", "0004_staff_authenticator")]

with TemporaryDirectory(prefix="tps-s10-migration-") as directory:
    os.environ["DJANGO_SETTINGS_MODULE"] = "backend.web.settings"
    os.environ["TPS_TEST_DB"] = str(Path(directory) / "legacy.sqlite3")
    django.setup()
    try:
        executor = MigrationExecutor(connection)
        executor.migrate(OLD_STATE)
        old = executor.loader.project_state(OLD_STATE).apps
        old_account = old.get_model("web", "Account")
        author = old_account.objects.create(email="legacy-author@example.test", password="!")
        old_account.objects.create(email="legacy-editor@example.test", password="!")
        old.get_model("web", "Idea").objects.create(
            author=author, slug="legacy-public", title="Прежняя идея", status="published", author_name="Анна П.",
            description="Учебная запись", destination="Стамбул", season="зима", theme="город",
            duration_days=3, budget_minor=100, currency="RUB", updated_at=timezone.now(),
        )
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
        from backend.web.models import Account, Idea

        rows = list(Account.objects.values_list("management_key", "session_epoch"))
        assert len(rows) == 2 and len({key for key, _ in rows}) == 2
        assert all(epoch == 0 for _, epoch in rows)
        idea = Idea.objects.get(slug="legacy-public")
        assert idea.status == "published" and idea.revision == 1 and idea.author_id == author.pk
        print("PASS 0004 → 0006: existing accounts keep ownership, distinct keys, public idea persists")
    finally:
        connection.close()
