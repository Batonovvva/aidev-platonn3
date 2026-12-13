"""Tour search form, group prices and partner transition."""

import logging

from django import forms
from django.conf import settings
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST, require_http_methods

from backend.web.flight_pricing import comparison_currency
from backend.web.metasearch import (
    OWNER_KEY, as_html, current_rate, error_response, handoff_response, invalid_form,
    owner_key, page_url, requested_currency, start_response,
)
from backend.web.tour_search import SEARCHES, matching_selections, present_tour, presentation, start_search


FILTERS = ("date_from", "date_to", "duration_days", "meal", "hotel_category", "max_price", "currency")
HANDOFF_LOG = logging.getLogger("tps.tour_handoff")


class TourForm(forms.Form):
    origin = forms.CharField(label="Откуда", max_length=100,
                             error_messages={"required": "Укажите локацию отправления"})
    destination = forms.CharField(label="Куда", max_length=100,
                                  error_messages={"required": "Укажите направление"})
    start_from = forms.DateField(
        label="Дата выезда от", required=False, input_formats=["%Y-%m-%d"],
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
    )
    start_to = forms.DateField(
        label="Дата выезда до", required=False, input_formats=["%Y-%m-%d"],
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
    )
    duration_days = forms.IntegerField(label="Длительность, дней", min_value=1, required=False)
    travelers = forms.IntegerField(
        label="Путешественники", min_value=1, initial=1,
        error_messages={"required": "Укажите число путешественников"},
    )

    def clean(self):
        values = super().clean()
        start_from, start_to = values.get("start_from"), values.get("start_to")
        if "start_from" in self.errors or "start_to" in self.errors:
            return values
        if start_from and not start_to:
            self.add_error("start_to", "Укажите последнюю дату выезда")
        elif start_to and not start_from:
            self.add_error("start_from", "Укажите первую дату выезда")
        elif start_from and start_to < start_from:
            self.add_error("start_to", "Последняя дата выезда не может быть раньше первой")
        elif not start_from and not values.get("duration_days") and "duration_days" not in self.errors:
            self.add_error("duration_days", "Укажите даты выезда или длительность тура")
        return values

    def criteria(self):
        values = self.cleaned_data
        return values | {
            "start_from": values["start_from"].isoformat() if values["start_from"] else "",
            "start_to": values["start_to"].isoformat() if values["start_to"] else "",
            "duration_days": values["duration_days"] or "",
        }


def filters_from(request):
    return {name: request.GET[name] for name in FILTERS if request.GET.get(name)}


def begin(request, criteria):
    key = start_search(owner_key(request), criteria, settings.TPS_TOUR_PARTNERS)
    return start_response(
        request, key, results_url="tour_results", filters=filters_from(request),
        busy_message="Не удалось начать поиск. Попробуйте ещё раз через минуту", form_url="tour_form",
    )


def missing(request):
    return error_response(
        request, "Не удалось загрузить тур. Повторите поиск.", 404, form_url="tour_form",
    )


@require_GET
def tour_form(request):
    initial = {name: request.GET[name] for name in TourForm.base_fields if name in request.GET}
    return render(request, "tour_form.html", {"form": TourForm(initial=initial)})


@require_POST
def tour_start(request):
    form = TourForm(request.POST)
    if form.is_valid():
        return begin(request, form.criteria())
    return invalid_form(request, form, "tour_form.html")


@require_GET
@never_cache
def tour_results(request, search):
    current = SEARCHES.get(request.session.get(OWNER_KEY), search)
    if current is None:
        return missing(request)
    filters = filters_from(request)
    if as_html(request):
        return render(request, "tour_results.html", {
            "criteria": current.criteria, "filters": filters,
            "edit_url": page_url("tour_form", filters=current.criteria),
            "retry_url": page_url("tour_retry", search=search, filters=filters),
        })
    return JsonResponse(presentation(current, filters, requested_currency(request), current_rate()))


@require_POST
def tour_retry(request, search):
    current = SEARCHES.get(request.session.get(OWNER_KEY), search)
    if current is None:
        return missing(request)
    return begin(request, current.criteria)


def selected_tour(request, search, selection):
    current = SEARCHES.get(request.session.get(OWNER_KEY), search)
    return current, current.selection(selection) if current else None


@require_GET
@never_cache
def tour_card(request, search, selection):
    current, choice = selected_tour(request, search, selection)
    if choice is None:
        return missing(request)
    rate = current_rate()
    filters = filters_from(request)
    entries = [item.entry for item in matching_selections(current.snapshot()[1], filters)]
    currency = comparison_currency([choice.entry, *entries], requested_currency(request), rate)
    offer = present_tour(choice, choice.entry, currency, rate)
    if request.headers.get("Accept") == "application/json":
        return JsonResponse(offer)
    return render(request, "tour_card.html", {
        "offer": offer,
        "results_url": page_url("tour_results", filters=filters, search=search),
        "handoff_url": page_url("tour_handoff", filters=filters, search=search, selection=selection),
    })


@require_http_methods(["GET", "POST"])
@never_cache
def tour_handoff(request, search, selection):
    current, choice = selected_tour(request, search, selection)
    if choice is None:
        return missing(request)
    filters = filters_from(request)
    return handoff_response(
        request, search, choice, present=present_tour, salt="tps.tour-handoff",
        logger=HANDOFF_LOG,
        comparison_entries=[item.entry for item in matching_selections(current.snapshot()[1], filters)],
        context={
            "title": choice.entry.title, "partner": choice.partner.name,
            "card_url": page_url("tour_card", filters=filters, search=search, selection=selection),
            "results_url": page_url("tour_results", filters=filters, search=search),
        },
    )
