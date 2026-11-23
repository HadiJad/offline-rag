"""Template context for the bilingual, RTL/LTR interface."""

from __future__ import annotations

from django.conf import settings
from django.utils import translation

from apps.ui.i18n import normalize_ui_language, ui_strings


def current_ui_language(request) -> str:
    code = getattr(request, "LANGUAGE_CODE", None) or translation.get_language()
    return normalize_ui_language(code)


def ui_context(request) -> dict:
    language = current_ui_language(request)
    return {
        "UI_LANG": language,
        "UI_DIR": "rtl" if language == "fa" else "ltr",
        "UI_STRINGS": ui_strings(language),
        "UI_LANGUAGES": [
            {"code": code, "name": name}
            for code, name in settings.LANGUAGES
            if code in {"en", "fa"}
        ],
    }
