"""Web routes for the metasearch slices."""

from django.urls import path

from backend.web import excursion_views, ground_views, hotel_views, order_views, tour_views, views


urlpatterns = [
    path("avia/", views.flight_form, name="flight_form"),
    path("avia/search/", views.flight_start, name="flight_start"),
    path("avia/search/<str:search>/", views.flight_results, name="flight_results"),
    path("avia/search/<str:search>/retry/", views.flight_retry, name="flight_retry"),
    path("avia/search/<str:search>/offer/<str:selection>/", views.flight_card, name="flight_card"),
    path("avia/search/<str:search>/offer/<str:selection>/handoff/",
         views.flight_handoff, name="flight_handoff"),
    path("hotels/photos/<slug:photo>.jpg", hotel_views.hotel_photo, name="hotel_photo"),
    path("hotels/", hotel_views.hotel_form, name="hotel_form"),
    path("hotels/search/", hotel_views.hotel_start, name="hotel_start"),
    path("hotels/search/<str:search>/", hotel_views.hotel_results, name="hotel_results"),
    path("hotels/search/<str:search>/retry/", hotel_views.hotel_retry, name="hotel_retry"),
    path("hotels/search/<str:search>/hotel/<str:hotel>/", hotel_views.hotel_card, name="hotel_card"),
    path("hotels/search/<str:search>/offer/<str:selection>/handoff/",
         hotel_views.hotel_handoff, name="hotel_handoff"),
    path("ground/", ground_views.ground_form, name="ground_form"),
    path("ground/search/", ground_views.ground_start, name="ground_start"),
    path("ground/search/<str:search>/", ground_views.ground_results, name="ground_results"),
    path("ground/search/<str:search>/retry/", ground_views.ground_retry, name="ground_retry"),
    path("ground/search/<str:search>/offer/<str:selection>/", ground_views.ground_card, name="ground_card"),
    path("ground/search/<str:search>/offer/<str:selection>/handoff/",
         ground_views.ground_handoff, name="ground_handoff"),
    path("tours/", tour_views.tour_form, name="tour_form"),
    path("tours/search/", tour_views.tour_start, name="tour_start"),
    path("tours/search/<str:search>/", tour_views.tour_results, name="tour_results"),
    path("tours/search/<str:search>/retry/", tour_views.tour_retry, name="tour_retry"),
    path("tours/search/<str:search>/offer/<str:selection>/", tour_views.tour_card, name="tour_card"),
    path("tours/search/<str:search>/offer/<str:selection>/handoff/",
         tour_views.tour_handoff, name="tour_handoff"),
    path("excursions/", excursion_views.excursion_catalog, name="excursion_catalog"),
    path("excursions/<slug:excursion>/", excursion_views.excursion_card, name="excursion_card"),
    path("account/register/", order_views.account_register, name="account_register"),
    path("account/verify/", order_views.account_verify, name="account_verify"),
    path("account/login/", order_views.account_login, name="account_login"),
    path("excursions/<slug:excursion>/checkout/", order_views.excursion_checkout, name="excursion_checkout"),
    path("orders/", order_views.order_list, name="order_list"),
    path("orders/<str:order>/", order_views.order_detail, name="order_detail"),
    path("orders/<str:order>/pay/", order_views.order_pay, name="order_pay"),
    path("orders/<str:order>/reconcile/", order_views.order_reconcile, name="order_reconcile"),
    path("orders/<str:order>/cancel/", order_views.order_cancel, name="order_cancel"),
]
