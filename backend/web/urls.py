"""Web routes for the metasearch slices."""

from django.http import HttpResponse
from django.urls import path

from backend.web import ground_views, hotel_views, views


def pending_tours(request, **route_values):
    return HttpResponse("T-008", status=501)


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
    path("tours/", pending_tours, name="tour_form"),
    path("tours/search/", pending_tours, name="tour_start"),
    path("tours/search/<str:search>/", pending_tours, name="tour_results"),
    path("tours/search/<str:search>/retry/", pending_tours, name="tour_retry"),
    path("tours/search/<str:search>/offer/<str:selection>/", pending_tours, name="tour_card"),
    path("tours/search/<str:search>/offer/<str:selection>/handoff/",
         pending_tours, name="tour_handoff"),
]
