"""Shared request and partner handoff behavior for metasearch sections."""

from dataclasses import replace
from hashlib import sha256
import json
from secrets import token_urlsafe
from urllib.parse import urlencode, urlsplit

from django.conf import settings
from django.core import signing
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone

from backend.web.flight_pricing import active_rate, comparison_currency, display_price
from backend.web.partner import PARTNER_ERRORS


OWNER_KEY = "flight_owner"  # Preserve searches already bound to the Avia session key.


def as_html(request, *, default=False):
    accept = request.headers.get("Accept")
    return default if accept is None else "text/html" in accept


def current_rate():
    clock = getattr(settings, "TPS_FLIGHT_CLOCK", timezone.now)
    return active_rate(settings.TPS_FLIGHT_RATE, clock())


def requested_currency(request):
    return "EUR" if request.GET.get("currency") == "EUR" else "RUB"


def page_url(name, *, filters=None, **kwargs):
    url = reverse(name, kwargs=kwargs)
    return f"{url}?{urlencode(filters)}" if filters else url


def redirect_to(url):
    return HttpResponse(status=303, headers={"Location": url, "Referrer-Policy": "no-referrer"})


def error_response(request, message, status, *, form_url="flight_form"):
    if as_html(request):
        return render(
            request, "error.html", {"message": message, "form_url": reverse(form_url)}, status=status,
        )
    return JsonResponse({"message": message}, status=status)


def owner_key(request):
    if OWNER_KEY not in request.session:
        request.session[OWNER_KEY] = token_urlsafe(24)
    return request.session[OWNER_KEY]


def start_response(request, key, *, results_url, filters, busy_message, form_url):
    if key is None:
        return error_response(request, busy_message, 503, form_url=form_url)
    if as_html(request):
        return redirect_to(page_url(results_url, search=key, filters=filters))
    return JsonResponse({"search": key, "results": page_url(results_url, search=key)}, status=202)


def invalid_form(request, form, template, **context):
    if as_html(request):
        return render(request, template, {"form": form, **context}, status=400)
    values = {name: request.POST.get(name, "") for name in form.fields}
    return JsonResponse({"errors": form.errors, "values": values}, status=400)


def quote_result(choice):
    if choice.partner.quote_url is None:
        return "unsupported", choice.entry
    try:
        updated = choice.partner.quote(choice.entry)
    except PARTNER_ERRORS:
        return "unavailable", None
    if updated is None:
        return "sold_out", None
    changed = updated != replace(choice.entry, updated_at=updated.updated_at)
    return "changed" if changed else "unchanged", updated


def quote_details(request, search, choice, present, salt, comparison_entries):
    state, entry = quote_result(choice)
    result = {"state": state, "confirmation": None}
    if entry is None:
        return result
    rate = current_rate()
    currency = comparison_currency([choice.entry, entry, *comparison_entries], requested_currency(request), rate)
    terms = present(choice, entry, currency, rate)
    previous = display_price(choice.entry.offer, currency, rate)
    del terms["updated_at"]
    scope = [request.session[OWNER_KEY], search, choice.key, terms]
    digest = sha256(json.dumps(scope, sort_keys=True).encode()).hexdigest()
    result.update(
        price=terms["price"], previous=previous, terms=terms,
        confirmation=signing.dumps(digest, salt=salt),
    )
    return result


def same_confirmation(provided, expected, salt):
    try:
        return signing.loads(provided, salt=salt, max_age=300) == signing.loads(
            expected, salt=salt, max_age=300,
        )
    except signing.BadSignature:
        return False


def handoff_response(request, search, choice, *, present, salt, logger, context, comparison_entries=()):
    html = as_html(request, default=True)
    status = 200
    if request.method == "GET" and html:
        details = {"state": "checking"}
    else:
        details = quote_details(request, search, choice, present, salt, comparison_entries)
    if request.method == "POST":
        submitted = request.POST.get("confirmation", "")
        confirmation = details["confirmation"]
        if confirmation and same_confirmation(submitted, confirmation, salt):
            url = choice.partner.destination(choice.entry.offer.offer_id)
            if urlsplit(url).hostname != urlsplit(request.build_absolute_uri()).hostname:
                logger.info("partner=%s selection=%s", choice.partner.code, choice.key)
                return redirect_to(url)
            details = {"state": "unavailable", "confirmation": None}
        status = 409
        if details["state"] in {"unchanged", "unsupported"}:
            details["state"] = "changed"
    if not html:
        return JsonResponse(details, status=status)
    return render(request, "partner_handoff.html", {**context, "details": details}, status=status)
