"""HTTP entry points reserved for the S8 acceptance tests."""

from django.http import HttpResponse


def pending_order(request, **route_values):
    return HttpResponse("T-010", status=501)
