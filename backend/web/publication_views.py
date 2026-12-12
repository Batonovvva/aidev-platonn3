"""HTTP entry points reserved for the S10 acceptance tests."""

from django.http import HttpResponse


def pending_publication(request, **route_values):
    return HttpResponse("T-012", status=501)
