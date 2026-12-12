"""Django settings for the loopback TPS test application."""

from os import environ
from pathlib import Path

from django.core.management.utils import get_random_secret_key

from backend.web.test_partners import DEMO_RATE, DEMO_TIME, PARTNER_PORT, configuration


SECRET_KEY = get_random_secret_key()
DEBUG = False
ALLOWED_HOSTS = ["127.0.0.1", "testserver"]
ROOT_URLCONF = "backend.web.urls"
LANGUAGE_CODE = "ru"
USE_TZ = True
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
]
SESSION_ENGINE = "django.contrib.sessions.backends.signed_cookies"
TPS_FLIGHT_PARTNERS = configuration(int(environ.get("TPS_TEST_PARTNER_PORT", PARTNER_PORT)))
TPS_FLIGHT_RATE = DEMO_RATE


def TPS_FLIGHT_CLOCK():
    return DEMO_TIME


LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {"tps.flight_handoff": {"handlers": ["console"], "level": "INFO", "propagate": False}},
}

SECURE_REFERRER_POLICY = "same-origin"

TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [Path(__file__).with_name("templates")],
}]
