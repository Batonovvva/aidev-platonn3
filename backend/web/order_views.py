"""Website and JSON entry points for accounts and excursion orders."""

from datetime import timedelta
import json
from secrets import randbelow
from urllib.error import HTTPError
from uuid import uuid4

from django.contrib.auth import authenticate, login
from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_GET, require_POST

from backend.web import excursion_views, order_partners, order_service as service, staff_auth
from backend.web.models import Account, Order
from backend.web.partner import PARTNER_ERRORS


def respond(request, template, data, status=200):
    if excursion_views.json_requested(request):
        return JsonResponse(data, status=status)
    return render(request, template, data, status=status)


def input_data(request):
    if request.content_type == "application/json":
        try:
            values = json.loads(request.body)
        except (ValueError, UnicodeError):
            values = None
        if not isinstance(values, dict):
            raise service.OrderError(400, "Проверьте данные формы")
        return values
    values = request.POST.dict()
    names = values.get("participants")
    if names is not None:
        values["participants"] = names.splitlines()
    return values


def next_url(request):
    url = request.GET.get("next", "")
    if url.startswith("/") and url_has_allowed_host_and_scheme(url, allowed_hosts=set()):
        return url
    return reverse("order_list")


def email_address(values):
    email = values.get("email", "")
    if not isinstance(email, str):
        raise service.OrderError(400, "Введите email")
    email = email.strip().casefold()
    try:
        validate_email(email)
        if len(email) > 254:
            raise ValidationError("email is too long")
    except ValidationError as error:
        raise service.OrderError(400, "Проверьте email") from error
    return email


def credentials(values, *, new=False):
    email = email_address(values)
    password = values.get("password")
    if not isinstance(password, str) or not (10 if new else 1) <= len(password) <= 128:
        raise service.OrderError(400, "Проверьте пароль. Минимум 10 символов при регистрации")
    return email, password


def account_page(request, screen, action):
    context = {"screen": screen, "next_url": next_url(request)}
    if request.method == "GET":
        return respond(request, "order_account.html", context)
    try:
        payload, status = action(request, input_data(request))
    except service.OrderError as error:
        return respond(request, "order_account.html", context | error.payload, error.status)
    except order_partners.PartnerUnavailable:
        return respond(request, "order_account.html", context | {
            "message": "Тестовая почта недоступна. Повторите регистрацию",
        }, 503)
    if not excursion_views.json_requested(request):
        destination = {"register": "account_verify", "verify": "account_login"}.get(screen)
        return redirect(reverse(destination, query={"next": next_url(request)}) if destination else next_url(request))
    return respond(request, "order_account.html", payload, status)


def issue_verification(request, values):
    email, password = credentials(values, new=True)
    code = str(randbelow(1_000_000)).zfill(6)
    password_hash = make_password(password)
    verification_hash = make_password(code)
    with transaction.atomic():
        account, created = Account.objects.get_or_create(email=email, defaults={"password": password_hash})
        if not created and (account.email_verified or not account.check_password(password)):
            raise service.OrderError(409, "Не удалось зарегистрировать этот адрес. Проверьте данные или войдите")
        account.verification_hash = verification_hash
        account.verification_attempts = 0
        account.verification_expires = timezone.now() + timedelta(minutes=15)
        account.save(update_fields=["verification_hash", "verification_attempts", "verification_expires"])
    order_partners.send_mail({"key": str(uuid4()), "to": email, "event": "verification",
                             "code": code, "body": "Код подтверждения: " + code})
    return {"status": "verification_required"}, 201


def verify_address(request, values):
    email = email_address(values)
    code = values.get("code")
    if not isinstance(code, str) or len(code) != 6 or not code.isascii() or not code.isdecimal():
        raise service.OrderError(400, "Проверьте код подтверждения")
    with transaction.atomic():
        account = Account.objects.filter(email=email, email_verified=False,
                                         verification_expires__gt=timezone.now(), verification_attempts__lt=5).first()
        if account:
            verified = check_password(code, account.verification_hash)
            if verified:
                account.email_verified = True
                account.verification_hash = ""
                account.verification_expires = None
                account.save(update_fields=["email_verified", "verification_hash", "verification_expires"])
                return {"status": "verified"}, 200
            account.verification_attempts += 1
            account.save(update_fields=["verification_attempts"])
    raise service.OrderError(400, "Код не подошёл или истёк. Проверьте его или запросите новый")


def sign_in(request, values):
    email, password = credentials(values)
    account = authenticate(request, username=email, password=password)
    if account is None:
        raise service.OrderError(401, "Проверьте email и пароль")
    if not account.email_verified:
        raise service.OrderError(403, "Подтвердите email перед входом")
    needs_mfa = bool(staff_auth.account_roles(account) & staff_auth.STAFF)
    if needs_mfa and not staff_auth.verify_staff_code(account, values.get("totp")):
        raise service.OrderError(403, "Введите действующий код из приложения-аутентификатора",
                                 status="mfa_required")
    login(request, account)
    if needs_mfa:
        staff_auth.record_session(request, account)
    else:
        request.session.pop(staff_auth.MFA_SESSION, None)
    return {"status": "signed_in"}, 200


