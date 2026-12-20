"""Guest-facing idea catalogue and published detail."""

from django import forms
from django.db import OperationalError
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from backend.web.ideas import idea_catalogue, idea_detail, published_ideas
from backend.web.models import Idea


class IdeaFilters(forms.Form):
    q = forms.CharField(label="Название", max_length=100, required=False)
    destination = forms.CharField(label="Направление", max_length=100, required=False)
    season = forms.CharField(label="Сезон", max_length=30, required=False)
    max_days = forms.IntegerField(label="Длительность до, дней", min_value=1, required=False)
    theme = forms.CharField(label="Тематика", max_length=100, required=False)


def respond(request, template, data, status=200, **context):
    if request.headers.get("Accept") == "application/json":
        return JsonResponse(data, status=status)
    return render(request, template, data | context, status=status)


@never_cache
@require_GET
def idea_list(request):
    form_data = request.GET.copy()
    if "q" in form_data:
        form_data["q"] = form_data["q"].strip()
    form = IdeaFilters(form_data or None)
    if form.is_bound and not form.is_valid():
        filters = {name: request.GET[name] for name in form.fields if name in request.GET}
        return respond(request, "idea_list.html", {
            "state": "invalid", "filters": filters, "ideas": [],
            "message": "Проверьте параметры поиска", "errors": form.errors,
        }, status=400, form=form)

    filters = {name: value for name, value in form.cleaned_data.items() if value} if form.is_bound else {}
    try:
        rows = idea_catalogue(filters)
    except OperationalError:
        return respond(request, "idea_list.html", {
            "state": "unavailable", "filters": filters, "ideas": [],
            "message": "Не удалось загрузить идеи. Проверьте соединение и повторите",
        }, status=503, form=form, retry_url=request.get_full_path())
    return respond(request, "idea_list.html", {
        "state": "ready" if rows else "empty", "filters": filters, "ideas": rows,
    }, form=form)


@never_cache
@require_GET
def idea_card(request, idea):
    try:
        row = published_ideas().get(slug=idea)
    except Idea.DoesNotExist:
        return respond(request, "idea_error.html", {"message": "Идея больше недоступна"}, status=404)
    except OperationalError:
        return respond(request, "idea_error.html", {
            "message": "Не удалось загрузить идею. Проверьте соединение и повторите",
        }, status=503, retry_url=request.get_full_path())
    result = idea_detail(row)
    return respond(request, "idea_card.html", result, idea_display=result)
