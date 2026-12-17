"""Template context for the trilingual, RTL/LTR interface."""

from __future__ import annotations

from django.conf import settings
from django.utils import translation

from apps.llm.openai_compatible import (
    online_config_from_settings,
    validate_online_config,
)
from apps.ui.i18n import normalize_ui_language, ui_strings

UI_LANGUAGE_META = {
    "en": {
        "name": "English",
        "native": "English",
        "flag": "img/flags/gb.svg",
        "short": "EN",
    },
    "fa": {
        "name": "فارسی",
        "native": "فارسی",
        "flag": "img/flags/ir.svg",
        "short": "FA",
    },
    "ar": {
        "name": "العربية",
        "native": "العربية",
        "flag": "img/flags/sa.svg",
        "short": "AR",
    },
}


def current_ui_language(request) -> str:
    code = getattr(request, "LANGUAGE_CODE", None) or translation.get_language()
    return normalize_ui_language(code)


def ui_context(request) -> dict:
    language = current_ui_language(request)
    languages = []
    for code, name in settings.LANGUAGES:
        if code not in {"en", "fa", "ar"}:
            continue
        meta = UI_LANGUAGE_META.get(code, {})
        languages.append(
            {
                "code": code,
                "name": name,
                "native": meta.get("native", name),
                "flag": meta.get("flag", ""),
                "short": meta.get("short", code.upper()),
            }
        )
    online = online_config_from_settings(settings)
    online_ready, _online_reason = validate_online_config(online)
    return {
        "ONLINE_LLM": {
            "enabled": bool(online["enabled"]),
            "configured": bool(online["enabled"] and online_ready),
            "provider": online["provider"],
            "model": online["model"],
        },
        "UI_LANG": language,
        "UI_DIR": "rtl" if language in {"fa", "ar"} else "ltr",
        "UI_STRINGS": ui_strings(language),
        "UI_LANGUAGES": languages,
        "UI_CURRENT_LANGUAGE": UI_LANGUAGE_META.get(language, {}),
        "IDLE_SESSION_TIMEOUT_SECONDS": int(
            getattr(settings, "IDLE_SESSION_TIMEOUT_SECONDS", 900) or 0
        ),
        "LOGIN_REQUIRED": bool(getattr(settings, "LOGIN_REQUIRED", False)),
    }
