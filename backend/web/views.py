"""S3 web entry points for the form, results, offer and partner transition."""

from dataclasses import replace
from hashlib import sha256
import json
import logging
from secrets import token_urlsafe
from urllib.parse import urlencode, urlsplit

from django import forms
from django.conf import settings
from django.core import signing
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST, require_http_methods

from backend.web.flight_pricing import active_rate, comparison_currency, display_price
from backend.web.flight_search import PARTNER_ERRORS, get_search, start_search


FILTERS = ("stopovers", "carrier", "airport", "time_from", "time_to", "baggage", "currency")
SIGNING_SALT = "tps.flight-handoff"
HANDOFF_LOG = logging.getLogger("tps.flight_handoff")


class FlightForm(forms.Form):
    trip = forms.ChoiceField(
        label="Маршрут", choices=(("one_way", "В одну сторону"), ("round_trip", "Туда-обратно")),
        widget=forms.RadioSelect, initial="one_way",
    )
    origin = forms.CharField(label="Откуда", max_length=100,
                             error_messages={"required": "Укажите город вылета"})
    destination = forms.CharField(label="Куда", max_length=100,
                                  error_messages={"required": "Укажите город назначения"})
    departure = forms.DateField(
        label="Туда", input_formats=["%Y-%m-%d"],
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        error_messages={"required": "Укажите дату вылета"},
    )
    return_date = forms.DateField(
        label="Обратно", required=False, input_formats=["%Y-%m-%d"],
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
    )
    travelers = forms.IntegerField(
        label="Путешественники", min_value=1, initial=1,
        error_messages={"required": "Укажите число путешественников"},
    )
    cabin = forms.ChoiceField(
        label="Класс", choices=(("economy", "Эконом"), ("business", "Бизнес")),
        initial="economy",
    )

    def clean(self):
        values = super().clean()
        if values.get("trip") == "one_way":
            self._errors.pop("return_date", None)
            values["return_date"] = None
        elif values.get("trip") == "round_trip":
            back = values.get("return_date")
            if back is None and "return_date" not in self.errors:
                self.add_error("return_date", "Укажите дату возвращения")
            elif back is not None and values.get("departure") and back < values["departure"]:
                self.add_error("return_date", "Дата возвращения раньше даты вылета")
        return values

    def criteria(self):
        values = self.cleaned_data.copy()
        for field in ("departure", "return_date"):
            values[field] = values[field].isoformat() if values[field] else ""
        return values


def as_html(request, *, default=False):
    accept = request.headers.get("Accept")
    return default if accept is None else "text/html" in accept


def current_rate():
    clock = getattr(settings, "TPS_FLIGHT_CLOCK", timezone.now)
    return active_rate(settings.TPS_FLIGHT_RATE, clock())


def requested_currency(request):
    return "EUR" if request.GET.get("currency") == "EUR" else "RUB"


def filters_from(request):
    return {name: request.GET[name] for name in FILTERS if request.GET.get(name)}


def page_url(name, *, filters=None, **kwargs):
    url = reverse(name, kwargs=kwargs)
    return f"{url}?{urlencode(filters)}" if filters else url


def redirect_to(url):
    response = HttpResponse(status=303, headers={"Location": url, "Referrer-Policy": "no-referrer"})
    return response


def error_response(request, message, status):
    if as_html(request):
        return render(request, "error.html", {"message": message}, status=status)
    return JsonResponse({"message": message}, status=status)


def owner_key(request):
    if "flight_owner" not in request.session:
        request.session["flight_owner"] = token_urlsafe(24)
    return request.session["flight_owner"]


def begin(request, criteria):
    key = start_search(owner_key(request), criteria, settings.TPS_FLIGHT_PARTNERS)
    if key is None:
        return error_response(request, "Ищем билеты… Попробуйте ещё раз через минуту", 503)
    if as_html(request):
        return redirect_to(page_url("flight_results", search=key, filters=filters_from(request)))
    return JsonResponse({"search": key, "results": page_url("flight_results", search=key)}, status=202)


@require_GET
def flight_form(request):
    initial = {name: request.GET[name] for name in FlightForm.base_fields if name in request.GET}
    return render(request, "flight_form.html", {"form": FlightForm(initial=initial)})


@require_POST
def flight_start(request):
    form = FlightForm(request.POST)
    if form.is_valid():
        return begin(request, form.criteria())
    if as_html(request):
        return render(request, "flight_form.html", {"form": form}, status=400)
    values = {name: request.POST.get(name, "") for name in form.fields}
    return JsonResponse({"errors": form.errors, "values": values}, status=400)


