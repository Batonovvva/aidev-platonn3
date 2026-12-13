"""Check that a nonconvertible result keeps its original price through handoff."""

from test_mvp_s6_tours import TourSearchAcceptanceTests


case = TourSearchAcceptanceTests()
case.setUp()
try:
    case.partner.rows["alpha"][0]["currency"] = "USD"
    case.partner.rows["beta"][0]["cost"].update(currency="EUR", amount_minor=77_000)
    results = case.start()
    payload = case.await_results(results, currency="RUB", max_price="500")
    assert payload["currency"] is None
    assert "курс" in payload["price_filter_notice"].lower()
    beta = next(offer for offer in payload["offers"] if offer["partner"] == "Партнёр туров B")
    details = case.offer_url(results, beta)
    for result in (
        beta,
        case.read(details, currency="RUB", max_price="500"),
        case.read(details + "handoff/", currency="RUB", max_price="500"),
    ):
        assert (result["price"]["currency"], result["price"]["total_minor"]) == ("EUR", 77_000), (
            "the shown price must remain 770 EUR without a common display currency"
        )
    print("Nonconvertible results, card and handoff preserve 770 EUR.")
finally:
    case.doCleanups()
