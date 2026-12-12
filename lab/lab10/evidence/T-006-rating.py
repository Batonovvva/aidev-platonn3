from django.test import override_settings

from test_mvp_s4_hotels import HotelSearchAcceptanceTests


case = HotelSearchAcceptanceTests()
case.setUp()
try:
    case.partner.rows["alpha"][0]["hotel"]["rating"] = 10 ** 400
    with override_settings(TPS_HOTEL_IDENTITY={}):
        hotels = case.await_results(case.start())["hotels"]
    alpha = next(group for group in hotels if group["offers"][0]["partner"] == "Турсвод")
    assert alpha["rating"] is None, "out-of-range rating must be omitted"
    assert len(hotels) == 2, "both sources must complete"
    print("Both sources completed; rating outside the browser's numeric range was omitted.")
finally:
    case.doCleanups()
