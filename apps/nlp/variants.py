"""Query normalization variants for Persian/Arabic spelling diversity.

A user may type ``می‌خواهم``, ``می خواهم`` or ``میخواهم``; Arabic may be written
with ``ي``/``ك`` or Persian ``ی``/``ک``; digits may be Persian, Arabic-Indic or
Western.  Retrieval generates a bounded set of normalized variants, each with a
weight, and fuses their results.  The base loose form always has the highest
weight; the strict form is kept for exact quoted matches.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from apps.nlp.constants import (
    ARABIC_INDIC_DIGITS,
    ASCII_DIGITS,
    PERSIAN_DIGITS,
    ZWNJ,
    to_arabic_indic_digits,
    to_persian_digits,
)
from apps.nlp.normalize import (
    normalize_display,
    normalize_search,
    strip_diacritics,
)
from apps.nlp.tokenize import tokenize_for_index

_WORD_BOUNDARY = re.compile(r"[^\W_]+", re.UNICODE)
_PERSIAN_PREFIX = re.compile(r"^(نمی|می)(?=[\u0600-\u06FF])")
_PERSIAN_SUFFIX = re.compile(r"([\u0600-\u06FF]{3,})(هایی|های|ها|ترین|تر)$")


@dataclass(frozen=True)
class QueryVariant:
    text: str
    kind: str
    weight: float = 1.0
    raw: str = ""


def _unique(items: list[str]) -> tuple[str, ...]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return tuple(result)


def zwnj_variants(text: str) -> tuple[str, ...]:
    """Generate ZWNJ/space/joined variants, including common Persian affixes."""

    forms: list[str] = [text]
    if ZWNJ in text:
        forms.append(text.replace(ZWNJ, ""))
        forms.append(text.replace(ZWNJ, " "))
    # "می خواهم" / "نمی خواهم" -> half-space form.
    forms.append(re.sub(r"(^|[\s،؛.,:!?])(نمی|می)\s+", rf"\1\2{ZWNJ}", text))
    # "کتاب ها" / "کتاب های" -> half-space form.
    forms.append(
        re.sub(
            r"([\u0600-\u06FF]{3,})\s+(هایی|های|ها|ترین|تر)(?=$|[\s،؛.,:!?])",
            rf"\1{ZWNJ}\2",
            text,
        )
    )
    # A word that already has a ZWNJ: also try its two halves separated by a space.
    if ZWNJ in text:
        forms.append(text.replace(ZWNJ, " ").replace("  ", " "))
    return _unique([form for form in forms if form])


def word_variants(word: str) -> tuple[str, ...]:
    """Variants for one token (affix joining/splitting)."""

    variants: list[str] = [word]
    if ZWNJ in word:
        variants.extend([word.replace(ZWNJ, ""), word.replace(ZWNJ, " ")])
    else:
        prefix = _PERSIAN_PREFIX.match(word)
        if prefix:
            rest = word[prefix.end() :]
            variants.extend([f"{prefix.group(1)}{ZWNJ}{rest}", f"{prefix.group(1)} {rest}"])
        suffix = _PERSIAN_SUFFIX.match(word)
        if suffix:
            stem, ending = suffix.groups()
            variants.extend([f"{stem}{ZWNJ}{ending}", f"{stem} {ending}"])
    return _unique(variants)


def letter_variants(text: str) -> tuple[str, ...]:
    """Arabic yeh/kaf ↔ Persian yeh/kaf, and hamza-normalized forms."""

    forms: list[str] = [
        text,
        text.replace("\u064a", "\u06cc").replace("\u0643", "\u06a9"),
        text.replace("\u06cc", "\u064a").replace("\u06a9", "\u0643"),
    ]
    return _unique(forms)


def digit_variants(text: str) -> tuple[str, ...]:
    """Persian/Arabic-Indic/Western digit representations of the same number."""

    ascii_text = text.translate(str.maketrans(PERSIAN_DIGITS + ARABIC_INDIC_DIGITS, ASCII_DIGITS * 2))
    return _unique(
        [
            text,
            ascii_text,
            to_persian_digits(ascii_text),
            to_arabic_indic_digits(ascii_text),
        ]
    )


def affix_variants(text: str) -> tuple[str, ...]:
    """Replace one affix-bearing token at a time with its ZWNJ/space variants."""

    forms: list[str] = [text]
    forms.extend(zwnj_variants(text))
    for match in _WORD_BOUNDARY.finditer(text):
        word = match.group(0)
        for variant in word_variants(word):
            if variant == word:
                continue
            forms.append(text[: match.start()] + variant + text[match.end() :])
    return _unique(forms)


def _add_variant(
    collected: dict[str, QueryVariant],
    raw: str,
    kind: str,
    weight: float,
    *,
    strict: bool = False,
    max_variants: int,
) -> None:
    if len(collected) >= max_variants and kind not in {"loose", "strict"}:
        return
    normalized = normalize_search(raw, strict=strict)
    if not normalized.text:
        return
    existing = collected.get(normalized.text)
    if existing is None or weight > existing.weight:
        collected[normalized.text] = QueryVariant(
            text=normalized.text,
            kind=kind,
            weight=round(weight, 3),
            raw=raw,
        )


def generate_query_variants(query: str, *, max_variants: int = 32) -> tuple[QueryVariant, ...]:
    """Return a deduplicated, weighted set of searchable query variants."""

    if max_variants < 1:
        raise ValueError("max_variants must be positive")
    display = normalize_display(query)
    if not display:
        return ()

    collected: dict[str, QueryVariant] = {}
    _add_variant(collected, query, "loose", 1.0, max_variants=max_variants)
    _add_variant(collected, query, "strict", 1.15, strict=True, max_variants=max_variants)

    # ZWNJ and affix variants, in loose and strict forms.
    for form in zwnj_variants(display):
        _add_variant(collected, form, "zwnj", 0.97, max_variants=max_variants)
        _add_variant(collected, form, "zwnj_strict", 0.96, strict=True, max_variants=max_variants)

    # Arabic/Persian letter variants.
    for form in letter_variants(display):
        _add_variant(collected, form, "letters", 0.94, max_variants=max_variants)
        _add_variant(collected, form, "letters_strict", 0.93, strict=True, max_variants=max_variants)

    # Diacritics: the loose form already removes them; keep an explicit variant
    # for exact phrase scoring and debugging.
    stripped = strip_diacritics(display)
    if stripped != display:
        _add_variant(collected, stripped, "no_diacritics", 0.95, max_variants=max_variants)

    # Digit representations.
    for form in digit_variants(display):
        _add_variant(collected, form, "digits", 0.90, max_variants=max_variants)

    # Affix-bearing tokens.
    for form in affix_variants(display):
        _add_variant(collected, form, "affix", 0.92, max_variants=max_variants)

    # Stable order: highest weight first, then shorter/first-seen text.
    return tuple(sorted(collected.values(), key=lambda variant: (-variant.weight, variant.text)))


def expand_query_terms(query: str, *, max_variants: int = 16) -> dict[str, tuple[str, ...]]:
    """Build lexical terms (words, stems, ngrams) from all query variants."""

    variants = generate_query_variants(query, max_variants=max_variants)
    words: list[str] = []
    stems: list[str] = []
    ngrams: list[str] = []
    for variant in variants:
        tokens = tokenize_for_index(variant.text, include_ngrams=True, normalize=False)
        words.extend(tokens.words)
        stems.extend(tokens.stems)
        ngrams.extend(tokens.ngrams)
    return {
        "words": _unique(words),
        "stems": _unique(stems),
        "ngrams": _unique(ngrams),
    }


def query_variant_texts(query: str, *, max_variants: int = 32) -> tuple[str, ...]:
    """Convenience wrapper used by retrieval and tests."""

    return tuple(variant.text for variant in generate_query_variants(query, max_variants=max_variants))
