"""Public routes reserved for the S3 RED checks."""

from django.http import HttpResponse
from django.urls import path


def pending(request, **route_values):
    return HttpResponse("T-005", status=501)


urlpatterns = [
    path("avia/", pending),
    path("avia/search/", pending),
    path("avia/search/<str:search>/", pending),
    path("avia/search/<str:search>/retry/", pending),
    path("avia/search/<str:search>/offer/<str:selection>/", pending),
    path("avia/search/<str:search>/offer/<str:selection>/handoff/", pending),
]
