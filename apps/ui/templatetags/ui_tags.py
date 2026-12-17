"""Template helpers for the local trilingual dictionary."""

from __future__ import annotations

from django import template

from apps.ui.i18n import translate

register = template.Library()


@register.simple_tag(takes_context=True)
def t(context, key: str, **values: object) -> str:
    """Translate ``key`` for the active interface language."""

    language = context.get("UI_LANG", "en")
    return translate(key, language, **values)


@register.filter
def ui_language_name(code: str) -> str:
    return {"fa": "فارسی", "ar": "العربية", "en": "English"}.get(
        str(code or "").lower(), str(code or "")
    )


@register.filter
def get_item(mapping, key):
    """Safe dictionary lookup for per-field validation messages."""

    if hasattr(mapping, "get"):
        return mapping.get(key, "")
    return ""
