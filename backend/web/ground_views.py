"""Train and bus form, results, trip details and partner transition."""

import logging

from django import forms
from django.conf import settings
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST, require_http_methods

from backend.web.flight_pricing import comparison_currency
from backend.web.ground_search import SEARCHES, present_trip, presentation, start_search
from backend.web.metasearch import (
    OWNER_KEY, as_html, current_rate, error_response, handoff_response, invalid_form,
    owner_key, page_url, requested_currency, start_response,
)


FILTERS = ("transport", "carrier", "time_from", "time_to", "stopovers", "currency")
HANDOFF_LOG = logging.getLogger("tps.ground_handoff")


class GroundForm(forms.Form):
    origin = forms.CharField(label="Откуда", max_length=100,
                             error_messages={"required": "Укажите пункт отправления"})
    destination = forms.CharField(label="Куда", max_length=100,
                                  error_messages={"required": "Укажите пункт прибытия"})
    departure = forms.DateField(
        label="Дата отправления", input_formats=["%Y-%m-%d"],
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        error_messages={"required": "Укажите дату отправления"},
    )
    travelers = forms.IntegerField(
        label="Путешественники", min_value=1, initial=1,
        error_messages={"required": "Укажите число путешественников"},
    )

    def criteria(self):
        return self.cleaned_data | {"departure": self.cleaned_data["departure"].isoformat()}


def filters_from(request):
    return {name: request.GET[name] for name in FILTERS if request.GET.get(name)}


def begin(request, criteria):
    key = start_search(owner_key(request), criteria, settings.TPS_GROUND_PARTNERS)
    return start_response(
        request, key, results_url="ground_results", filters=filters_from(request),
        busy_message="Не удалось начать поиск. Попробуйте ещё раз через минуту", form_url="ground_form",
    )


def missing(request):
    return error_response(
        request, "Не удалось загрузить рейс. Повторите поиск.", 404, form_url="ground_form",
    )


@require_GET
def ground_form(request):
    initial = {name: request.GET[name] for name in GroundForm.base_fields if name in request.GET}
    return render(request, "ground_form.html", {"form": GroundForm(initial=initial)})


@require_POST
def ground_start(request):
    form = GroundForm(request.POST)
    if form.is_valid():
        return begin(request, form.criteria())
    return invalid_form(request, form, "ground_form.html")


@require_GET
@never_cache
def ground_results(request, search):
    current = SEARCHES.get(request.session.get(OWNER_KEY), search)
    if current is None:
        return missing(request)
    filters = filters_from(request)
    if as_html(request):
        return render(request, "ground_results.html", {
            "criteria": current.criteria, "filters": filters,
            "edit_url": page_url("ground_form", filters=current.criteria),
            "retry_url": page_url("ground_retry", search=search, filters=filters),
        })
    return JsonResponse(presentation(current, filters, requested_currency(request), current_rate()))


@require_POST
def ground_retry(request, search):
    current = SEARCHES.get(request.session.get(OWNER_KEY), search)
    if current is None:
        return missing(request)
    return begin(request, current.criteria)


def selected_trip(request, search, selection):
    current = SEARCHES.get(request.session.get(OWNER_KEY), search)
    return current.selection(selection) if current else None


@require_GET
@never_cache
def ground_card(request, search, selection):
    choice = selected_trip(request, search, selection)
    if choice is None:
        return missing(request)
    rate = current_rate()
    currency = comparison_currency([choice.entry], requested_currency(request), rate)
    offer = present_trip(choice, choice.entry, currency, rate)
    if request.headers.get("Accept") == "application/json":
        return JsonResponse(offer)
    filters = filters_from(request)
    return render(request, "ground_card.html", {
        "offer": offer,
        "results_url": page_url("ground_results", filters=filters, search=search),
        "handoff_url": page_url("ground_handoff", filters=filters, search=search, selection=selection),
    })


@require_http_methods(["GET", "POST"])
@never_cache
def ground_handoff(request, search, selection):
    choice = selected_trip(request, search, selection)
    if choice is None:
        return missing(request)
    filters = filters_from(request)
    return handoff_response(
        request, search, choice, present=present_trip, salt="tps.ground-handoff",
        logger=HANDOFF_LOG, context={
            "title": choice.entry.title, "partner": choice.partner.name,
            "card_url": page_url("ground_card", filters=filters, search=search, selection=selection),
            "results_url": page_url("ground_results", filters=filters, search=search),
        },
    )
