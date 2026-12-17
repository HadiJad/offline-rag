"""Validated, persistent runtime preferences for the local UI.

The application is configured primarily through environment variables.  The
settings page intentionally exposes only a small, safe allow-list of numeric,
boolean and choice values; it must never be able to rewrite ``.env``, secrets,
paths or offline guarantees.

Overrides are stored as an atomic JSON file under ``DATA_DIR`` and applied to
Django settings in-process.  The web middleware applies them before each
request and the ingestion worker applies them before each job, so both
processes see a saved change without a restart.  Environment/default values
remain available for the settings page and for the reset action.
"""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from django.conf import settings

logger = logging.getLogger(__name__)

_BOOL_TRUE = frozenset({"1", "true", "yes", "on"})
_OCR_LANGUAGES_RE = re.compile(r"^[a-z]{3}(?:\+[a-z]{3})*$")


@dataclass(frozen=True)
class PreferenceSpec:
    """One editable setting and its validation contract."""

    key: str
    kind: str
    group: str
    label: str
    help: str
    minimum: float | int | None = None
    maximum: float | int | None = None
    step: float | int | None = None
    choices: tuple[str, ...] = ()
    pattern: str = ""
    optional: bool = False


PREFERENCES: tuple[PreferenceSpec, ...] = (
    PreferenceSpec(
        "LLM_PROFILE",
        "choice",
        "llm",
        "pref.llm_profile.label",
        "pref.llm_profile.help",
        choices=("small", "medium", "large"),
    ),
    PreferenceSpec(
        "LLM_LOCAL_MODEL",
        "str",
        "models",
        "pref.local_model.label",
        "pref.local_model.help",
        optional=True,
    ),
    PreferenceSpec(
        "LLM_CONTEXT_SIZE",
        "int",
        "llm",
        "pref.llm_context.label",
        "pref.llm_context.help",
        minimum=1024,
        maximum=32768,
        step=128,
    ),
    PreferenceSpec(
        "LLM_MAX_TOKENS",
        "int",
        "llm",
        "pref.llm_max_tokens.label",
        "pref.llm_max_tokens.help",
        minimum=64,
        maximum=4096,
        step=64,
    ),
    PreferenceSpec(
        "LLM_THREADS",
        "int",
        "llm",
        "pref.llm_threads.label",
        "pref.llm_threads.help",
        minimum=1,
        maximum=64,
        step=1,
    ),
    PreferenceSpec(
        "ONLINE_LLM_ENABLED",
        "bool",
        "online",
        "pref.online_enabled.label",
        "pref.online_enabled.help",
    ),
    PreferenceSpec(
        "ONLINE_LLM_PROVIDER",
        "str",
        "online",
        "pref.online_provider.label",
        "pref.online_provider.help",
        optional=True,
    ),
    PreferenceSpec(
        "ONLINE_LLM_BASE_URL",
        "str",
        "online",
        "pref.online_base_url.label",
        "pref.online_base_url.help",
        optional=True,
    ),
    PreferenceSpec(
        "ONLINE_LLM_API_KEY",
        "secret",
        "online",
        "pref.online_api_key.label",
        "pref.online_api_key.help",
        optional=True,
    ),
    PreferenceSpec(
        "ONLINE_LLM_MODEL",
        "str",
        "models",
        "pref.online_model.label",
        "pref.online_model.help",
        optional=True,
    ),
    PreferenceSpec(
        "ONLINE_LLM_TIMEOUT",
        "int",
        "online",
        "pref.online_timeout.label",
        "pref.online_timeout.help",
        minimum=5,
        maximum=600,
        step=5,
        optional=True,
    ),
    PreferenceSpec(
        "RETRIEVAL_CONFIDENCE_THRESHOLD",
        "float",
        "retrieval",
        "pref.confidence.label",
        "pref.confidence.help",
        minimum=0.0,
        maximum=1.0,
        step=0.01,
    ),
    PreferenceSpec(
        "RETRIEVAL_MIN_COVERAGE",
        "float",
        "retrieval",
        "pref.coverage.label",
        "pref.coverage.help",
        minimum=0.0,
        maximum=1.0,
        step=0.01,
    ),
    PreferenceSpec(
        "RETRIEVAL_RERANK_TOP_K",
        "int",
        "retrieval",
        "pref.top_k.label",
        "pref.top_k.help",
        minimum=1,
        maximum=50,
        step=1,
    ),
    PreferenceSpec(
        "RETRIEVAL_MIN_HITS",
        "int",
        "retrieval",
        "pref.min_hits.label",
        "pref.min_hits.help",
        minimum=1,
        maximum=10,
        step=1,
    ),
    PreferenceSpec(
        "QA_STRICT_VERIFICATION",
        "bool",
        "qa",
        "pref.strict.label",
        "pref.strict.help",
    ),
    PreferenceSpec(
        "QA_DIRECT_MODE_ENABLED",
        "bool",
        "qa",
        "pref.direct.label",
        "pref.direct.help",
    ),
    PreferenceSpec(
        "QA_MODEL_ONLY_MODE",
        "bool",
        "qa",
        "pref.model_only.label",
        "pref.model_only.help",
    ),
    PreferenceSpec(
        "QA_MAX_CONTEXT_SOURCES",
        "int",
        "qa",
        "pref.max_sources.label",
        "pref.max_sources.help",
        minimum=1,
        maximum=20,
        step=1,
    ),
    PreferenceSpec(
        "OCR_ENABLED",
        "bool",
        "ocr",
        "pref.ocr_enabled.label",
        "pref.ocr_enabled.help",
    ),
    PreferenceSpec(
        "OCR_LANGUAGES",
        "str",
        "ocr",
        "pref.ocr_languages.label",
        "pref.ocr_languages.help",
        pattern=_OCR_LANGUAGES_RE.pattern,
    ),
    PreferenceSpec(
        "OCR_DPI",
        "int",
        "ocr",
        "pref.ocr_dpi.label",
        "pref.ocr_dpi.help",
        minimum=100,
        maximum=600,
        step=50,
    ),
    PreferenceSpec(
        "PDF_OCR_FALLBACK",
        "bool",
        "ocr",
        "pref.pdf_ocr.label",
        "pref.pdf_ocr.help",
    ),
    PreferenceSpec(
        "PDF_TEXT_QUALITY_THRESHOLD",
        "float",
        "ocr",
        "pref.pdf_quality.label",
        "pref.pdf_quality.help",
        minimum=0.0,
        maximum=1.0,
        step=0.01,
    ),
    PreferenceSpec(
        "CHUNK_TARGET_TOKENS",
        "int",
        "chunking",
        "pref.chunk_target.label",
        "pref.chunk_target.help",
        minimum=100,
        maximum=4000,
        step=50,
    ),
    PreferenceSpec(
        "CHUNK_MAX_TOKENS",
        "int",
        "chunking",
        "pref.chunk_max.label",
        "pref.chunk_max.help",
        minimum=100,
        maximum=8000,
        step=50,
    ),
    PreferenceSpec(
        "CHUNK_OVERLAP_RATIO",
        "float",
        "chunking",
        "pref.chunk_overlap.label",
        "pref.chunk_overlap.help",
        minimum=0.0,
        maximum=0.5,
        step=0.01,
    ),
    PreferenceSpec(
        "CHUNK_INCLUDE_HEADINGS",
        "bool",
        "chunking",
        "pref.chunk_headings.label",
        "pref.chunk_headings.help",
    ),
)