@never_cache
@require_http_methods(["GET", "POST"])
def account_register(request):
    return account_page(request, "register", issue_verification)


@never_cache
@require_http_methods(["GET", "POST"])
def account_verify(request):
    return account_page(request, "verify", verify_address)


@never_cache
@require_http_methods(["GET", "POST"])
def account_login(request):
    return account_page(request, "login", sign_in)


def auth_required(request):
    if not request.user.is_authenticated:
        if excursion_views.json_requested(request):
            return JsonResponse({"message": "Войдите, чтобы продолжить"}, status=401)
        return redirect(reverse("account_login", query={"next": request.path}))
    if not request.user.email_verified:
        return respond(request, "order_error.html", {"message": "Подтвердите email"}, 403)
    return None


def load_excursion(slug):
    try:
        return excursion_views.source().excursion(slug)
    except HTTPError as error:
        if error.code == 404:
            raise service.OrderError(404, "Экскурсия не найдена") from error
        raise order_partners.PartnerUnavailable from error
    except PARTNER_ERRORS as error:
        raise order_partners.PartnerUnavailable from error


@never_cache
@require_http_methods(["GET", "POST"])
def excursion_checkout(request, excursion):
    unauthorized = auth_required(request)
    if unauthorized:
        return unauthorized

    def load():
        return load_excursion(excursion)

    try:
        if request.method == "GET":
            payload = service.checkout_form(request.user, load(), str(uuid4()))
            return respond(request, "order_checkout.html", payload)
        values = input_data(request)
        order, created = service.checkout(request.user, excursion, load, values)
    except service.OrderError as error:
        if not excursion_views.json_requested(request) and error.status in {400, 409}:
            try:
                key = service.uuid_key(request.POST.get("checkout_key"))
                payload = service.checkout_form(request.user, load(), str(key or uuid4()))
            except (service.OrderError, order_partners.PartnerUnavailable):
                return respond(request, "order_error.html", error.payload, error.status)
            payload["selected"] = request.POST.get("session")
            payload["names"] = request.POST.get("participants")
            return respond(request, "order_checkout.html", payload | error.payload, error.status)
        return respond(request, "order_error.html", error.payload, error.status)
    except order_partners.PartnerUnavailable:
        return respond(request, "order_error.html", {"message": "Каталог недоступен. Повторите запрос"}, 503)
    if not excursion_views.json_requested(request):
        return redirect("order_detail", order=order.key)
    return JsonResponse(service.order_payload(order), status=201 if created else 200)


@never_cache
@require_GET
def order_list(request):
    unauthorized = auth_required(request)
    if unauthorized:
        return unauthorized
    orders = Order.objects.filter(owner=request.user).order_by("-pk")
    return respond(request, "order_list.html", {"orders": [service.order_payload(order) for order in orders]})


def order_page(request, key, action):
    unauthorized = auth_required(request)
    if unauthorized:
        return unauthorized
    order = Order.objects.filter(owner=request.user, key=service.uuid_key(key)).first()
    if order is None:
        return respond(request, "order_error.html", {"message": "Заказ не найден"}, 404)
    try:
        payload = action(order)
    except service.OrderError as error:
        data = service.order_payload(order) | error.payload
        if request.resolver_match.url_name == "order_cancel":
            data = service.order_payload(order) | {"cancel": error.payload, "message": error.payload["message"]}
            if excursion_views.json_requested(request):
                data = error.payload
        return respond(request, "order_detail.html", data, error.status)
    except order_partners.PartnerUnavailable:
        return respond(request, "order_detail.html", service.order_payload(order) | {
            "message": "Партнёр недоступен. Повторите запрос",
        }, 503)
    if (request.method == "POST" and not excursion_views.json_requested(request)
            and not payload.get("payment_url") and not payload.get("message")):
        return redirect("order_detail", order=order.key)
    return respond(request, "order_detail.html", payload)


@never_cache
@require_GET
def order_detail(request, order):
    return order_page(request, order, service.order_payload)


@never_cache
@require_POST
def order_pay(request, order):
    return order_page(request, order, lambda row: service.payment(row, input_data(request).get("confirmation")))


def reconcile(row):
    service.progress(row)
    return service.order_payload(row)


@never_cache
@require_POST
def order_reconcile(request, order):
    return order_page(request, order, reconcile)


@never_cache
@require_http_methods(["GET", "POST"])
def order_cancel(request, order):
    def action(row):
        if request.method == "POST":
            return service.cancel(row, input_data(request).get("confirmation"))
        preview = service.cancellation_quote(row)
        if excursion_views.json_requested(request):
            return preview
        return service.order_payload(row) | {"cancel": preview}

    return order_page(request, order, action)
