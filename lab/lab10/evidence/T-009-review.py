"""Repeat the catalogue's supplier-key and unavailable-rate review checks."""

from unittest import TestCase, main

from django.test import override_settings

import test_mvp_s7_excursions as fixture


class CatalogueReviewChecks(TestCase):
    def setUp(self):
        self.catalogue = fixture.ExcursionCatalogAcceptanceTests()
        self.catalogue.setUp()
        self.addCleanup(self.catalogue.doCleanups)

    def test_supplier_ref_cannot_be_used_as_public_slug(self):
        row = self.catalogue.supplier.rows[0]
        for ref in (row["ref"], row["sessions"][0]["ref"]):
            with self.subTest(ref_type=ref.split("-")[1]):
                row["slug"] = ref
                detail = f"{fixture.CATALOG}{ref}/"
                for path, headers in ((fixture.CATALOG, fixture.JSON_ACCEPT),
                                      (detail, fixture.JSON_ACCEPT), (detail, fixture.HTML_ACCEPT)):
                    response = self.catalogue.client.get(path, headers=headers)
                    self.assertEqual(response.status_code, 503)
                    self.assertNotIn(ref, response.content.decode())

    def test_price_filter_requires_an_active_session_even_when_rate_is_unavailable(self):
        self.catalogue.supplier.rows[0]["sessions"] = []
        self.catalogue.supplier.rows[1]["sessions"][0]["currency"] = "EUR"
        with override_settings(TPS_FLIGHT_RATE=None):
            data = self.catalogue.catalog(currency="EUR", max_price="1")
        self.assertIn("курс", data["price_filter_notice"].lower())
        self.assertEqual({row["slug"] for row in data["excursions"]},
                         {"bazaar-coffee", "bosphorus-sunset"})
        self.assertTrue(all(row["next_session"] for row in data["excursions"]))


if __name__ == "__main__":
    main(verbosity=2)