SPEC_BY_KEY = {spec.key: spec for spec in PREFERENCES}
GROUPS = ("llm", "online", "retrieval", "qa", "ocr", "chunking")
_BASELINE: dict[str, Any] | None = None


def preference_path() -> Path:
    """Return the configured override file path."""

    configured = getattr(settings, "RUNTIME_SETTINGS_FILE", None)
    if configured:
        return Path(configured).expanduser()
    data_dir = Path(getattr(settings, "DATA_DIR", Path.cwd() / "data")).expanduser()
    return data_dir / "runtime_settings.json"


def capture_baseline() -> dict[str, Any]:
    """Remember environment/default values before applying any override."""

    global _BASELINE
    if _BASELINE is None:
        _BASELINE = {
            spec.key: getattr(settings, spec.key, None) for spec in PREFERENCES
        }
    return dict(_BASELINE)


def baseline_values() -> dict[str, Any]:
    return capture_baseline()


def _coerce_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in _BOOL_TRUE


def _coerce(spec: PreferenceSpec, value: Any) -> Any:
    if spec.kind == "bool":
        return _coerce_bool(value)
    if spec.kind == "int":
        return int(value)
    if spec.kind == "float":
        return float(value)
    text = str(value if value is not None else "").strip()
    if spec.kind == "choice":
        return text.lower()
    return text


