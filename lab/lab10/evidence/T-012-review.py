"""Reproduce the privacy and access findings from S10 review."""

import unittest
from unittest.mock import patch

from test_mvp_s10_publication import ACCOUNTS, MINE, PUBLICATION, QUEUE, PublicationAcceptanceTests

from backend.web import publication_views


class ReviewCases(PublicationAcceptanceTests):
    def test_editor_sees_public_snapshot_while_correction_is_still_a_draft(self):
        author, editor = self.sign_in("author"), self.sign_in("editor")
        published = self.decide(editor, self.submit(author, self.draft(author)), "approve")
        path = MINE + published["slug"] + "/"
        edited = self.post(author, path, PUBLICATION | {
            "description": "Скрытый текст на модерации", "revision": published["revision"],
        })
        declined = self.decide(editor, edited, "reject", reason="Уточните маршрут")
        self.post(author, path, PUBLICATION | {
            "description": "Скрытый черновик автора", "revision": declined["revision"],
        })
        row = self.get(editor, QUEUE + published["slug"] + "/")
        self.assertEqual(row["description"], PUBLICATION["description"])
        self.assertEqual(row["status"], "published")

    def test_reactivation_does_not_restore_a_revoked_session(self):
        admin, author = self.sign_in("admin"), self.sign_in("author")
        previous_cookie = author.cookies["sessionid"].value
        path = ACCOUNTS + self.account_key(admin, "author") + "/"
        self.post(admin, path, {"active": False})
        self.post(admin, path, {"active": True})
        author.cookies["sessionid"] = previous_cookie
        self.get(author, MINE, 401)

    def test_author_cannot_commit_after_deactivation_during_upload_validation(self):
        admin, author = self.sign_in("admin"), self.sign_in("author")
        path = ACCOUNTS + self.account_key(admin, "author") + "/"
        validate = publication_views.uploaded_content

        def revoke_during_validation(request, values):
            content = validate(request, values)
            self.post(admin, path, {"active": False})
            return content

        try:
            with patch.object(publication_views, "uploaded_content", side_effect=revoke_during_validation):
                self.post(author, MINE, PUBLICATION | {"title": "Сохранение после блокировки"}, 401)
        finally:
            self.post(admin, path, {"active": True})
        restored = self.sign_in("author")
        self.assertNotIn("Сохранение после блокировки", [row["title"] for row in self.get(restored, MINE)["ideas"]])


if __name__ == "__main__":
    suite = unittest.TestSuite(ReviewCases(name) for name in (
        "test_editor_sees_public_snapshot_while_correction_is_still_a_draft",
        "test_reactivation_does_not_restore_a_revoked_session",
        "test_author_cannot_commit_after_deactivation_during_upload_validation",
    ))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(0 if result.wasSuccessful() else 1)
