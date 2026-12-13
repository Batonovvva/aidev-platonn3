"""Django settings for the loopback TPS test application."""

from datetime import datetime
from os import environ
from pathlib import Path

from django.core.management.utils import get_random_secret_key

from backend.web.excursion_demo import EXCURSION_DEMO_TIME
from backend.web.hotel_demo import DEMO_HOTEL_IDENTITY
from backend.web.test_partners import DEMO_RATE, DEMO_TIME, PARTNER_PORT, configuration


SECRET_KEY = environ.get("TPS_TEST_SECRET_KEY") or get_random_secret_key()
DEBUG = False
ALLOWED_HOSTS = ["127.0.0.1", "testserver"]
ROOT_URLCONF = "backend.web.urls"
LANGUAGE_CODE = "ru"
USE_TZ = True
INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "backend.web",
]
AUTH_USER_MODEL = "web.Account"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
test_db_path = Path(environ.get("TPS_TEST_DB", Path.cwd() / ".tps-test" / "tps.sqlite3"))
# The default directory is created by the documented test setup before migrate.
DATABASES = {"default": {
    "ENGINE": "django.db.backends.sqlite3",
    "NAME": test_db_path,
    "OPTIONS": {"transaction_mode": "IMMEDIATE"},
}}
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
]
SESSION_ENGINE = "django.contrib.sessions.backends.signed_cookies"
test_partner_port = int(environ.get("TPS_TEST_PARTNER_PORT", PARTNER_PORT))
TPS_FLIGHT_PARTNERS = configuration(test_partner_port)
TPS_HOTEL_PARTNERS = configuration(test_partner_port, section="hotels")
TPS_GROUND_PARTNERS = configuration(test_partner_port, section="ground")
TPS_TOUR_PARTNERS = configuration(test_partner_port, section="tours")
TPS_HOTEL_IDENTITY = DEMO_HOTEL_IDENTITY
TPS_FLIGHT_RATE = DEMO_RATE
TPS_EXCURSION_SOURCE_URL = f"http://127.0.0.1:{test_partner_port}/catalog"
TPS_ORDER_SUPPLIER_URL = TPS_ORDER_PAYMENT_URL = TPS_ORDER_MAIL_URL = f"http://127.0.0.1:{test_partner_port}"


def TPS_EXCURSION_CLOCK():
    return EXCURSION_DEMO_TIME


test_order_now = environ.get("TPS_TEST_ORDER_NOW", EXCURSION_DEMO_TIME.isoformat())


def TPS_ORDER_CLOCK():
    return datetime.fromisoformat(test_order_now)


def TPS_FLIGHT_CLOCK():
    return DEMO_TIME


LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {
        name: {"handlers": ["console"], "level": "INFO", "propagate": False}
        for name in ("tps.flight_handoff", "tps.hotel_handoff", "tps.ground_handoff", "tps.tour_handoff", "tps.order")
    },
}

SECURE_REFERRER_POLICY = "same-origin"

TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [Path(__file__).with_name("templates")],
}]
