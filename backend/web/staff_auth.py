"""Role checks and second-factor verification for the loopback application."""

from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from pyotp import TOTP

from backend.web.models import StaffAuthenticator


GUIDE = "verified_guide"
EDITOR = "editor"
ADMIN = "administrator"
ROLES = (GUIDE, EDITOR, ADMIN)
STAFF = frozenset((EDITOR, ADMIN))
MFA_SESSION = "staff_mfa"
MFA_LIFETIME = timedelta(hours=8)


def clock():
    return getattr(settings, "TPS_AUTH_CLOCK", timezone.now)()


def account_roles(account):
    return set(account.groups.filter(name__in=ROLES).values_list("name", flat=True))


def verified_session(request, account):
    marker = request.session.get(MFA_SESSION)
    if not isinstance(marker, list) or len(marker) != 3:
        return False
    key, epoch, issued = marker
    return (key == account.management_key.hex and epoch == account.access_epoch
            and type(issued) is int and 0 <= int(clock().timestamp()) - issued < MFA_LIFETIME.total_seconds())


def staff_allowed(request, account, role):
    return (account.is_authenticated and account.is_active and account.email_verified
            and role in account_roles(account) and verified_session(request, account))


def record_session(request, account):
    request.session[MFA_SESSION] = [account.management_key.hex, account.access_epoch, int(clock().timestamp())]


def verify_staff_code(account, code):
    if code in (None, ""):
        return False
    now = clock()
    with transaction.atomic():
        credential = StaffAuthenticator.objects.filter(account=account).first()
        if credential is None or credential.blocked_until and credential.blocked_until > now:
            return False
        if credential.blocked_until:
            credential.failed_attempts = 0
            credential.blocked_until = None
        match = matching_counter(credential, code, now)
        if match is None:
            credential.failed_attempts += 1
            if credential.failed_attempts >= 5:
                credential.blocked_until = now + timedelta(minutes=5)
        else:
            credential.last_counter = match
            credential.failed_attempts = 0
        credential.save(update_fields=["last_counter", "failed_attempts", "blocked_until"])
    return match is not None


def matching_counter(credential, code, now):
    if not isinstance(code, str) or len(code) != 6 or not code.isascii() or not code.isdecimal():
        return None
    otp = TOTP(credential.secret)
    counter = int(now.timestamp()) // otp.interval
    return next((step for step in (counter, counter - 1, counter + 1)
                 if step > credential.last_counter
                 and constant_time_compare(otp.at(step * otp.interval), code)), None)
