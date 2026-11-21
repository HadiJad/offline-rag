"""Production profile for the local, single-user deployment.

The app binds to loopback and is served over plain HTTP by default.  We keep
cookies secure-by-default where it does not break the documented local flow,
but do not force HTTPS redirects (that would lock users out of 127.0.0.1).
"""

from django.core.exceptions import ImproperlyConfigured

from config.settings.base import *  # noqa: F401,F403

DEBUG = False

if SECRET_KEY == "dev-only-insecure-key-change-me":  # noqa: F405
    raise ImproperlyConfigured(
        "Set DJANGO_SECRET_KEY in .env before running the production profile."
    )

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", ("127.0.0.1", "localhost", "[::1]"))  # noqa: F405

SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = False  # JavaScript reads the CSRF token for POST requests.
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
SECURE_SSL_REDIRECT = False
