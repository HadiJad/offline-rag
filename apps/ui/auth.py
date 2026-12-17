"""Local login/logout views for the trilingual UI."""

from __future__ import annotations

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.http import HttpResponseRedirect
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods, require_POST

from apps.ui.context_processors import current_ui_language
from apps.ui.i18n import translate
from apps.ui.middleware import LAST_ACTIVITY_KEY


def _safe_next(request, target: str) -> str:
    value = str(target or "").strip()
    if value and url_has_allowed_host_and_scheme(
        value,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return value
    return reverse(settings.LOGIN_REDIRECT_URL) if settings.LOGIN_REDIRECT_URL.startswith("ui:") else "/"


def _remember_activity(request) -> None:
    try:
        request.session[LAST_ACTIVITY_KEY] = timezone.now().timestamp()
    except Exception:  # pragma: no cover - session backend edge case
        pass


@never_cache
@csrf_protect
@require_http_methods(["GET", "POST"])
def login_view(request):
    language = current_ui_language(request)
    next_url = request.POST.get("next") or request.GET.get("next") or ""
    if request.user.is_authenticated:
        return redirect(_safe_next(request, next_url))

    username = ""
    error = ""
    if request.method == "POST":
        username = str(request.POST.get("username") or "").strip()
        password = str(request.POST.get("password") or "")
        if not username or not password:
            error = translate("login.error.required", language)
        else:
            user = authenticate(request, username=username, password=password)
            if user is None:
                error = translate("login.error.invalid", language)
            elif not user.is_active:
                error = translate("login.error.inactive", language)
            else:
                login(request, user)
                try:
                    request.session.cycle_key()
                except Exception:  # pragma: no cover
                    pass
                _remember_activity(request)
                messages.success(
                    request,
                    translate("login.success", language, username=user.get_username()),
                )
                return HttpResponseRedirect(_safe_next(request, next_url))

    return render(
        request,
        "ui/login.html",
        {
            "error": error,
            "next": next_url,
            "username": username,
            "expired": bool(request.GET.get("expired")),
        },
    )


@never_cache
@require_POST
def logout_view(request):
    language = current_ui_language(request)
    logout(request)
    messages.success(request, translate("login.logged_out", language))
    return redirect(settings.LOGOUT_REDIRECT_URL)