@require_GET
@never_cache
def flight_results(request, search):
    current = get_search(request.session.get("flight_owner"), search)
    if current is None:
        return error_response(request, "Не удалось загрузить результаты. Повторите поиск.", 404)
    if as_html(request):
        return render(request, "flight_results.html", {
            "criteria": current.criteria, "filters": filters_from(request),
            "edit_url": page_url("flight_form", filters=current.criteria),
            "retry_url": page_url("flight_retry", search=search, filters=filters_from(request)),
        })
    return JsonResponse(current.presentation(
        filters_from(request), requested_currency(request), current_rate(),
    ))


@require_POST
def flight_retry(request, search):
    current = get_search(request.session.get("flight_owner"), search)
    if current is None:
        return error_response(request, "Не удалось загрузить результаты. Повторите поиск.", 404)
    return begin(request, current.criteria)


def selected_flight(request, search, selection):
    current = get_search(request.session.get("flight_owner"), search)
    return current.selection(selection) if current else None


@require_GET
@never_cache
def flight_card(request, search, selection):
    choice = selected_flight(request, search, selection)
    if choice is None:
        return error_response(request, "Не удалось загрузить карточку. Повторите поиск.", 404)
    rate = current_rate()
    currency = comparison_currency([choice.flight], requested_currency(request), rate)
    offer = choice.present(currency, rate)
    if not as_html(request) and request.headers.get("Accept") == "application/json":
        return JsonResponse(offer)
    filters = filters_from(request)
    return render(request, "flight_card.html", {
        "offer": offer,
        "results_url": page_url("flight_results", filters=filters, search=search),
        "handoff_url": page_url("flight_handoff", filters=filters, search=search, selection=selection),
    })


def quote_result(choice):
    if choice.partner.quote_url is None:
        return "unsupported", choice.flight
    try:
        updated = choice.partner.quote(choice.flight.offer.offer_id)
    except PARTNER_ERRORS:
        return "unavailable", None
    if updated is None:
        return "sold_out", None
    changed = updated != replace(choice.flight, updated_at=updated.updated_at)
    return "changed" if changed else "unchanged", updated


def quote_details(request, search, choice):
    state, flight = quote_result(choice)
    result = {"state": state, "confirmation": None}
    if flight is None:
        return result
    rate = current_rate()
    currency = comparison_currency([choice.flight, flight], requested_currency(request), rate)
    terms = replace(choice, flight=flight).present(currency, rate)
    price = terms["price"]
    previous = display_price(choice.flight.offer, currency, rate)
    del terms["updated_at"]
    scope = [request.session["flight_owner"], search, choice.key, terms]
    digest = sha256(json.dumps(scope, sort_keys=True).encode()).hexdigest()
    result.update(
        price=price, previous=previous, terms=terms,
        confirmation=signing.dumps(digest, salt=SIGNING_SALT),
    )
    return result


def same_confirmation(provided, expected):
    try:
        return signing.loads(provided, salt=SIGNING_SALT, max_age=300) == signing.loads(
            expected, salt=SIGNING_SALT, max_age=300,
        )
    except signing.BadSignature:
        return False


@require_http_methods(["GET", "POST"])
@never_cache
def flight_handoff(request, search, selection):
    choice = selected_flight(request, search, selection)
    if choice is None:
        return error_response(request, "Не удалось загрузить карточку. Повторите поиск.", 404)
    status = 200
    html = as_html(request, default=True)
    if request.method == "GET" and html:
        details = {"state": "checking"}
    else:
        details = quote_details(request, search, choice)
    if request.method == "POST":
        submitted = request.POST.get("confirmation", "")
        confirmation = details["confirmation"]
        if confirmation and same_confirmation(submitted, confirmation):
            url = choice.partner.destination(choice.flight.offer.offer_id)
            if urlsplit(url).hostname != urlsplit(request.build_absolute_uri()).hostname:
                HANDOFF_LOG.info("partner=%s selection=%s", choice.partner.code, choice.key)
                return redirect_to(url)
            details = {"state": "unavailable", "confirmation": None}
        status = 409
        if details["state"] in {"unchanged", "unsupported"}:
            details["state"] = "changed"
    if not html:
        return JsonResponse(details, status=status)
    filters = filters_from(request)
    return render(request, "flight_handoff.html", {
        "title": choice.flight.title, "partner": choice.partner.name,
        "details": details,
        "card_url": page_url("flight_card", filters=filters, search=search, selection=selection),
        "results_url": page_url("flight_results", filters=filters, search=search),
    }, status=status)
