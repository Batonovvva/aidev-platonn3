"""Validated responses from loopback order partners."""

from urllib.error import HTTPError
from urllib.parse import urlsplit

from django.conf import settings

from backend.web.partner import PARTNER_ERRORS, request_json


class PartnerUnavailable(Exception):
    pass


def request(base, path, data=None, *, missing=False):
    parsed = urlsplit(base)
    if (parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost"}
            or parsed.username or parsed.password or parsed.path not in {"", "/"}
            or parsed.query or parsed.fragment):
        raise PartnerUnavailable
    try:
        payload = request_json(base.rstrip("/") + path, data, 2)
        if not isinstance(payload, dict):
            raise PartnerUnavailable
        return payload
    except HTTPError as error:
        if missing and error.code == 404:
            return None
        raise PartnerUnavailable from error
    except PARTNER_ERRORS as error:
        raise PartnerUnavailable from error


def quote(data):
    result = request(settings.TPS_ORDER_SUPPLIER_URL, "/supplier/quote", data)
    if type(result.get("available")) is not bool:
        raise PartnerUnavailable
    if not result["available"]:
        return None
    amount, currency, rules = (result.get(field) for field in ("total_minor", "currency", "rules_version"))
    if (type(amount) is not int or not 0 <= amount < 10**13
            or currency not in ("RUB", "EUR") or rules != "demo-48h-v1"):
        raise PartnerUnavailable
    return {"total_minor": amount, "currency": currency, "rules_version": rules}


def send_mail(data):
    return request(settings.TPS_ORDER_MAIL_URL, "/mail", data)


def payment_link(url, key, base):
    if not isinstance(url, str):
        return False
    try:
        parsed = urlsplit(url)
    except ValueError:
        return False
    return (parsed.scheme == "http" and parsed.netloc == f"localhost:{urlsplit(base).port}"
            and parsed.path == f"/payment/{key}" and not (parsed.query or parsed.fragment))


def operation_result(operation):
    kind = operation.kind
    if kind == "payment":
        base, path, states = settings.TPS_ORDER_PAYMENT_URL, "/payments", {"pending", "succeeded", "failed"}
    elif kind == "refund":
        base, path, states = settings.TPS_ORDER_PAYMENT_URL, "/refunds", {"pending", "succeeded"}
    elif kind == "booking":
        base, path, states = settings.TPS_ORDER_SUPPLIER_URL, "/supplier/bookings", {"pending", "confirmed", "failed"}
    else:
        base, path, states = settings.TPS_ORDER_SUPPLIER_URL, "/supplier/cancellations", {"pending", "cancelled"}

    key = str(operation.key)
    result = request(base, f"{path}/{key}", missing=True)
    if result is None:
        data = operation.request | {"key": key}
        if kind == "booking" and "total_minor" not in data and "amount_minor" in data:
            # Earlier local intents stored the payment field name.
            data["total_minor"] = data.pop("amount_minor")
        result = request(base, path, data)
    state = result.get("status")
    if result.get("key") != key or not isinstance(state, str) or state not in states:
        raise PartnerUnavailable
    if kind in {"payment", "refund"}:
        amount = result.get("amount_minor")
        if (type(amount) is not int or amount != operation.request["amount_minor"]
                or result.get("currency") != operation.request["currency"]):
            raise PartnerUnavailable
    if kind == "payment" and state == "pending" and not payment_link(result.get("payment_url"), key, base):
        raise PartnerUnavailable
    return state, result.get("payment_url", "") if kind == "payment" and state == "pending" else ""
