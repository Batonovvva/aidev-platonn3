"""Avia web entry points."""

import logging

from django import forms
from django.conf import settings
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST, require_http_methods

from backend.web.flight_pricing import comparison_currency
from backend.web.flight_search import get_search, present_flight, presentation, start_search
from backend.web.ideas import search_idea
from backend.web.metasearch import (
    OWNER_KEY, as_html, current_rate, error_response, handoff_response, invalid_form,
    owner_key, page_url, requested_currency, start_response,
)


FILTERS = ("stopovers", "carrier", "airport", "time_from", "time_to", "baggage", "currency")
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


def filters_from(request):
    filters = {name: request.GET[name] for name in FILTERS if request.GET.get(name)}
    sort = request.GET.get("sort")
    if sort in ("price", "time"):
        filters["sort"] = sort
    return filters


def begin(request, criteria):
    key = start_search(owner_key(request), criteria, settings.TPS_FLIGHT_PARTNERS)
    return start_response(
        request, key, results_url="flight_results", filters=filters_from(request),
        busy_message="Ищем билеты… Попробуйте ещё раз через минуту", form_url="flight_form",
    )


@require_GET
def home(request):
    return render(request, "home.html")


@require_GET
def flight_form(request):
    initial = {name: request.GET[name] for name in FlightForm.base_fields if name in request.GET}
    return render(request, "flight_form.html", {
        "form": FlightForm(initial=initial), "idea": search_idea(request.GET.get("idea")),
    })


@require_POST
def flight_start(request):
    form = FlightForm(request.POST)
    if form.is_valid():
        return begin(request, form.criteria())
    return invalid_form(request, form, "flight_form.html", idea=search_idea(request.POST.get("idea")))


@require_GET
@never_cache
def flight_results(request, search):
    current = get_search(request.session.get(OWNER_KEY), search)
    if current is None:
        return error_response(request, "Не удалось загрузить результаты. Повторите поиск.", 404)
    if as_html(request):
        return render(request, "flight_results.html", {
            "criteria": current.criteria, "filters": filters_from(request),
            "edit_url": page_url("flight_form", filters=current.criteria),
            "retry_url": page_url("flight_retry", search=search, filters=filters_from(request)),
        })
    return JsonResponse(presentation(
        current, filters_from(request), requested_currency(request), current_rate(),
    ))


@require_POST
def flight_retry(request, search):
    current = get_search(request.session.get(OWNER_KEY), search)
    if current is None:
        return error_response(request, "Не удалось загрузить результаты. Повторите поиск.", 404)
    return begin(request, current.criteria)


def selected_flight(request, search, selection):
    current = get_search(request.session.get(OWNER_KEY), search)
    return current.selection(selection) if current else None


@require_GET
@never_cache
def flight_card(request, search, selection):
    choice = selected_flight(request, search, selection)
    if choice is None:
        return error_response(request, "Не удалось загрузить карточку. Повторите поиск.", 404)
    rate = current_rate()
    currency = comparison_currency([choice.entry], requested_currency(request), rate)
    offer = present_flight(choice, choice.entry, currency, rate)
    if not as_html(request) and request.headers.get("Accept") == "application/json":
        return JsonResponse(offer)
    filters = filters_from(request)
    return render(request, "flight_card.html", {
        "offer": offer,
        "results_url": page_url("flight_results", filters=filters, search=search),
        "handoff_url": page_url("flight_handoff", filters=filters, search=search, selection=selection),
    })


@require_http_methods(["GET", "POST"])
@never_cache
def flight_handoff(request, search, selection):
    choice = selected_flight(request, search, selection)
    if choice is None:
        return error_response(request, "Не удалось загрузить карточку. Повторите поиск.", 404)
    filters = filters_from(request)
    return handoff_response(
        request, search, choice, present=present_flight, salt="tps.flight-handoff",
        logger=HANDOFF_LOG, context={
            "title": choice.entry.title, "partner": choice.partner.name,
            "card_url": page_url("flight_card", filters=filters, search=search, selection=selection),
            "results_url": page_url("flight_results", filters=filters, search=search),
        },
    )
