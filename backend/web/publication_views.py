"""Author, moderator and administrator endpoints for idea publication."""

from decimal import Decimal, InvalidOperation
from functools import wraps
import json

from django.contrib.auth import HASH_SESSION_KEY
from django.db import OperationalError, transaction
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.crypto import constant_time_compare
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST, require_http_methods

from backend.web import publication as service, staff_auth
from backend.web.ideas import text_items
from backend.web.models import Account, Idea, IdeaImage, IdeaWork
from backend.web.publication_content import ContentError, content_from, decode_images


def wants_json(request):
    return request.headers.get("Accept") == "application/json"


def response(request, template, data, status=200, **context):
    if wants_json(request):
        return JsonResponse(data, status=status)
    return render(request, template, data | context, status=status)


def failure(request, message, status):
    return response(request, "publication_error.html", {"message": message}, status,
                    login_url=reverse("account_login", query={"next": request.path}))


def endpoint(role=None):
    def decorate(view):
        @never_cache
        @wraps(view)
        def run(request, *args, **kwargs):
            if not request.user.is_authenticated:
                if not wants_json(request):
                    return redirect(reverse("account_login", query={"next": request.path}))
                return failure(request, "Войдите, чтобы продолжить", 401)
            if not request.user.email_verified:
                return failure(request, "Подтвердите email", 403)
            try:
                if role and request.method == "POST":
                    with transaction.atomic():
                        live_account(request)
                        return guarded(request, view, role, args, kwargs)
                return guarded(request, view, role, args, kwargs)
            except service.PublicationError as error:
                return failure(request, str(error), error.status)
            except ContentError as error:
                return failure(request, str(error), 400)
            except OperationalError:
                return failure(request, "Данные временно недоступны. Повторите запрос", 503)

        return run
    return decorate


def live_account(request):
    request.user.refresh_from_db()
    if not request.user.is_active or not constant_time_compare(
        request.session.get(HASH_SESSION_KEY, ""), request.user.get_session_auth_hash(),
    ):
        raise service.PublicationError(401, "Войдите заново")
    if not request.user.email_verified:
        raise service.PublicationError(403, "Подтвердите email")
    return request.user


def author_write(request, action, *args, **kwargs):
    with transaction.atomic():
        return action(live_account(request), *args, **kwargs)


def guarded(request, view, role, args, kwargs):
    if role and not staff_auth.staff_allowed(request, request.user, role):
        return failure(request, "Для этого действия нужны соответствующая роль и вход с кодом", 403)
    return view(request, *args, **kwargs)


def input_data(request):
    if request.content_type == "application/json":
        try:
            values = json.loads(request.body)
        except (ValueError, UnicodeError) as error:
            raise ContentError("Проверьте данные запроса") from error
        if not isinstance(values, dict):
            raise ContentError("Проверьте данные запроса")
        return values
    return request.POST.dict()


def uploaded_content(request, values):
    content = content_from(values)
    images = decode_images(request.FILES.getlist("images"))
    return content, images


def form_values(data):
    amount = data["budget_minor"]
    budget = f"{amount // 100}.{amount % 100:02d}"
    return data | {
        "budget_major": budget,
        "itinerary_text": "\n".join(data.get("itinerary", [])),
        "search": data.get("search_parameters", {}),
    }


def html_content(request, values):
    if request.content_type == "application/json" or request.content_type == "multipart/form-data" and "itinerary_text" not in values:
        return values
    days = values.get("itinerary_text", "")
    search = {"departure": values.get("departure"), "return_date": values.get("return_date")}
    count = values.get("travelers")
    if count:
        try:
            search["travelers"] = int(count)
        except ValueError as error:
            raise ContentError("Укажите число путешественников") from error
    try:
        budget = Decimal(values.get("budget_major", "")) * 100
        if not budget.is_finite() or not 0 <= budget <= 10**12 or budget != budget.to_integral_value():
            raise InvalidOperation
    except InvalidOperation as error:
        raise ContentError("Укажите сумму бюджета с точностью до двух знаков после запятой") from error
    return values | {"itinerary": [line.strip() for line in days.splitlines() if line.strip()],
                     "search_parameters": search, "budget_minor": int(budget)}


def idea_collection(request, query, *, editorial=False):
    item_route = "editorial_idea" if editorial else "my_idea"
    if request.method == "POST":
        values = input_data(request)
        content, uploads = uploaded_content(request, html_content(request, values))
        result = author_write(request, service.create_idea, content, uploads, editorial=editorial)
        if wants_json(request):
            return JsonResponse(result, status=201)
        return redirect(item_route, idea=result["slug"])
    if editorial:
        service.record(request.user, "read_editorial_list", "editorial_ideas", "read")
    roles = staff_auth.account_roles(request.user)
    return response(request, "publication_collection.html", {
        "ideas": [service.working_copy(idea) for idea in query.select_related("work").order_by("-pk")],
    }, item_route=item_route, editorial=editorial, can_guide=staff_auth.GUIDE in roles,
                    can_review=staff_auth.EDITOR in roles, can_manage=staff_auth.ADMIN in roles)


@endpoint()
@require_http_methods(["GET", "POST"])
def my_ideas(request):
    return idea_collection(request, Idea.objects.filter(author=request.user, editorial=False))


@endpoint(staff_auth.EDITOR)
@require_http_methods(["GET", "POST"])
def editorial_ideas(request):
    return idea_collection(request, Idea.objects.filter(editorial=True), editorial=True)


