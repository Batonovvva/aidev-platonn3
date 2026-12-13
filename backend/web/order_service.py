"""Excursion checkout and durable state transitions. HTTP stays outside write transactions."""

from datetime import timedelta, timezone
from hashlib import sha256
import logging
from uuid import UUID

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.utils.crypto import constant_time_compare, salted_hmac

from backend.web.excursion_catalog import upcoming
from backend.web.flight_pricing import display_price
from backend.web.models import Operation, Order, OrderEvent
from backend.web import order_partners as partners


RULES_VERSION = "demo-48h-v1"
FREE_CANCELLATION = timedelta(hours=48)
RULES_TEXT = "Возврат 100% при отмене за 48 часов до начала сеанса или раньше. Позже — 0%."
Status = Order.Status
Kind = Operation.Kind
LOG = logging.getLogger("tps.order")


class OrderError(Exception):
    def __init__(self, http_status, message, **details):
        self.status = http_status
        self.payload = {"message": message} | details


def clock():
    return settings.TPS_ORDER_CLOCK()


def fingerprint(value, *, scope):
    return salted_hmac(f"tps.order.{scope}", signing.JSONSerializer().dumps(value),
                       algorithm="sha256").hexdigest()


def request_digest(value):
    return sha256(signing.JSONSerializer().dumps(value)).hexdigest()


def matches_confirmation(value, expected):
    return isinstance(value, str) and constant_time_compare(value, expected)


def slot_token(owner, item, session):
    return fingerprint([owner.pk, item.slug, session.offer.offer_id, session.starts_at.isoformat()],
                       scope="session")


def active_slots(item):
    return [slot for slot in upcoming(item, {}, clock()) if slot.available]


def checkout_form(owner, item, checkout_key):
    sessions = []
    for slot in active_slots(item):
        price = display_price(slot.offer, None, None)
        sessions.append({"starts_at": slot.starts_at.isoformat(), "token": slot_token(owner, item, slot),
                         "price": price, "discount": slot.discount})
    return {"title": item.title, "sessions": sessions, "rules_version": RULES_VERSION,
            "rules": RULES_TEXT, "checkout_key": checkout_key}


def uuid_key(value):
    try:
        return UUID(str(value))
    except (ValueError, TypeError):
        return None


def clean_participants(participants):
    if (not isinstance(participants, list) or not 1 <= len(participants) <= 30
            or any(not isinstance(name, str) or not 1 <= len(name.strip()) <= 100
                   or not name.strip().isprintable() for name in participants)):
        raise OrderError(400, "Введите имя каждого участника")
    return [name.strip() for name in participants]


def checkout(owner, slug, item_reader, data):
    names = clean_participants(data.get("participants"))
    key = uuid_key(data.get("checkout_key"))
    token = data.get("session")
    if key is None or not isinstance(token, str) or data.get("accepted_rules") != RULES_VERSION:
        raise OrderError(400, "Выберите сеанс и примите правила")
    digest = request_digest([slug, token, names, RULES_VERSION])
    existing = Order.objects.filter(owner=owner, checkout_key=key).first()
    if existing is not None:
        return replay_checkout(existing, digest), False

    item = item_reader()
    slot = next((slot for slot in active_slots(item)
                 if matches_confirmation(token, slot_token(owner, item, slot))), None)
    if slot is None:
        raise OrderError(400, "Выберите доступный сеанс")
    price = display_price(slot.offer, None, None)
    with transaction.atomic():
        order, created = Order.objects.get_or_create(
            owner=owner, checkout_key=key,
            defaults={"checkout_fingerprint": digest, "title": item.title, "starts_at": slot.starts_at,
                      "starts_at_offset_minutes": slot.starts_at.utcoffset() // timedelta(minutes=1),
                      "excursion_ref": item.supplier_ref, "session_ref": slot.offer.offer_id,
                      "participants": names, "total_minor": price["total_minor"] * len(names),
                      "currency": price["currency"], "rules_version": RULES_VERSION, "consent_at": clock()},
        )
        if created:
            record(order, "created", actor="user")
        else:
            replay_checkout(order, digest)
    return order, created


