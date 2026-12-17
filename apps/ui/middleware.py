"""Request middleware: runtime preferences, country default language, login.

The login/session layer is intentionally small and framework-native:

* every non-public route requires an authenticated Django user when
  ``settings.LOGIN_REQUIRED`` is true;
* an authenticated session is logged out automatically after
  ``settings.IDLE_SESSION_TIMEOUT_SECONDS`` (15 minutes by default) without
  activity;
* API callers receive JSON ``401`` responses instead of an HTML redirect.
"""

from __future__ import annotations

import ipaddress
import logging
from urllib.parse import quote

from django.conf import settings
from django.contrib.auth import logout
from django.http import JsonResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone, translation

from apps.ui.context_processors import current_ui_language
from apps.ui.i18n import normalize_ui_language, translate
from config.runtime_preferences import apply_runtime_preferences

logger = logging.getLogger(__name__)

LAST_ACTIVITY_KEY = "_last_activity"
_COUNTRY_READER = None
_COUNTRY_READER_CHECKED = False


def _country_reader():
    """Open an optional local GeoLite2 database once; never needs network."""

    global _COUNTRY_READER, _COUNTRY_READER_CHECKED
    if _COUNTRY_READER_CHECKED:
        return _COUNTRY_READER
    _COUNTRY_READER_CHECKED = True
    try:
        import geoip2.database  # type: ignore[import-not-found]
    except Exception:  # pragma: no cover - optional dependency
        return None
    path = getattr(settings, "GEOIP_PATH", "")
    try:
        _COUNTRY_READER = geoip2.database.Reader(str(path))
    except Exception:
        _COUNTRY_READER = None
    return _COUNTRY_READER


def _is_local_address(remote: str) -> bool:
    value = str(remote or "").strip()
    if value == "::ffff:127.0.0.1":
        value = "127.0.0.1"
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return False
    return address.is_loopback or address.is_private or address.is_link_local


def _country_code(request) -> str:
    for header in getattr(settings, "COUNTRY_HEADER_NAMES", ()):
        value = str(request.META.get(header) or "").strip().upper()
        if len(value) == 2 and value.isalpha():
            return value
    remote = request.META.get("REMOTE_ADDR", "")
    reader = _country_reader()
    if reader is not None:
        try:
            response = reader.country(remote)
            code = str(response.country.iso_code or "").strip().upper()
            if len(code) == 2:
                return code
        except Exception:
            return ""
    return ""


def detect_preferred_language(request) -> str | None:
    """Return the country-derived default, or ``None`` when undecidable."""

    country = _country_code(request)
    mapping = {str(key).upper(): value for key, value in settings.COUNTRY_LANGUAGE_MAP.items()}
    if country:
        if country in mapping:
            return normalize_ui_language(mapping[country])
        return normalize_ui_language(settings.LANGUAGE_DEFAULT_FOR_UNKNOWN_IP)
    if _is_local_address(request.META.get("REMOTE_ADDR", "")):
        return normalize_ui_language(settings.LANGUAGE_DEFAULT_FOR_LOCAL_IP)
    return None


class CountryLanguageMiddleware:
    """Choose a default UI language from the visitor country when unchosen."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if getattr(settings, "IP_LANGUAGE_DETECTION", False):
            try:
                explicit = (
                    request.COOKIES.get(settings.LANGUAGE_COOKIE_NAME)
                    or request.session.get("_language")
                )
                if not explicit:
                    detected = detect_preferred_language(request)
                    if detected:
                        translation.activate(detected)
                        request.LANGUAGE_CODE = detected
            except Exception:  # pragma: no cover - never break a request
                logger.exception("Country language detection failed")
        return self.get_response(request)


class RuntimePreferencesMiddleware:
    """Apply the small validated settings overlay before every request.

    The file is tiny and only read when present.  Applying it here means a
    saved retrieval/OCR/chunking change takes effect on the next request
    without restarting the web process.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        try:
            apply_runtime_preferences()
        except Exception:  # pragma: no cover - a broken file must not break the UI
            logger.exception("Could not apply runtime preferences")
        return self.get_response(request)


def _wants_json(request) -> bool:
    path = request.path_info or ""
    if path.startswith("/api/"):
        return True
    if request.headers.get("x-requested-with") == "XMLHttpRequest":
        return True
    accept = request.headers.get("accept", "")
    return "application/json" in accept and "text/html" not in accept


def _is_exempt(path: str) -> bool:
    for prefix in getattr(settings, "LOGIN_EXEMPT_PREFIXES", ()):
        if path.startswith(prefix):
            return True
    return False


def _login_redirect(request, *, expired: bool = False):
    login_url = reverse(settings.LOGIN_URL) if settings.LOGIN_URL.startswith("ui:") else settings.LOGIN_URL
    target = request.get_full_path()
    separator = "&" if "?" in login_url else "?"
    url = f"{login_url}{separator}next={quote(target, safe='/')}"
    if expired:
        url += "&expired=1"
    return redirect(url)


class SessionAccessMiddleware:
    """Require login and enforce the inactivity timeout."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path_info or ""
        if _is_exempt(path):
            return self.get_response(request)

        user = getattr(request, "user", None)
        authenticated = bool(user is not None and user.is_authenticated)
        timeout = int(getattr(settings, "IDLE_SESSION_TIMEOUT_SECONDS", 900) or 0)
        now = timezone.now().timestamp()

        if authenticated and timeout > 0:
            try:
                last = float(request.session.get(LAST_ACTIVITY_KEY) or 0)
            except (TypeError, ValueError):
                last = 0.0
            if last and (now - last) > timeout:
                language = current_ui_language(request)
                logout(request)
                if _wants_json(request):
                    message = translate("errors.session_expired", language)
                    return JsonResponse(
                        {
                            "ok": False,
                            "error": "session_expired",
                            "message": message,
                        },
                        status=401,
                    )
                return _login_redirect(request, expired=True)
            request.session[LAST_ACTIVITY_KEY] = now
            request._session_expired_after = timeout  # type: ignore[attr-defined]

        if not authenticated and getattr(settings, "LOGIN_REQUIRED", False):
            if _wants_json(request):
                return JsonResponse(
                    {
                        "ok": False,
                        "error": "authentication_required",
                        "message": translate(
                            "errors.authentication_required",
                            current_ui_language(request),
                        ),
                    },
                    status=401,
                )
            return _login_redirect(request)

        return self.get_response(request)
