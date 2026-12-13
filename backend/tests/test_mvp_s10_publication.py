"""S10 acceptance through the author, reviewer and administrator entry points."""

from datetime import datetime, timedelta, timezone
from io import BytesIO
from itertools import count
import json
from unittest import TestCase

from django.contrib.auth.hashers import make_password
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, override_settings
from django.test.utils import setup_databases, teardown_databases
from PIL import Image
import pyotp

from test_mvp_s3_flights import JSON_ACCEPT
from django.contrib.auth.models import Group

from backend.web.models import Account, StaffAuthenticator


MINE = "/ideas/mine/"
QUEUE = "/moderation/ideas/"
EDITORIAL = "/moderation/editorial/"
ACCOUNTS = "/management/accounts/"
AUDIT = "/management/audit/"
PASSWORD = "s10-test-password"
BASE_TIME = datetime(2027, 1, 25, 10, tzinfo=timezone.utc)
PUBLICATION = {
    "title": "Стамбул за 3 дня: Галата, Босфор, базары",
    "description": "Маршрут по Стамбулу",
    "author_name": "Анна П.", "destination": "Стамбул", "season": "зима", "theme": "город",
    "itinerary": ["Галата и башня", "Босфор и Ортакёй", "базары и кофейни"],
    "budget_minor": 6_000_000, "currency": "RUB",
    "search_parameters": {"departure": "2027-01-30", "return_date": "2027-02-02", "travelers": 1},
}


def image_file():
    stream = BytesIO()
    Image.new("RGB", (4, 4), "green").save(stream, format="PNG")
    return SimpleUploadedFile("route.png", stream.getvalue(), content_type="image/png")


