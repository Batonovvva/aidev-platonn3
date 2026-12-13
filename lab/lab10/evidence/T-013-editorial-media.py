"""A private editorial image requires the editorial role even for its creator."""

import json
import unittest

from test_mvp_s10_publication import ACCOUNTS, AUDIT, EDITORIAL, JSON_ACCEPT, PUBLICATION
from test_mvp_s10_publication import PublicationAcceptanceTests, image_file

from django.test import Client


class EditorialMediaCase(PublicationAcceptanceTests):
    def test_editorial_owner_requires_staff_access_and_is_audited(self):
        editor, admin = self.sign_in("editor"), self.sign_in("admin")
        fields = PUBLICATION | {
            "images": [image_file()],
            "itinerary": json.dumps(PUBLICATION["itinerary"]),
            "search_parameters": json.dumps(PUBLICATION["search_parameters"]),
        }
        draft = self.json_response(editor.post(EDITORIAL, fields, headers=JSON_ACCEPT), 201)
        image_url, = draft["images"]
        key = image_url.rstrip("/").rsplit("/", 1)[-1]
        self.assertEqual(Client().get(image_url).status_code, 404)
        self.assertEqual(editor.get(image_url).status_code, 200)

        with self.subTest("privileged read appears once"):
            entries = [event for event in self.get(admin, AUDIT)["events"]
                       if event["action"] == "read_moderation_media" and event["object"] == key]
            self.assertEqual([(event["actor"], event["result"]) for event in entries],
                             [(self.accounts["editor"].management_key.hex, "read")])

        with self.subTest("ownership does not bypass revocation"):
            self.post(admin, ACCOUNTS + self.account_key(admin, "editor") + "/", {"roles": []})
            self.assertEqual(editor.get(image_url).status_code, 404)


if __name__ == "__main__":
    tests = unittest.TestSuite([EditorialMediaCase("test_editorial_owner_requires_staff_access_and_is_audited")])
    result = unittest.TextTestRunner(verbosity=2).run(tests)
    raise SystemExit(0 if result.wasSuccessful() else 1)
