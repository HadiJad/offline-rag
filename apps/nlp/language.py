"""Script-aware language detection for Persian, Arabic, English and mixed text.

No single third-party detector handles Persian/Arabic short text reliably, so
this module combines:

- Unicode script ratios (Arabic script vs Latin);
- Persian-specific letters (پ چ ژ گ) and the Persian yeh/kaf (ی ک);
- Arabic-specific cues (ي ك ة ى and harakat);
- small distinctive word lists.

The detector is used per query, per paragraph and per chunk.  It returns an
explicit confidence and score map so callers can choose to fall back to
``mixed``/``unknown`` rather than silently mislabel text.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field

from apps.nlp.constants import (
    ARABIC_KAF,
    ARABIC_WORD_CUES,
    ARABIC_YEH,
    PERSIAN_KAF,
    PERSIAN_ONLY_LETTERS,
    PERSIAN_WORD_CUES,
    PERSIAN_YEH,
    WORD_RE,
    is_arabic_script_char,
    is_diacritic,
)

VALID_LANGUAGES = frozenset({"fa", "ar", "en", "mixed", "unknown"})
RTL_LANGUAGES = frozenset({"fa", "ar"})


@dataclass(frozen=True)
class LanguageResult:
    code: str
    confidence: float
    scores: dict[str, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.code not in VALID_LANGUAGES:
            raise ValueError(f"invalid language code: {self.code!r}")
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError("confidence must be between 0 and 1")

    @property
    def is_rtl(self) -> bool:
        return self.code in RTL_LANGUAGES

    @property
    def is_mixed(self) -> bool:
        return self.code == "mixed"


def _is_latin_letter(char: str) -> bool:
    if not char.isalpha():
        return False
    name = unicodedata.name(char, "")
    return name.startswith("LATIN") or char.isascii()


def _count_letters(text: str) -> tuple[int, int, int]:
    arabic = latin = other = 0
    for char in text:
        if not char.isalpha():
            continue
        if is_arabic_script_char(char):
            arabic += 1
        elif _is_latin_letter(char):
            latin += 1
        else:
            other += 1
    return arabic, latin, other


def _words(text: str) -> list[str]:
    words = []
    for token in WORD_RE.findall(text):
        words.append(token.lower() if token.isascii() else token)
    return words


def _arabic_script_scores(text: str, arabic_letters: int) -> tuple[float, float, dict[str, float]]:
    persian_only = sum(1 for char in text if char in PERSIAN_ONLY_LETTERS)
    persian_yeh_kaf = sum(1 for char in text if char in {PERSIAN_YEH, PERSIAN_KAF})
    arabic_specific = sum(
        1 for char in text if char in {ARABIC_YEH, ARABIC_KAF, "\u0629", "\u0649"}
    )
    diacritics = sum(1 for char in text if is_diacritic(char))

    words = _words(text)
    fa_hits = sum(1 for word in words if word in PERSIAN_WORD_CUES)
    ar_hits = sum(1 for word in words if word in ARABIC_WORD_CUES)

    fa_score = 3.0 * persian_only + 1.4 * persian_yeh_kaf + 1.2 * fa_hits
    ar_score = 3.0 * arabic_specific + 0.6 * diacritics + 1.2 * ar_hits

    # A little base mass prevents a single cue from dominating a long text.
    fa_score += 0.02 * arabic_letters
    ar_score += 0.02 * arabic_letters
    return fa_score, ar_score, {
        "fa": round(fa_score, 4),
        "ar": round(ar_score, 4),
        "persian_letters": float(persian_only),
        "persian_yeh_kaf": float(persian_yeh_kaf),
        "arabic_specific": float(arabic_specific),
        "diacritics": float(diacritics),
        "fa_word_hits": float(fa_hits),
        "ar_word_hits": float(ar_hits),
    }


def detect_language(text: str) -> LanguageResult:
    """Detect ``fa``, ``ar``, ``en``, ``mixed`` or ``unknown``.

    The detector is intentionally conservative for short ambiguous strings:
    it returns ``unknown`` with low confidence instead of guessing when no
    distinctive cue exists.
    """

    if not text or not text.strip():
        return LanguageResult("unknown", 0.0, {})

    arabic_letters, latin_letters, other_letters = _count_letters(text)
    total = arabic_letters + latin_letters + other_letters
    if total == 0:
        return LanguageResult("unknown", 0.0, {})

    arabic_ratio = arabic_letters / total
    latin_ratio = latin_letters / total

    if arabic_letters and latin_letters:
        # Mixed-script content: both scripts carry meaningful mass.
        if arabic_ratio >= 0.12 and latin_ratio >= 0.12:
            fa_score, ar_score, detail = _arabic_script_scores(text, arabic_letters)
            detail["en"] = round(latin_letters / total, 4)
            return LanguageResult(
                "mixed",
                confidence=round(min(arabic_ratio, latin_ratio) * 2, 4),
                scores=detail,
            )

    if latin_ratio >= 0.85 and arabic_letters == 0:
        return LanguageResult("en", round(latin_ratio, 4), {"en": round(latin_ratio, 4)})

    if arabic_ratio >= 0.85:
        fa_score, ar_score, detail = _arabic_script_scores(text, arabic_letters)
        total_score = fa_score + ar_score
        if total_score == 0:
            return LanguageResult("unknown", 0.0, detail)
        difference = abs(fa_score - ar_score)
        ratio = difference / total_score
        if fa_score and ar_score:
            balance = min(fa_score, ar_score) / max(fa_score, ar_score)
            if balance >= 0.4 and min(fa_score, ar_score) >= 1.5:
                detail["balance"] = round(balance, 4)
                return LanguageResult("mixed", round(1.0 - balance, 4), detail)
        code = "fa" if fa_score > ar_score else "ar"
        return LanguageResult(code, round(max(0.2, ratio), 4), detail)

    # Other scripts (Cyrillic, CJK, ...) are not target languages.
    if other_letters / total >= 0.5:
        return LanguageResult("unknown", 0.2, {"other": round(other_letters / total, 4)})

    # Fall back to the dominant target script if one is present.
    if latin_letters > arabic_letters:
        return LanguageResult("en", round(latin_letters / total, 4), {"en": 1.0})
    if arabic_letters:
        fa_score, ar_score, detail = _arabic_script_scores(text, arabic_letters)
        code = "fa" if fa_score >= ar_score else "ar"
        return LanguageResult(code, 0.3, detail)
    return LanguageResult("unknown", 0.0, {})


def detect_script(text: str) -> str:
    """Return ``arabic``, ``latin``, ``mixed``, ``other`` or ``none``."""

    arabic, latin, other = _count_letters(text)
    total = arabic + latin + other
    if total == 0:
        return "none"
    if arabic and latin:
        return "mixed"
    if arabic:
        return "arabic"
    if latin:
        return "latin"
    return "other"


def is_rtl(text_or_code: str) -> bool:
    """True if the argument is an RTL language code or RTL-dominant text."""

    if text_or_code in RTL_LANGUAGES:
        return True
    if text_or_code in {"en", "mixed", "unknown"}:
        return False
    return detect_language(text_or_code).is_rtl


def language_name(code: str) -> str:
    return {
        "fa": "Persian",
        "ar": "Arabic",
        "en": "English",
        "mixed": "Mixed",
        "unknown": "Unknown",
    }.get(code, code)


def language_name_fa(code: str) -> str:
    return {
        "fa": "فارسی",
        "ar": "عربی",
        "en": "انگلیسی",
        "mixed": "ترکیبی",
        "unknown": "نامشخص",
    }.get(code, code)