def replay_checkout(order, digest):
    if order.checkout_fingerprint != digest:
        raise OrderError(409, "Форма уже использована. Откройте оформление заново")
    return order


def order_payload(order):
    local_zone = timezone(timedelta(minutes=order.starts_at_offset_minutes))
    return {
        "order": str(order.key), "number": order.number, "status": order.status,
        "status_label": order.get_status_display(), "title": order.title,
        "starts_at": order.starts_at.astimezone(local_zone).isoformat(), "total_minor": order.total_minor,
        "currency": order.currency, "rules_version": order.rules_version, "rules": RULES_TEXT,
        "refund_minor": order.refund_minor, "participants_count": len(order.participants),
    }


def record(order, result, *, actor="system", operation=None, notice=""):
    event = OrderEvent.objects.create(order=order, result=result, actor=actor, operation=operation,
                                      notice=notice, occurred_at=clock())
    transaction.on_commit(lambda: LOG.info(
        "order=%s event=%s operation=%s actor=%s result=%s time=%s",
        order.key, event.key, operation.key if operation else "", actor, result, event.occurred_at.isoformat(),
    ))


def transition(order, status, operation=None, *, actor="system", notice="", **updates):
    for field, value in updates.items():
        setattr(order, field, value)
    order.status = status
    order.save(update_fields=["status", *updates])
    record(order, status, actor=actor, operation=operation, notice=notice)


def notify(order):
    if not order.owner.email_verified:
        return
    events = list(OrderEvent.objects.filter(order=order, sent_at=None).exclude(notice="").order_by("pk"))
    if not events:
        return
    order.refresh_from_db()
    messages = {
        "confirmed": f"Заказ подтверждён. Номер {order.number}.",
        "changed": "Цена или условия заказа изменились.",
        "cancelled": "Заказ отменён.",
    }
    if order.refund_minor is not None:
        whole, fraction = divmod(order.refund_minor, 100)
        messages["refunded"] = f"Возврат выполнен. Сумма: {whole}.{fraction:02d} {order.currency}."
    for event in events:
        try:
            partners.send_mail({"key": str(event.key), "to": order.owner.email,
                                "event": event.notice, "body": messages[event.notice]})
        except partners.PartnerUnavailable:
            break
        OrderEvent.objects.filter(pk=event.pk, sent_at=None).update(sent_at=clock())


def latest(order, kind):
    return order.operations.filter(kind=kind).order_by("-pk").first()


def intent(order, kind, data):
    return Operation.objects.create(order=order, kind=kind, request=data)


def quote_request(order):
    return {"excursion_ref": order.excursion_ref, "session_ref": order.session_ref,
            "participants_count": len(order.participants)}


def money(order, amount=None):
    return {"amount_minor": order.total_minor if amount is None else amount, "currency": order.currency}


def price_confirmation(order, terms):
    return fingerprint([str(order.key), order.consent_at.isoformat(), terms], scope="price")


def can_open_payment(order):
    return order.status in {Status.CREATED, Status.PAYMENT_FAILED}


def prepare_payment(order, confirmation):
    if not can_open_payment(order):
        return
    if order.starts_at <= clock():
        raise OrderError(409, "Сеанс уже начался. Выберите другое время")
    terms = partners.quote(quote_request(order))
    with transaction.atomic():
        order.refresh_from_db()
        if not can_open_payment(order):
            return
        if order.starts_at <= clock():
            raise OrderError(409, "Сеанс уже начался. Выберите другое время")
        if terms is None:
            raise OrderError(409, "На сеансе больше нет мест")
        if any(getattr(order, field) != value for field, value in terms.items()):
            expected = price_confirmation(order, terms)
            if not matches_confirmation(confirmation, expected):
                raise OrderError(409, "Цена или условия изменились. Подтвердите новый вариант",
                                 confirmation=expected, **terms)
            for field, value in terms.items():
                setattr(order, field, value)
            order.consent_at = clock()
            order.save(update_fields=[*terms, "consent_at"])
            record(order, "changed", actor="user", notice="changed")
        operation = intent(order, Kind.PAYMENT, money(order))
        transition(order, Status.PAYING, operation, actor="user")