def _raw_value(data: Mapping[str, Any], key: str) -> Any:
    # QueryDict.get() returns the last value, which is the normal HTML behaviour.
    try:
        return data.get(key)
    except AttributeError:  # pragma: no cover - defensive for exotic mappings
        return None


def validate_preferences(data: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    """Validate a submitted settings form.

    Returns ``(cleaned, errors)``.  ``errors`` maps a setting key to a short,
    translatable error code; the view localizes those codes.  Validation is
    strict: a value outside the documented safe range is never persisted.
    """

    cleaned: dict[str, Any] = {}
    errors: dict[str, str] = {}
    for spec in PREFERENCES:
        raw = _raw_value(data, spec.key)
        if spec.kind == "secret":
            text = str(raw if raw is not None else "").strip()
            if not text:
                # Blank means "keep the stored key"; clearing is done by reset.
                continue
            if len(text) > 4096 or "\n" in text or "\r" in text:
                errors[spec.key] = "invalid"
                continue
            cleaned[spec.key] = text
            continue
        if spec.kind != "bool" and (raw is None or str(raw).strip() == ""):
            if spec.optional:
                if spec.kind in {"int", "float"}:
                    # Keep the current/default number instead of persisting an
                    # empty value for optional numeric online settings.
                    fallback = getattr(settings, spec.key, None)
                    if fallback is None or str(fallback).strip() == "":
                        fallback = spec.minimum if spec.minimum is not None else 0
                    cleaned[spec.key] = fallback
                else:
                    cleaned[spec.key] = ""
                continue
            errors[spec.key] = "required"
            continue
        try:
            value = _coerce(spec, raw)
        except (TypeError, ValueError):
            errors[spec.key] = "number" if spec.kind in {"int", "float"} else "invalid"
            continue
        if spec.kind in {"int", "float"}:
            if spec.minimum is not None and value < spec.minimum:
                errors[spec.key] = "range"
                continue
            if spec.maximum is not None and value > spec.maximum:
                errors[spec.key] = "range"
                continue
        if spec.kind == "choice" and value not in spec.choices:
            errors[spec.key] = "choice"
            continue
        if spec.pattern and not re.fullmatch(spec.pattern, value or ""):
            errors[spec.key] = "format"
            continue
        cleaned[spec.key] = value

    if not errors:
        if cleaned.get("CHUNK_TARGET_TOKENS", 0) > cleaned.get("CHUNK_MAX_TOKENS", 0):
            errors["CHUNK_MAX_TOKENS"] = "chunk_order"
        if cleaned.get("LLM_MAX_TOKENS", 0) >= cleaned.get("LLM_CONTEXT_SIZE", 1):
            errors["LLM_MAX_TOKENS"] = "context_order"
        # Online-provider fields are only validated when the user explicitly
        # enables the online model.  With the toggle off the section may be
        # left empty or half-filled without blocking the settings save.
        if cleaned.get("ONLINE_LLM_ENABLED"):
            base_url = str(cleaned.get("ONLINE_LLM_BASE_URL", "") or "").strip()
            if base_url:
                from urllib.parse import urlparse

                parsed = urlparse(base_url)
                if (
                    parsed.scheme not in {"http", "https"}
                    or not parsed.netloc
                    or parsed.username
                    or parsed.password
                    or parsed.query
                    or parsed.fragment
                ):
                    errors["ONLINE_LLM_BASE_URL"] = "url"
            else:
                errors.setdefault("ONLINE_LLM_BASE_URL", "required")
            if not str(cleaned.get("ONLINE_LLM_MODEL", "") or "").strip():
                errors.setdefault("ONLINE_LLM_MODEL", "required")
        local_model = str(cleaned.get("LLM_LOCAL_MODEL", "") or "").strip()
        if local_model:
            from apps.llm.profiles import resolve_local_model_choice

            if resolve_local_model_choice(local_model) is None:
                errors["LLM_LOCAL_MODEL"] = "choice"
    return cleaned, errors


def load_overrides() -> dict[str, Any]:
    """Load valid overrides, ignoring unknown keys and corrupt files."""

    path = preference_path()
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        logger.warning("Ignoring unreadable runtime preference file %s", path)
        return {}
    if not isinstance(raw, dict):
        return {}
    overrides: dict[str, Any] = {}
    for key, value in raw.items():
        spec = SPEC_BY_KEY.get(str(key))
        if spec is None:
            continue
        try:
            candidate = _coerce(spec, value)
        except (TypeError, ValueError):
            continue
        if spec.kind == "choice" and candidate not in spec.choices:
            continue
        if spec.kind in {"int", "float"} and (
            (spec.minimum is not None and candidate < spec.minimum)
            or (spec.maximum is not None and candidate > spec.maximum)
        ):
            continue
        if spec.pattern and not re.fullmatch(spec.pattern, candidate or ""):
            continue
        overrides[spec.key] = candidate
    return overrides


def save_overrides(values: Mapping[str, Any]) -> Path:
    """Atomically persist validated overrides with owner-only permissions."""

    cleaned: dict[str, Any] = {}
    for key, value in values.items():
        spec = SPEC_BY_KEY.get(str(key))
        if spec is None:
            continue
        try:
            cleaned[spec.key] = _coerce(spec, value)
        except (TypeError, ValueError):
            continue
    path = preference_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp_name = tempfile.mkstemp(
        prefix=".runtime-settings-", suffix=".tmp", dir=path.parent
    )
    temp_path = Path(temp_name)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(cleaned, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise
    return path


def apply_runtime_preferences() -> dict[str, Any]:
    """Apply saved overrides to Django settings in this process."""

    capture_baseline()
    overrides = load_overrides()
    for key, value in overrides.items():
        setattr(settings, key, value)
    return overrides


def clear_preference_file() -> None:
    preference_path().unlink(missing_ok=True)


def reset_runtime_preferences() -> dict[str, Any]:
    """Delete overrides and restore the captured environment/default values."""

    clear_preference_file()
    baseline = capture_baseline()
    for key, value in baseline.items():
        setattr(settings, key, value)
    return dict(baseline)


def current_values() -> dict[str, Any]:
    return {spec.key: getattr(settings, spec.key, None) for spec in PREFERENCES}


def reset_baseline_cache() -> None:
    """Forget captured defaults (tests and explicit environment reloads)."""

    global _BASELINE
    _BASELINE = None


def preference_state() -> list[dict[str, Any]]:
    """Template-friendly grouped state, with baseline values for reset hints."""

    baseline = capture_baseline()
    overrides = load_overrides()
    current = current_values()
    groups: list[dict[str, Any]] = []
    for group in GROUPS:
        items = []
        for spec in PREFERENCES:
            if spec.group != group:
                continue
            value = current.get(spec.key)
            is_secret = spec.kind == "secret"
            items.append(
                {
                    "key": spec.key,
                    "kind": spec.kind,
                    "label": spec.label,
                    "help": spec.help,
                    "group": group,
                    "value": "" if is_secret else value,
                    "has_value": bool(str(value or "").strip()),
                    "is_secret": is_secret,
                    "default": "" if is_secret else baseline.get(spec.key),
                    "overridden": spec.key in overrides,
                    "minimum": spec.minimum,
                    "maximum": spec.maximum,
                    "step": spec.step,
                    "choices": spec.choices,
                    "bool_value": bool(value),
                    "is_true": _coerce_bool(value),
                }
            )
        groups.append({"key": group, "items": items})
    return groups


def preference_labels() -> dict[str, dict[str, str]]:
    """Return spreadsheet-friendly metadata used by docs/tests."""

    return {
        spec.key: {
            "group": spec.group,
            "kind": spec.kind,
            "label": spec.label,
            "help": spec.help,
        }
        for spec in PREFERENCES
    }


__all__ = [
    "GROUPS",
    "PREFERENCES",
    "SPEC_BY_KEY",
    "PreferenceSpec",
    "apply_runtime_preferences",
    "baseline_values",
    "capture_baseline",
    "clear_preference_file",
    "current_values",
    "load_overrides",
    "preference_labels",
    "preference_path",
    "preference_state",
    "reset_baseline_cache",
    "reset_runtime_preferences",
    "save_overrides",
    "validate_preferences",
]
