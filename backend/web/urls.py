"""Web routes for the metasearch slices."""

from django.http import HttpResponse
from django.urls import path

from backend.web import hotel_views, views


def pending_ground(request, **route_values):
    return HttpResponse("T-007", status=501)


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
    path("ground/", pending_ground, name="ground_form"),
    path("ground/search/", pending_ground, name="ground_start"),
    path("ground/search/<str:search>/", pending_ground, name="ground_results"),
    path("ground/search/<str:search>/retry/", pending_ground, name="ground_retry"),
    path("ground/search/<str:search>/offer/<str:selection>/", pending_ground, name="ground_card"),
    path("ground/search/<str:search>/offer/<str:selection>/handoff/",
         pending_ground, name="ground_handoff"),
]
