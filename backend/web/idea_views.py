"""HTTP entry points reserved for the S9 acceptance tests."""

from django.http import HttpResponse


def pending_idea(request, **route_values):
    return HttpResponse("T-011", status=501)
