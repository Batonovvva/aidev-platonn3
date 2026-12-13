"""Acceptance checks for audit entries of privileged media reads."""

import unittest

from test_mvp_s10_publication import AUDIT, PublicationAcceptanceTests, image_file

from django.test import Client


class MediaAuditCase(PublicationAcceptanceTests):
    def events_for_image(self, admin, url):
        key = url.rstrip("/").rsplit("/", 1)[-1]
        return [event for event in self.get(admin, AUDIT)["events"]
                if event["action"] == "read_moderation_media" and event["object"] == key]

    def test_only_privileged_read_of_private_image_is_audited(self):
        author, editor, admin = (self.sign_in(name) for name in ("image_author", "editor", "admin"))
        draft = self.json_response(self.upload(author, image_file()), 201)
        image_url, = draft["images"]
        pending = self.submit(author, draft)
        guest = Client()
        self.assertEqual(guest.get(image_url).status_code, 404)
        self.assertEqual(author.get(image_url).status_code, 200)
        self.assertEqual(self.events_for_image(admin, image_url), [])

        self.assertEqual(editor.get(image_url).status_code, 200)
        entries = self.events_for_image(admin, image_url)
        self.assertEqual([(event["actor"], event["result"]) for event in entries],
                         [(self.accounts["editor"].management_key.hex, "read")])

        self.decide(editor, pending, "approve")
        self.assertEqual(guest.get(image_url).status_code, 200)
        self.assertEqual(editor.get(image_url).status_code, 200)
        self.assertEqual(self.events_for_image(admin, image_url), entries)


if __name__ == "__main__":
    suite = unittest.TestSuite([MediaAuditCase("test_only_privileged_read_of_private_image_is_audited")])
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(0 if result.wasSuccessful() else 1)