def payment(order, confirmation):
    prepare_payment(order, confirmation)
    progress(order)
    result = order_payload(order)
    if order.status == Status.PAYING:
        attempt = latest(order, Kind.PAYMENT)
        if attempt.payment_url:
            result["payment_url"] = attempt.payment_url
        else:
            result["message"] = "Ответ об оплате ещё не получен. Проверьте статус или повторите попытку открытия"
    return result


def cancellation_quote(order):
    if order.status != Status.CONFIRMED:
        raise OrderError(409, "Сейчас отмена этого заказа недоступна")
    amount = order.total_minor if order.starts_at - clock() >= FREE_CANCELLATION else 0
    return {"refund_minor": amount, "currency": order.currency, "rules": RULES_TEXT,
            "confirmation": fingerprint([str(order.key), order.rules_version, amount], scope="cancel")}


def cancel(order, confirmation):
    with transaction.atomic():
        order.refresh_from_db()
        digest = request_digest(confirmation) if isinstance(confirmation, str) else ""
        if not digest or digest != order.cancellation_confirmation:
            current = cancellation_quote(order)
            if not matches_confirmation(confirmation, current["confirmation"]):
                raise OrderError(409, "Проверьте актуальную сумму возврата", **current)
            booking = latest(order, Kind.BOOKING)
            operation = intent(order, Kind.CANCELLATION, {"booking_key": str(booking.key)})
            transition(order, Status.CANCELLING, operation, actor="user",
                       refund_minor=current["refund_minor"], cancellation_confirmation=digest)
    progress(order)
    return order_payload(order)


STEP_KIND = {
    Status.PAYING: Kind.PAYMENT,
    Status.CHECKING: Kind.BOOKING,
    Status.CANCELLING: Kind.CANCELLATION,
    Status.REFUNDING: Kind.REFUND,
}


def progress(order):
    while True:
        order.refresh_from_db()
        kind = STEP_KIND.get(order.status)
        if kind is None:
            break
        operation = latest(order, kind)
        if operation is None:
            break
        try:
            state, link = partners.operation_result(operation)
        except partners.PartnerUnavailable:
            break
        apply_result(order, operation, state, link)
        if state == "pending":
            break
    order.refresh_from_db()
    notify(order)


def apply_result(order, operation, state, link):
    with transaction.atomic():
        order.refresh_from_db()
        operation.refresh_from_db()
        if operation.status != "pending" or STEP_KIND.get(order.status) != operation.kind:
            return
        if state == "pending":
            if link:
                operation.payment_url = link
                operation.save(update_fields=["payment_url"])
            return
        operation.status = state
        operation.save(update_fields=["status"])
        if operation.kind == Kind.PAYMENT:
            apply_payment(order, operation, state)
        elif operation.kind == Kind.BOOKING:
            if state == "confirmed":
                transition(order, Status.CONFIRMED, operation, number=str(order.key), notice="confirmed")
            else:
                start_refund(order, order.total_minor)
        elif operation.kind == Kind.CANCELLATION:
            transition(order, Status.CANCELLED, operation, notice="cancelled")
            if order.refund_minor:
                start_refund(order, order.refund_minor)
        else:
            transition(order, Status.REFUNDED, operation, notice="refunded")


def apply_payment(order, operation, state):
    if state == "failed":
        transition(order, Status.PAYMENT_FAILED, operation)
        return
    booking = {
        "excursion_ref": order.excursion_ref, "session_ref": order.session_ref,
        "participants": order.participants, "total_minor": order.total_minor,
        "currency": order.currency, "rules_version": order.rules_version,
    }
    intent(order, Kind.BOOKING, booking)
    transition(order, Status.CHECKING, operation)


def start_refund(order, amount):
    payment_attempt = latest(order, Kind.PAYMENT)
    operation = intent(order, Kind.REFUND, money(order, amount) | {"payment_key": str(payment_attempt.key)})
    transition(order, Status.REFUNDING, operation, refund_minor=amount)