def edit_idea(request, slug, *, editorial=False):
    route = "editorial_idea" if editorial else "my_idea"
    if request.method == "POST":
        values = input_data(request)
        content, uploads = uploaded_content(request, html_content(request, values))
        result = author_write(request, service.save_idea, slug, values.get("revision"),
                              content, uploads, editorial=editorial)
        if wants_json(request):
            return JsonResponse(result)
        return redirect(route, idea=slug)
    idea = service.idea_for(slug, author=None if editorial else request.user, editorial=editorial)
    data = service.working_copy(idea)
    if editorial:
        service.record(request.user, "read_editorial_idea", slug, "read")
    return response(request, "publication_edit.html", data,
                    work=form_values(data), can_guide=staff_auth.GUIDE in staff_auth.account_roles(request.user))


@endpoint()
@require_http_methods(["GET", "POST"])
def my_idea(request, idea):
    return edit_idea(request, idea)


@endpoint(staff_auth.EDITOR)
@require_http_methods(["GET", "POST"])
def editorial_idea(request, idea):
    return edit_idea(request, idea, editorial=True)


@endpoint()
@require_POST
def submit_idea(request, idea):
    data = author_write(request, service.submit_idea, idea, input_data(request).get("revision"))
    return JsonResponse(data) if wants_json(request) else redirect("my_idea", idea=idea)


@endpoint(staff_auth.EDITOR)
@require_GET
def moderation_queue(request):
    query = Idea.objects.filter(editorial=False, work__state=IdeaWork.State.PENDING)
    data = {"ideas": [service.working_copy(row) for row in query.exclude(status=Idea.Status.BLOCKED)
                      .select_related("work").order_by("pk")]}
    if not wants_json(request):
        data["published"] = Idea.objects.filter(status=Idea.Status.PUBLISHED, editorial=False).order_by("-pk")
    service.record(request.user, "read_moderation_queue", "moderation_queue", "read")
    return response(request, "moderation_queue.html", data)


@endpoint(staff_auth.EDITOR)
@require_GET
def moderation_idea(request, idea):
    row = service.idea_for(idea, editorial=False)
    if row.status != Idea.Status.BLOCKED and hasattr(row, "work") and row.work.state == IdeaWork.State.PENDING:
        data = service.working_copy(row)
    elif row.status == Idea.Status.PUBLISHED:
        data = service.published_copy(row)
    else:
        raise service.PublicationError(404, "Идея больше недоступна")
    service.record(request.user, "read_moderation_idea", idea, "read")
    return response(request, "moderation_idea.html", data)


@endpoint(staff_auth.EDITOR)
@require_POST
def moderation_decision(request, idea):
    values = input_data(request)
    action = values.get("action")
    if not isinstance(action, str):
        raise ContentError("Выберите решение редактора")
    data = service.decide(request.user, idea, values.get("revision"), action, values.get("reason"))
    if wants_json(request):
        return JsonResponse(data)
    if data["editorial"]:
        return redirect("editorial_idea", idea=idea)
    return redirect("moderation_queue")


@endpoint(staff_auth.ADMIN)
@require_GET
def managed_accounts(request):
    accounts = [service.account_payload(account) for account in Account.objects.order_by("email")]
    service.record(request.user, "read_accounts", "accounts", "read")
    ideas = Idea.objects.filter(status=Idea.Status.PUBLISHED).order_by("-pk")
    return response(request, "management_accounts.html", {"accounts": accounts}, public_ideas=ideas)


@endpoint(staff_auth.ADMIN)
@require_POST
def manage_account(request, key):
    values = input_data(request)
    if request.content_type != "application/json":
        action = values.get("action")
        if action == "active":
            values = {"active": values.get("active") == "yes"}
        elif action == "roles":
            values = {"roles": request.POST.getlist("roles")}
    data = service.change_account(request.user, key, values)
    return JsonResponse(data) if wants_json(request) else redirect("managed_accounts")


@endpoint(staff_auth.ADMIN)
@require_POST
def block_idea(request, idea):
    data = service.block(request.user, idea)
    return JsonResponse(data) if wants_json(request) else redirect("managed_accounts")


@endpoint(staff_auth.ADMIN)
@require_GET
def publication_audit(request):
    service.record(request.user, "read_audit", "audit", "read")
    return response(request, "publication_audit.html", {"events": service.audit_payload()})


@never_cache
@require_GET
def idea_media(request, key):
    image = IdeaImage.objects.select_related("idea", "idea__work").filter(key=service.account_key(key)).first()
    if image is None:
        return failure(request, "Изображение недоступно", 404)
    idea = image.idea
    link = reverse("idea_media", kwargs={"key": image.key.hex})
    in_snapshot = link in text_items(idea.images)
    public = idea.status == Idea.Status.PUBLISHED and in_snapshot
    if not public:
        in_work = hasattr(idea, "work") and link in text_items(idea.work.content.get("images"))
        author_access = (not idea.editorial and request.user.is_authenticated
                         and request.user.email_verified and request.user.pk == idea.author_id)
        reviewer = (
            (idea.editorial or hasattr(idea, "work") and idea.work.state == IdeaWork.State.PENDING)
            and staff_auth.staff_allowed(request, request.user, staff_auth.EDITOR)
        )
        if idea.status == Idea.Status.BLOCKED or not (author_access and (in_snapshot or in_work) or reviewer and in_work):
            return failure(request, "Изображение недоступно", 404)
        if reviewer and not author_access:
            try:
                service.record(request.user, "read_moderation_media", image.key.hex, "read")
            except OperationalError:
                return failure(request, "Данные временно недоступны. Повторите запрос", 503)
    return HttpResponse(image.content, content_type=image.mime, headers={"X-Content-Type-Options": "nosniff"})
