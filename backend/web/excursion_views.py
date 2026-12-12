"""Public catalogue, filter handling and excursion detail views."""

from urllib.error import HTTPError

from django import forms
from django.conf import settings
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from backend.web.excursion_catalog import ExcursionSource, InvalidPublicKey, details, results
from backend.web.metasearch import current_rate, page_url, requested_currency
from backend.web.partner import PARTNER_ERRORS


class ExcursionFilters(forms.Form):
    country = forms.CharField(label="Страна", max_length=100, required=False)
    city = forms.CharField(label="Город", max_length=100, required=False)
    date = forms.DateField(
        label="Дата", required=False, input_formats=["%Y-%m-%d"],
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
    )
    language = forms.CharField(label="Язык", max_length=100, required=False)
    format = forms.CharField(label="Формат", max_length=100, required=False)
    max_duration_minutes = forms.IntegerField(
        label="Длительность до, мин", required=False, min_value=1,
    )
    max_price = forms.CharField(
        label="Цена за человека до", required=False, max_length=24,
        widget=forms.TextInput(attrs={"inputmode": "decimal"}),
    )
    currency = forms.ChoiceField(
        label="Валюта", choices=(("RUB", "₽"), ("EUR", "€")), required=False, initial="RUB",
    )

    def criteria(self):
        return {key: value.isoformat() if key == "date" else value
                for key, value in self.cleaned_data.items() if value not in (None, "")}


def source():
    return ExcursionSource(settings.TPS_EXCURSION_SOURCE_URL,
                           getattr(settings, "TPS_EXCURSION_TIMEOUT", 2))


def current_time():
    return getattr(settings, "TPS_EXCURSION_CLOCK", timezone.now)()


def json_requested(request):
    return request.headers.get("Accept") == "application/json"


def failure(filters, state, message):
    return {"state": state, "filters": filters, "currency": None, "excursions": [], "message": message}


@require_GET
@never_cache
def excursion_catalog(request):
    form = ExcursionFilters(request.GET or None)
    filters = {}
    if form.is_bound and not form.is_valid():
        values = {key: request.GET[key] for key in form.fields if key in request.GET}
        payload = failure(values, "invalid", "Проверьте параметры поиска")
        payload["errors"] = form.errors
        status = 400
    else:
        filters = form.criteria() if form.is_bound else {}
        try:
            payload = results(source().catalogue(), filters, requested_currency(request),
                              current_rate(), current_time())
            status = 200
        except PARTNER_ERRORS:
            payload = failure(filters, "unavailable", "Не удалось загрузить экскурсии. Проверьте соединение и повторите")
            status = 503
    if json_requested(request):
        return JsonResponse(payload, status=status)
    if status == 200:
        link_filters = dict(filters)
        if payload["currency"] is None:
            link_filters["display"] = "original"
        for item in payload["excursions"]:
            item["url"] = page_url("excursion_card", filters=link_filters, excursion=item["slug"])
    return render(request, "excursion_catalog.html", {"form": form, "catalogue": payload, "retry_url": request.get_full_path()}, status=status)


def card_error(request, filters, status, *, invalid_key=False):
    if status == 404:
        message = "Экскурсия не найдена"
    elif invalid_key:
        message = "Не удалось открыть экскурсию. Вернитесь в каталог"
    else:
        message = "Не удалось загрузить экскурсию. Проверьте соединение и повторите"
    if json_requested(request):
        return JsonResponse({"message": message}, status=status)
    retry_url = request.get_full_path() if status == 503 and not invalid_key else None
    return render(request, "excursion_error.html", {
        "message": message, "retry_url": retry_url,
        "catalogue_url": page_url("excursion_catalog", filters=filters),
    }, status=status)


@require_GET
@never_cache
def excursion_card(request, excursion):
    form = ExcursionFilters(request.GET)
    filters = form.criteria() if form.is_valid() else {}
    try:
        item = source().excursion(excursion)
    except HTTPError as error:
        return card_error(request, filters, 404 if error.code == 404 else 503)
    except InvalidPublicKey:
        return card_error(request, filters, 503, invalid_key=True)
    except PARTNER_ERRORS:
        return card_error(request, filters, 503)
    card = details(item, filters, requested_currency(request), current_rate(), current_time(),
                   original_prices=request.GET.get("display") == "original")
    if json_requested(request):
        return JsonResponse(card)
    return render(request, "excursion_card.html", {
        "excursion": card, "catalogue_url": page_url("excursion_catalog", filters=filters),
        "available": any(session["available"] for session in card["sessions"]),
    })
