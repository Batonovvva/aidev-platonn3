"""Hotel form, grouped results, offer comparison and partner handoff."""

import logging
from pathlib import Path

from django import forms
from django.conf import settings
from django.http import FileResponse, JsonResponse
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST, require_http_methods

from backend.web.hotel_search import SEARCHES, hotel_key, present_tariff, presentation, start_search
from backend.web.ideas import search_idea
from backend.web.metasearch import (
    OWNER_KEY, as_html, current_rate, error_response, handoff_response, invalid_form,
    owner_key, page_url, requested_currency, start_response,
)


FILTERS = ("room_type", "meal", "currency")
HANDOFF_LOG = logging.getLogger("tps.hotel_handoff")


class HotelForm(forms.Form):
    destination = forms.CharField(label="Куда", max_length=100,
                                  error_messages={"required": "Укажите направление"})
    check_in = forms.DateField(
        label="Заезд", input_formats=["%Y-%m-%d"],
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        error_messages={"required": "Укажите дату заезда"},
    )
    check_out = forms.DateField(
        label="Выезд", input_formats=["%Y-%m-%d"],
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        error_messages={"required": "Укажите дату выезда"},
    )
    travelers = forms.IntegerField(
        label="Путешественники", min_value=1, initial=1,
        error_messages={"required": "Укажите число путешественников"},
    )
    rooms = forms.IntegerField(
        label="Номера", min_value=1, initial=1,
        error_messages={"required": "Укажите число номеров"},
    )

    def clean(self):
        values = super().clean()
        check_in, check_out = values.get("check_in"), values.get("check_out")
        if check_in and check_out and check_out <= check_in:
            self.add_error("check_out", "Дата выезда должна быть позже даты заезда")
        return values

    def criteria(self):
        return self.cleaned_data | {
            name: self.cleaned_data[name].isoformat() for name in ("check_in", "check_out")
        }


def filters_from(request):
    return {name: request.GET[name] for name in FILTERS if request.GET.get(name)}


def begin(request, criteria):
    key = start_search(owner_key(request), criteria, settings.TPS_HOTEL_PARTNERS)
    return start_response(
        request, key, results_url="hotel_results", filters=filters_from(request),
        busy_message="Не удалось начать поиск. Попробуйте ещё раз через минуту", form_url="hotel_form",
    )


def missing(request):
    return error_response(
        request, "Не удалось загрузить отель. Повторите поиск.", 404, form_url="hotel_form",
    )


@require_GET
def hotel_form(request):
    initial = {name: request.GET[name] for name in HotelForm.base_fields if name in request.GET}
    return render(request, "hotel_form.html", {
        "form": HotelForm(initial=initial), "idea": search_idea(request.GET.get("idea")),
    })


@require_POST
def hotel_start(request):
    form = HotelForm(request.POST)
    if form.is_valid():
        return begin(request, form.criteria())
    return invalid_form(request, form, "hotel_form.html", idea=search_idea(request.POST.get("idea")))


@require_GET
@never_cache
def hotel_results(request, search):
    current = SEARCHES.get(request.session.get(OWNER_KEY), search)
    if current is None:
        return missing(request)
    filters = filters_from(request)
    if as_html(request):
        return render(request, "hotel_results.html", {
            "criteria": current.criteria, "filters": filters,
            "edit_url": page_url("hotel_form", filters=current.criteria),
            "retry_url": page_url("hotel_retry", search=search, filters=filters),
        })
    return JsonResponse(presentation(
        current, search, settings.TPS_HOTEL_IDENTITY, filters,
        requested_currency(request), current_rate(),
    ))


@require_POST
def hotel_retry(request, search):
    current = SEARCHES.get(request.session.get(OWNER_KEY), search)
    if current is None:
        return missing(request)
    return begin(request, current.criteria)


@require_GET
@never_cache
def hotel_card(request, search, hotel):
    current = SEARCHES.get(request.session.get(OWNER_KEY), search)
    if current is None:
        return missing(request)
    groups = presentation(
        current, search, settings.TPS_HOTEL_IDENTITY, {}, requested_currency(request), current_rate(),
    )["hotels"]
    group = next((item for item in groups if item["hotel"] == hotel), None)
    if group is None:
        return missing(request)
    if request.headers.get("Accept") == "application/json":
        return JsonResponse(group)
    filters = filters_from(request)
    return render(request, "hotel_card.html", {
        "group": group,
        "results_url": page_url("hotel_results", filters=filters, search=search),
        "offers": [
            {
                **offer, "handoff_url": page_url(
                    "hotel_handoff", filters=filters, search=search, selection=offer["selection"],
                ),
            }
            for offer in group["offers"]
        ],
    })


@require_http_methods(["GET", "POST"])
@never_cache
def hotel_handoff(request, search, selection):
    current = SEARCHES.get(request.session.get(OWNER_KEY), search)
    choice = current.selection(selection) if current else None
    if choice is None:
        return missing(request)
    key = hotel_key(search, choice, settings.TPS_HOTEL_IDENTITY)
    filters = filters_from(request)
    return handoff_response(
        request, search, choice, present=present_tariff, salt="tps.hotel-handoff",
        logger=HANDOFF_LOG, context={
            "title": choice.entry.hotel.title, "partner": choice.partner.name,
            "card_url": page_url("hotel_card", filters=filters, search=search, hotel=key),
            "results_url": page_url("hotel_results", filters=filters, search=search),
        },
    )


@require_GET
def hotel_photo(request, photo):
    """Serve the prescribed visual placeholder on the test stand."""
    asset = Path(__file__).with_name("assets") / "hotel-photo.jpg"
    return FileResponse(asset.open("rb"), content_type="image/jpeg")
