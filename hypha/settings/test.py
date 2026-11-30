import logging

from .base import *  # noqa

logging.disable(logging.CRITICAL)


# Should only include explicit testing settings

SECRET_KEY = "NOT A SECRET"

HIJACK_ENABLE = True

PROJECTS_ENABLED = True
PROJECTS_AUTO_CREATE = True

TRANSITION_AFTER_REVIEWS = 2
TRANSITION_AFTER_ASSIGNED = True

STORAGES["staticfiles"] = {
    "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
}

# Tests never run collectstatic, so STATIC_ROOT doesn't exist. Autorefresh
# skips WhiteNoise's startup scan (and its "No directory at" warning).
WHITENOISE_AUTOREFRESH = True

PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.MD5PasswordHasher",
]

WAGTAILADMIN_BASE_URL = "https://primary-test-host.org"

# Required by django-coverage-plugin to report template coverage
TEMPLATES[0]["OPTIONS"]["debug"] = True

# An extra salt to be added into the cookie signature.
ELEVATE_COOKIE_SALT = SECRET_KEY

ENFORCE_TWO_FACTOR = False

# Enable passkeys in tests so feature views are exercisable without DEBUG.
WEBAUTHN_RP_ID = "testserver"

SECURE_SSL_REDIRECT = False

# No async celery workers
CELERY_TASK_ALWAYS_EAGER = True
