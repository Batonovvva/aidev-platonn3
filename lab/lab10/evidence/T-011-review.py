"""Reproduce the S9 findings on malformed stored publication data."""

import json
import unittest

from test_mvp_s9_ideas import CATALOG, SLUG, IdeaAcceptanceTests
from backend.web.models import Idea
from test_mvp_s3_flights import JSON_ACCEPT


class ReviewCases(IdeaAcceptanceTests):
    def test_public_json_omits_internal_objects_in_itinerary_and_images(self):
        Idea.objects.filter(slug=SLUG).update(
            images=[{"url": "/private/image", "internal_key": "private-image-1"}],
            itinerary=["Галата", {"description": "Галата", "editor_note": "private-editor-note"}],
        )
        result = self.get_json(CATALOG + SLUG + "/")
        self.assertNotIn("private-", json.dumps(result))
        self.assertEqual(result["images"], [])
        self.assertEqual(result["itinerary"], ["Галата"])

    def test_legacy_invalid_search_parameters_keep_the_card_available(self):
        Idea.objects.filter(slug=SLUG).update(search_parameters=[])
        self.client.raise_request_exception = False
        for headers in (JSON_ACCEPT, {"Accept": "text/html"}):
            with self.subTest(headers=headers):
                response = self.client.get(CATALOG + SLUG + "/", headers=headers)
                self.assertEqual(response.status_code, 200)
                if headers == JSON_ACCEPT:
                    links = response.json()["search_links"]
                    self.assertTrue(links["flight"].startswith("/avia/"))
                    self.assertTrue(links["hotel"].startswith("/hotels/"))
                    self.assertNotIn("departure=", links["flight"])


if __name__ == "__main__":
    suite = unittest.TestSuite(ReviewCases(name) for name in (
        "test_public_json_omits_internal_objects_in_itinerary_and_images",
        "test_legacy_invalid_search_parameters_keep_the_card_available",
    ))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(0 if result.wasSuccessful() else 1)