class PublicationAcceptanceTests(TestCase):
    interval = count()

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        databases = setup_databases(verbosity=0, interactive=False)
        cls.addClassCleanup(teardown_databases, databases, verbosity=0)
        groups = {name: Group.objects.create(name=name) for name in ("editor", "administrator", "verified_guide")}
        cls.accounts = {}
        cls.secrets = {}
        for identifier, role in (
            ("author", None), ("image_author", None), ("outsider", None), ("candidate", None), ("promoted", None),
            ("guide", "verified_guide"), ("editor", "editor"), ("admin", "administrator"),
        ):
            account = Account.objects.create(email=f"{identifier}@example.test",
                                             password=make_password(PASSWORD), email_verified=True)
            cls.accounts[identifier] = account
            if role:
                account.groups.add(groups[role])
            if role in {"editor", "administrator"} or identifier == "promoted":
                secret = pyotp.random_base32()
                StaffAuthenticator.objects.create(account=account, secret=secret)
                cls.secrets[identifier] = secret

    def setUp(self):
        self.now = BASE_TIME + timedelta(minutes=next(self.interval) * 10)
        settings = override_settings(TPS_AUTH_CLOCK=lambda: self.now)
        settings.enable()
        self.addCleanup(settings.disable)

    def json_response(self, response, expected):
        self.assertEqual(response.status_code, expected, response.content[:200])
        return response.json()

    def get(self, client, path, expected=200):
        return self.json_response(client.get(path, headers=JSON_ACCEPT), expected)

    def post(self, client, path, data=None, expected=200):
        return self.json_response(client.post(path, data or {},
                                              content_type="application/json", headers=JSON_ACCEPT), expected)

    def password(self, identifier):
        return {"email": self.accounts[identifier].email, "password": PASSWORD}

    def totp(self, identifier):
        return pyotp.TOTP(self.secrets[identifier]).at(self.now)

    def sign_in(self, identifier):
        client = Client()
        data = self.password(identifier)
        if identifier in {"editor", "admin"}:
            data["totp"] = self.totp(identifier)
        response = self.post(client, "/account/login/", data)
        self.assertEqual(response["status"], "signed_in")
        return client

    def draft(self, client, **fields):
        return self.post(client, MINE, PUBLICATION | fields, 201)

    def submit(self, client, draft):
        return self.post(client, MINE + draft["slug"] + "/submit/", {"revision": draft["revision"]})

    def decide(self, client, draft, action, expected=200, **details):
        return self.post(client, QUEUE + draft["slug"] + "/decision/",
                         {"action": action, "revision": draft["revision"]} | details, expected)

    def published(self, draft):
        return self.get(Client(), "/ideas/" + draft["slug"] + "/")

    def account_key(self, admin, identifier):
        accounts = self.get(admin, ACCOUNTS)["accounts"]
        return next(row["key"] for row in accounts if row["email"] == self.accounts[identifier].email)

    def upload(self, client, image):
        form = PUBLICATION | {"images": [image],
                              "itinerary": json.dumps(PUBLICATION["itinerary"]),
                              "search_parameters": json.dumps(PUBLICATION["search_parameters"])}
        return client.post(MINE, form, headers=JSON_ACCEPT)

    def test_staff_password_alone_does_not_open_moderator_session(self):
        client = Client()
        challenge = self.post(client, "/account/login/", self.password("editor"), 403)
        self.assertEqual(challenge["status"], "mfa_required")
        self.get(client, QUEUE, 401)

    def test_staff_code_invalid_then_valid_then_replayed(self):
        data = self.password("editor")
        self.post(Client(), "/account/login/", data | {"totp": "invalid"}, 403)
        signed = self.sign_in("editor")
        self.get(signed, QUEUE)
        replay = Client()
        self.post(replay, "/account/login/", data | {"totp": self.totp("editor")}, 403)
        self.get(replay, QUEUE, 401)

    def test_staff_challenge_limits_attempts_across_fresh_browsers(self):
        data = self.password("admin")
        authenticator = pyotp.TOTP(self.secrets["admin"])
        token = authenticator.at(self.now)
        nearby = {authenticator.at(self.now + timedelta(seconds=30 * offset)) for offset in (-1, 0, 1)}
        wrong = next(f"{candidate:06d}" for candidate in range(4) if f"{candidate:06d}" not in nearby)
        for _ in range(5):
            self.post(Client(), "/account/login/", data | {"totp": wrong}, 403)
        self.post(Client(), "/account/login/", data | {"totp": token}, 403)

    def test_guest_private_entry_points_require_sign_in(self):
        self.get(Client(), MINE, 401)
        self.get(Client(), QUEUE, 401)
        self.get(Client(), AUDIT, 401)

    def test_author_saves_own_draft_and_cannot_access_another(self):
        author, other = self.sign_in("author"), self.sign_in("outsider")
        draft = self.draft(author)
        self.assertEqual(draft["status"], "draft")
        path = MINE + draft["slug"] + "/"
        self.assertEqual(self.get(author, path)["title"], PUBLICATION["title"])
        self.assertIn(draft["slug"], [idea["slug"] for idea in self.get(author, MINE)["ideas"]])
        self.assertNotIn(draft["slug"], [idea["slug"] for idea in self.get(other, MINE)["ideas"]])
        self.get(other, path, 404)
        self.post(other, path, PUBLICATION | {"revision": draft["revision"]}, 404)
        self.get(Client(), "/ideas/" + draft["slug"] + "/", 404)

    def test_regular_author_cannot_act_as_guide_or_moderator(self):
        author = self.sign_in("author")
        self.post(author, MINE, PUBLICATION | {"as_guide": True}, 403)
        self.get(author, QUEUE, 403)
        self.get(author, AUDIT, 403)
        self.assertIn("orders", self.get(author, "/orders/"))

    def test_guide_label_requires_editor_approval(self):
        guide, editor = self.sign_in("guide"), self.sign_in("editor")
        draft = self.draft(guide, as_guide=True)
        self.decide(guide, draft, "approve", 403)
        pending = self.submit(guide, draft)
        self.assertEqual(pending["status"], "pending")
        self.get(Client(), "/ideas/" + draft["slug"] + "/", 404)
        self.decide(editor, pending, "approve")
        self.assertEqual(self.published(draft)["author"], {"name": "Анна П.", "verified_guide": True})

    def test_approval_moves_only_the_reviewed_revision_to_publication(self):
        author, editor = self.sign_in("author"), self.sign_in("editor")
        draft = self.draft(author)
        self.decide(editor, draft, "approve", 409)
        pending = self.submit(author, draft)
        self.assertIn(draft["slug"], [row["slug"] for row in self.get(editor, QUEUE)["ideas"]])
        self.decide(editor, pending, "approve")
        self.assertEqual(self.published(draft)["title"], PUBLICATION["title"])
        self.decide(editor, pending, "approve", 409)

    def test_rejection_reason_seen_by_owner_who_can_correct_and_resubmit(self):
        author, editor, stranger = (self.sign_in(name) for name in ("author", "editor", "outsider"))
        pending = self.submit(author, self.draft(author))
        self.decide(editor, pending, "reject", 400, reason="")
        reason = "Нет подтверждения локаций в маршруте"
        declined = self.decide(editor, pending, "reject", reason=reason)
        self.assertEqual(declined["status"], "rejected")
        path = MINE + pending["slug"] + "/"
        self.assertEqual(self.get(author, path)["rejection_reason"], reason)
        self.get(stranger, path, 404)
        correction = self.post(author, path, PUBLICATION | {
            "description": "Маршрут уточнён", "revision": declined["revision"],
        })
        self.assertEqual(correction["status"], "draft")
        submitted = self.submit(author, correction)
        self.decide(editor, submitted, "approve")
        self.assertEqual(self.published(submitted)["description"], "Маршрут уточнён")

    def test_published_idea_keeps_old_version_during_review_and_withdraws(self):
        author, editor = self.sign_in("author"), self.sign_in("editor")
        pending = self.submit(author, self.draft(author))
        public = self.decide(editor, pending, "approve")
        edited = self.post(author, MINE + pending["slug"] + "/", PUBLICATION | {
            "description": "Новая версия маршрута", "revision": public["revision"],
        })
        self.assertEqual(edited["status"], "pending")
        self.assertEqual(self.published(pending)["description"], PUBLICATION["description"])
        self.decide(editor, pending, "approve", 409)
        public = self.decide(editor, edited, "approve")
        self.assertEqual(self.published(public)["description"], "Новая версия маршрута")
        self.decide(editor, public, "withdraw")
        self.get(Client(), "/ideas/" + pending["slug"] + "/", 404)

    def test_images_validate_type_and_remain_private_until_approval(self):
        author, editor = self.sign_in("image_author"), self.sign_in("editor")
        invalid = SimpleUploadedFile("invalid.png", b"not-an-image", content_type="image/png")
        self.json_response(self.upload(author, invalid), 400)
        oversized = image_file()
        oversized = SimpleUploadedFile("oversized.png", oversized.read() + bytes(2 * 1024 * 1024),
                                       content_type="image/png")
        self.json_response(self.upload(author, oversized), 400)
        self.assertEqual(self.get(author, MINE)["ideas"], [])
        draft = self.json_response(self.upload(author, image_file()), 201)
        image_url, = draft["images"]
        self.assertTrue(image_url.startswith("/ideas/media/"))
        self.assertEqual(author.get(image_url).status_code, 200)
        self.assertEqual(Client().get(image_url).status_code, 404)
        self.decide(editor, self.submit(author, draft), "approve")
        self.assertEqual(self.published(draft)["images"], [image_url])
        response = Client().get(image_url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Content-Type"], "image/png")

    def test_editor_creates_edits_publishes_and_withdraws_editorial_idea(self):
        editor, admin = self.sign_in("editor"), self.sign_in("admin")
        self.get(admin, QUEUE, 403)
        self.get(editor, ACCOUNTS, 403)
        draft = self.post(editor, EDITORIAL, PUBLICATION, 201)
        self.get(editor, EDITORIAL + draft["slug"] + "/")
        edited = self.post(editor, EDITORIAL + draft["slug"] + "/", PUBLICATION | {
            "description": "Редакционный маршрут", "revision": draft["revision"],
        })
        public = self.decide(editor, edited, "publish")
        self.assertEqual(self.published(public)["description"], "Редакционный маршрут")
        self.decide(editor, public, "withdraw")
        self.get(Client(), "/ideas/" + draft["slug"] + "/", 404)
        events = self.get(admin, AUDIT)["events"]
        relevant = [row for row in events if row["object"] == draft["slug"]]
        self.assertEqual([row["action"] for row in relevant],
                         ["editorial_create", "read_editorial_idea", "editorial_edit", "publish", "withdraw"])
        for event in relevant:
            self.assertTrue({"operation", "actor", "object", "result", "occurred_at"} <= event.keys())
        private_log = json.dumps(relevant)
        for text in (self.accounts["editor"].email, PASSWORD, self.secrets["editor"]):
            self.assertNotIn(text, private_log)

    def test_admin_grants_and_revokes_roles_and_disables_active_sessions(self):
        admin, candidate = self.sign_in("admin"), self.sign_in("candidate")
        key = self.account_key(admin, "candidate")
        path = ACCOUNTS + key + "/"
        changed = self.post(admin, path, {"roles": ["verified_guide"]})
        self.assertEqual(changed["roles"], ["verified_guide"])
        draft = self.draft(candidate, as_guide=True)
        self.assertEqual(draft["status"], "draft")
        changed = self.post(admin, path, {"roles": []})
        self.assertEqual(changed["roles"], [])
        self.post(candidate, MINE, PUBLICATION | {"as_guide": True}, 403)
        self.post(admin, path, {"active": False})
        self.get(candidate, MINE, 401)
        self.post(Client(), "/account/login/", self.password("candidate"), 401)

    def test_promoted_session_has_no_privileged_access_until_new_mfa_login(self):
        admin, promoted = self.sign_in("admin"), self.sign_in("promoted")
        key = self.account_key(admin, "promoted")
        self.post(admin, ACCOUNTS + key + "/", {"roles": ["editor"]})
        self.get(promoted, QUEUE, 403)
        self.post(promoted, "/account/login/", self.password("promoted") | {"totp": self.totp("promoted")})
        self.get(promoted, QUEUE)

    def test_admin_blocks_public_idea_and_guest_media_with_audit(self):
        author, editor, admin = (self.sign_in(name) for name in ("author", "editor", "admin"))
        draft = self.json_response(self.upload(author, image_file()), 201)
        image_url, = draft["images"]
        public = self.decide(editor, self.submit(author, draft), "approve")
        path = "/management/ideas/" + draft["slug"] + "/block/"
        self.post(editor, path, {}, 403)
        blocked = self.post(admin, path)
        self.assertEqual(blocked["status"], "blocked")
        self.get(Client(), "/ideas/" + public["slug"] + "/", 404)
        self.assertEqual(Client().get(image_url).status_code, 404)
        events = self.get(admin, AUDIT)["events"]
        self.assertTrue(any(row["action"] == "block" and row["object"] == draft["slug"] for row in events))
