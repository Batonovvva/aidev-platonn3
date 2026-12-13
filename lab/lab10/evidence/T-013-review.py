"""Acceptance checks for audit reads and the current guide verification label."""

import unittest

from test_mvp_s10_publication import ACCOUNTS, AUDIT, QUEUE, PublicationAcceptanceTests


class FinalReviewCases(PublicationAcceptanceTests):
    def test_moderator_reads_of_pending_ideas_are_audited(self):
        author, editor, admin = (self.sign_in(name) for name in ("author", "editor", "admin"))
        pending = self.submit(author, self.draft(author))
        self.get(editor, QUEUE)
        self.get(editor, QUEUE + pending["slug"] + "/")
        events = self.get(admin, AUDIT)["events"]
        relevant = [(event["action"], event["object"]) for event in events
                    if event["action"] in ("read_moderation_queue", "read_moderation_idea")]
        self.assertIn(("read_moderation_queue", "moderation_queue"), relevant)
        self.assertIn(("read_moderation_idea", pending["slug"]), relevant)

    def test_revoking_guide_role_removes_verified_badge_from_existing_idea(self):
        guide, editor, admin = (self.sign_in(name) for name in ("guide", "editor", "admin"))
        pending = self.submit(guide, self.draft(guide, as_guide=True))
        published = self.decide(editor, pending, "approve")
        self.assertTrue(self.published(published)["author"]["verified_guide"])
        path = ACCOUNTS + self.account_key(admin, "guide") + "/"
        try:
            self.post(admin, path, {"roles": []})
            self.assertFalse(self.published(published)["author"]["verified_guide"])
            self.assertEqual(self.published(published)["title"], published["title"])
        finally:
            self.post(admin, path, {"roles": ["verified_guide"]})


if __name__ == "__main__":
    tests = unittest.TestSuite(FinalReviewCases(name) for name in (
        "test_moderator_reads_of_pending_ideas_are_audited",
        "test_revoking_guide_role_removes_verified_badge_from_existing_idea",
    ))
    result = unittest.TextTestRunner(verbosity=2).run(tests)
    raise SystemExit(0 if result.wasSuccessful() else 1)
