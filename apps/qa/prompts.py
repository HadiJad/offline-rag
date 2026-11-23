"""Versioned prompt templates for grounded, direct and rewrite generation.

Templates live in ``apps/qa/prompts`` as plain UTF-8 files so prompt changes are
reviewable and versioned.  The structural labels (``ANSWER``, ``SOURCES``,
``QUOTES``) stay in English for deterministic parsing; a language instruction
appended to the system prompt controls the answer language.

Only template names matching ``[a-z0-9_]+`` are accepted, so a user-supplied
name can never escape the prompt directory.  No template is downloaded.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from string import Template

from django.conf import settings

PROMPT_DIR = Path(__file__).resolve().parent / "prompts"
DEFAULT_PROMPT_VERSION = "v1"
_TEMPLATE_NAME_RE = re.compile(r"^[a-z0-9_]+$")
_LANGUAGE_FILES = {
    "fa": "language_fa",
    "ar": "language_ar",
    "en": "language_en",
    "mixed": "language_mixed",
}
SUPPORTED_LANGUAGES = frozenset(_LANGUAGE_FILES)


class PromptError(ValueError):
    """A prompt template is missing, malformed or has an unknown version."""


def prompt_version(version: str | None = None) -> str:
    value = str(version if version is not None else getattr(settings, "QA_PROMPT_VERSION", DEFAULT_PROMPT_VERSION))
    value = value.strip()
    if not _TEMPLATE_NAME_RE.fullmatch(value):
        raise PromptError(f"Invalid prompt version {value!r}")
    return value


def _template_path(name: str, version: str) -> Path:
    if not _TEMPLATE_NAME_RE.fullmatch(name):
        raise PromptError(f"Invalid prompt template name {name!r}")
    path = PROMPT_DIR / f"{name}_{version}.txt"
    resolved = path.resolve()
    if PROMPT_DIR.resolve() not in resolved.parents:
        raise PromptError("Prompt path escapes the prompt directory")
    if not resolved.is_file():
        raise PromptError(f"Prompt template not found: {resolved.name}")
    return resolved


@lru_cache(maxsize=64)
def _read_template(name: str, version: str) -> str:
    return _template_path(name, version).read_text(encoding="utf-8").strip()


def load_template(name: str, *, version: str | None = None) -> str:
    """Return a raw template (cached).  Raises :class:`PromptError`."""

    return _read_template(name, prompt_version(version))


def render_template(name: str, *, version: str | None = None, **values: str) -> str:
    """Render ``$placeholder`` values without evaluating arbitrary expressions."""

    template = Template(load_template(name, version=version))
    try:
        return template.substitute({key: str(value) for key, value in values.items()})
    except KeyError as exc:
        raise PromptError(f"Missing prompt value {exc.args[0]!r} for {name}") from exc


def unresolved_placeholders(text: str) -> list[str]:
    """Return ``$names`` left in a rendered prompt (diagnostics/tests)."""

    return sorted(set(re.findall(r"\$([A-Za-z_][A-Za-z0-9_]*)", text)))


def language_instruction(language: str, *, version: str | None = None) -> str:
    """Return the output-language instruction; unknown/mixed falls back safely."""

    normalized = str(language or "").lower()
    name = _LANGUAGE_FILES.get(normalized)
    if name is None:
        name = _LANGUAGE_FILES["en"] if normalized in {"", "unknown"} else _LANGUAGE_FILES["mixed"]
    return load_template(name, version=version)


def grounded_system_prompt(language: str, *, version: str | None = None) -> str:
    return render_template(
        "system_grounded",
        version=version,
        language_instruction=language_instruction(language, version=version),
    )


def grounded_user_prompt(
    question: str,
    evidence: str,
    conversation: str = "",
    *,
    version: str | None = None,
) -> str:
    return render_template(
        "user_grounded",
        version=version,
        question=question,
        evidence=evidence,
        conversation=conversation or "(none)",
    )


def rewrite_prompt(question: str, conversation: str, *, version: str | None = None) -> str:
    return render_template(
        "rewrite",
        version=version,
        question=question,
        conversation=conversation or "(none)",
    )


def direct_system_prompt(language: str, *, version: str | None = None) -> str:
    return render_template(
        "direct_system",
        version=version,
        language_instruction=language_instruction(language, version=version),
    )


def direct_user_prompt(question: str, *, version: str | None = None) -> str:
    return render_template("direct_user", version=version, question=question)


def verification_feedback_prompt(
    issues: list[str] | tuple[str, ...],
    language: str,
    *,
    version: str | None = None,
) -> str:
    return render_template(
        "verification_feedback",
        version=version,
        issues="\n".join(f"- {issue}" for issue in issues),
        language_instruction=language_instruction(language, version=version),
    )


__all__ = [
    "DEFAULT_PROMPT_VERSION",
    "PROMPT_DIR",
    "PromptError",
    "SUPPORTED_LANGUAGES",
    "direct_system_prompt",
    "direct_user_prompt",
    "grounded_system_prompt",
    "grounded_user_prompt",
    "language_instruction",
    "load_template",
    "prompt_version",
    "render_template",
    "rewrite_prompt",
    "unresolved_placeholders",
    "verification_feedback_prompt",
]
