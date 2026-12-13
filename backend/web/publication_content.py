"""Validation of fields and images before an idea revision is written."""

import json
from io import BytesIO

from django import forms
from PIL import Image, ImageOps

from backend.web.ideas import iso_day


MAX_IMAGE_BYTES = 2 * 1024 * 1024
MAX_IMAGE_PIXELS = 12_000_000
IMAGE_FORMATS = ("JPEG", "PNG")


class ContentError(Exception):
    pass


class IdeaFields(forms.Form):
    title = forms.CharField(max_length=250)
    description = forms.CharField(max_length=10_000)
    author_name = forms.CharField(max_length=100)
    destination = forms.CharField(max_length=100)
    season = forms.CharField(max_length=30)
    theme = forms.CharField(max_length=100)
    budget_minor = forms.IntegerField(min_value=0, max_value=10**12)
    currency = forms.ChoiceField(choices=(("RUB", "RUB"), ("EUR", "EUR")))
    as_guide = forms.BooleanField(required=False)


def value_from_form(value):
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError as error:
            raise ContentError("Проверьте маршрут и параметры поиска") from error
    return value


def content_from(values):
    form = IdeaFields(values)
    if not form.is_valid():
        raise ContentError("Заполните название, описание, имя автора, направление, сезон, тематику и бюджет")

    itinerary = value_from_form(values.get("itinerary"))
    if (not isinstance(itinerary, list) or not 1 <= len(itinerary) <= 365
            or any(not isinstance(day, str) or not 1 <= len(day.strip()) <= 500 for day in itinerary)):
        raise ContentError("Укажите маршрут по дням")
    search = value_from_form(values.get("search_parameters", {}))
    if not isinstance(search, dict) or set(search) - {"departure", "return_date", "travelers"}:
        raise ContentError("Проверьте параметры поиска")
    params = {}
    for key in ("departure", "return_date"):
        if search.get(key):
            day = iso_day(search[key])
            if not day:
                raise ContentError("Проверьте даты поиска")
            params[key] = day
    if "travelers" in search and search["travelers"] not in (None, ""):
        if type(search["travelers"]) is not int or not 1 <= search["travelers"] <= 100:
            raise ContentError("Укажите число путешественников")
        params["travelers"] = search["travelers"]
    if "return_date" in params and params.get("departure", "9999") > params["return_date"]:
        raise ContentError("Дата окончания должна быть не раньше начала")
    return form.cleaned_data | {"itinerary": [day.strip() for day in itinerary],
                                "duration_days": len(itinerary), "search_parameters": params}


def decode_images(files):
    if len(files) > 5:
        raise ContentError("Прикрепите до пяти изображений")
    return [decode_image(file) for file in files]


def decode_image(file):
    if file.size > MAX_IMAGE_BYTES:
        raise ContentError("Изображение должно быть не больше 2 МиБ")
    try:
        with Image.open(file, formats=IMAGE_FORMATS) as source:
            if source.width * source.height > MAX_IMAGE_PIXELS or getattr(source, "is_animated", False):
                raise ContentError("Выберите один кадр JPEG или PNG до 12 мегапикселей")
            resized = ImageOps.exif_transpose(source)
            mode = "RGBA" if source.format == "PNG" and ("A" in resized.getbands() or "transparency" in resized.info) else "RGB"
            raster = resized.convert(mode)
            raster.info.clear()
            output = BytesIO()
            raster.save(output, format=source.format)
            body = output.getvalue()
            if len(body) > MAX_IMAGE_BYTES:
                raise ContentError("Подготовленное изображение больше 2 МиБ")
            return ("image/jpeg" if source.format == "JPEG" else "image/png"), body
    except (OSError, ValueError, Image.DecompressionBombError) as error:
        raise ContentError("Загрузите корректное изображение JPEG или PNG") from error
