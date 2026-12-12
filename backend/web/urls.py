"""Web routes for the metasearch slices."""

from django.http import HttpResponse
from django.urls import path

from backend.web import views


def pending_hotels(request, **route_values):
    return HttpResponse("T-006", status=501)


urlpatterns = [
    path("avia/", views.flight_form, name="flight_form"),
    path("avia/search/", views.flight_start, name="flight_start"),
    path("avia/search/<str:search>/", views.flight_results, name="flight_results"),
    path("avia/search/<str:search>/retry/", views.flight_retry, name="flight_retry"),
    path("avia/search/<str:search>/offer/<str:selection>/", views.flight_card, name="flight_card"),
    path("avia/search/<str:search>/offer/<str:selection>/handoff/",
         views.flight_handoff, name="flight_handoff"),
    path("hotels/", pending_hotels, name="hotel_form"),
    path("hotels/search/", pending_hotels, name="hotel_start"),
    path("hotels/search/<str:search>/", pending_hotels, name="hotel_results"),
    path("hotels/search/<str:search>/retry/", pending_hotels, name="hotel_retry"),
    path("hotels/search/<str:search>/hotel/<str:hotel>/", pending_hotels, name="hotel_card"),
    path("hotels/search/<str:search>/offer/<str:selection>/handoff/",
         pending_hotels, name="hotel_handoff"),
]
