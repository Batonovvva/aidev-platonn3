"""Django settings for the loopback TPS test application."""

from django.core.management.utils import get_random_secret_key


SECRET_KEY = get_random_secret_key()
DEBUG = False
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "testserver"]
ROOT_URLCONF = "backend.web.urls"
LANGUAGE_CODE = "ru"
USE_TZ = True
MIDDLEWARE = [
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
]
SESSION_ENGINE = "django.contrib.sessions.backends.signed_cookies"
TPS_FLIGHT_PARTNERS = ()
TPS_FLIGHT_RATE = None
