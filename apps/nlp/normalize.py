"""Normalization for Persian, Arabic and English document/question text.

Two forms are produced and kept side by side:

``display``
    The text exactly as extracted, with only safe cleanup (NFC, control/BOM
    removal, line-ending normalization).  Diacritics, ZWNJ and presentation
    forms survive because citations must quote the source faithfully.

``search``
    An aggressively normalized form used *only* for indexing and matching:
    NFKC/presentation-form folding, removal of harakat/tatweel/BiDi marks,
    Arabic/Persian letter unification, ASCII digits, canonical punctuation and
    ZWNJ variant handling.  A per-character offset map points every output
    character back to its source index, so a match can be highlighted in the
    original text.

A ``strict`` search form preserves hamza/yeh/kaf/teh-marbuta distinctions and
ZWNJ.  It is stored alongside the loose form so exact quoted matches can be
scored higher than loose spelling-variant matches.

All public functions are pure and idempotent (see tests).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from apps.nlp.constants import (
    DIGIT_TO_ASCII,
    INVISIBLE_CHARS,
    LOOSE_LETTER_MAP,
    PUNCTUATION_MAP,
    TATWEEL,
    ZWNJ,
    is_diacritic,
)

ZwnjMode = Literal["remove", "space", "preserve"]
VALID_ZWNJ_MODES = {"remove", "space", "preserve"}

_SENTENCE_END = re.compile(r"[.!?؟۔:;؛…][\"'»)]*$")
_LIST_MARKER = re.compile(
    r"^\s*(?:[-*•–—]|\(?\d+[.)]|\(?[A-Za-z][.)]|\(?[\u0621-\u064A][.)])\s+"
)
_HYPHEN_END = re.compile(r"[-\u2010\u2011\u2012\u2013]$")
_PERSIAN_LETTER = r"\u0600-\u06FF"
_PERSIAN_PREFIX_SPACE = re.compile(
    rf"(^|[\s،؛.,:!?])(نمی|می)\s+([{_PERSIAN_LETTER}])"
)
_PERSIAN_SUFFIX_SPACE = re.compile(
    rf"([{_PERSIAN_LETTER}]{{3,}})\s+(هایی|های|ها|ترین|تر)(?=$|[\s،؛.,:!?])"
)


@dataclass(frozen=True)
class NormalizedText:
    """A normalized string plus a char-level map back to ``source``."""

    text: str
    source: str
    offsets: tuple[int, ...]
    strict: bool = False
    zwnj_mode: ZwnjMode = "remove"

    def __post_init__(self) -> None:
        if len(self.offsets) != len(self.text):
            raise ValueError(
                f"offset map length {len(self.offsets)} != text length {len(self.text)}"
            )

    def source_span(self, start: int, end: int) -> tuple[int, int]:
        """Map a ``[start, end)`` span in normalized text to source offsets.

        The returned span is inclusive of the source characters that produced
        the normalized characters.  Removed characters between two kept
        characters (for example ZWNJ) fall inside the span, which is exactly
        what a quote highlighter needs.
        """

        if not self.text:
            return (0, 0)
        start = max(0, min(start, len(self.text)))
        end = max(start, min(end, len(self.text)))
        if start == end:
            index = self.offsets[start] if start < len(self.offsets) else self.offsets[-1]
            return (index, index)
        return (self.offsets[start], self.offsets[end - 1] + 1)

    def source_text(self, start: int, end: int) -> str:
        begin, finish = self.source_span(start, end)
        return self.source[begin:finish]

    def __str__(self) -> str:  # pragma: no cover - convenience
        return self.text


@dataclass(frozen=True)
class TextForms:
    """Display + loose/strict search forms for one source text."""

    display: str
    search: NormalizedText
    strict: NormalizedText


def _normalize_nfkc_with_map(text: str) -> tuple[list[str], list[int]]:
    """NFKC-normalize each source character, keeping an exact source index.

    Normalizing per character (rather than the whole string) is intentional:
    it preserves an exact offset map even when NFKC expands one glyph (for
    example a lam-alef presentation form) into several letters.  Combining
    sequences are removed later by the diacritic rule, so the loss of
    cross-character composition does not affect the search form.
    """

    chars: list[str] = []
    source_indices: list[int] = []
    for index, char in enumerate(text):
        folded = unicodedata.normalize("NFKC", char)
        for folded_char in folded:
            chars.append(folded_char)
            source_indices.append(index)
    return chars, source_indices


def _is_control(char: str) -> bool:
    code = ord(char)
    return code < 0x20 or 0x7F <= code <= 0x9F


def _canonical_char(char: str) -> str:
    return PUNCTUATION_MAP.get(char, char)


def normalize_search(
    text: str,
    *,
    strict: bool = False,
    zwnj: ZwnjMode | None = None,
    unify_letters: bool | None = None,
    remove_diacritics: bool = True,
    normalize_digits: bool = True,
    canonical_punctuation: bool = True,
    collapse_whitespace: bool = True,
) -> NormalizedText:
    """Return the normalized search form of ``text`` with an offset map.

    Parameters
    ----------
    strict:
        Keep hamza/yeh/kaf/teh-marbuta distinctions.  Defaults to preserving
        ZWNJ in strict mode (useful for exact quoted phrases).
    zwnj:
        ``remove`` (default loose), ``space`` or ``preserve``.
    unify_letters:
        Override the default (``not strict``) letter unification.
    """

    if zwnj is None:
        zwnj = "preserve" if strict else "remove"
    if zwnj not in VALID_ZWNJ_MODES:
        raise ValueError(f"zwnj must be one of {sorted(VALID_ZWNJ_MODES)}, got {zwnj!r}")
    if unify_letters is None:
        unify_letters = not strict

    folded_chars, folded_sources = _normalize_nfkc_with_map(text)
    pieces: list[tuple[str, int]] = []

    for char, source_index in zip(folded_chars, folded_sources, strict=True):
        if char == ZWNJ:
            if zwnj == "remove":
                continue
            if zwnj == "space":
                pieces.append((" ", source_index))
                continue
            pieces.append((ZWNJ, source_index))
            continue

        if char in INVISIBLE_CHARS or (_is_control(char) and not char.isspace()):
            continue
        if remove_diacritics and is_diacritic(char):
            continue
        if char == TATWEEL:
            continue

        if char.isspace():
            pieces.append((" ", source_index))
            continue

        if normalize_digits and char in DIGIT_TO_ASCII:
            pieces.append((DIGIT_TO_ASCII[char], source_index))
            continue

        if unify_letters and char in LOOSE_LETTER_MAP:
            replacement = LOOSE_LETTER_MAP[char]
            if replacement is None:
                continue
            for replacement_char in replacement:
                pieces.append((replacement_char, source_index))
            continue

        if canonical_punctuation:
            replacement = _canonical_char(char)
            for replacement_char in replacement:
                pieces.append((replacement_char, source_index))
            continue

        pieces.append((char, source_index))

    if collapse_whitespace:
        collapsed: list[tuple[str, int]] = []
        for char, source_index in pieces:
            if char == " ":
                if not collapsed or collapsed[-1][0] == " ":
                    continue
            collapsed.append((char, source_index))
        pieces = collapsed
        while pieces and pieces[0][0] == " ":
            pieces.pop(0)
        while pieces and pieces[-1][0] == " ":
            pieces.pop()

    normalized_text = "".join(char for char, _ in pieces)
    offsets = tuple(source_index for _, source_index in pieces)
    return NormalizedText(
        text=normalized_text,
        source=text,
        offsets=offsets,
        strict=strict,
        zwnj_mode=zwnj,
    )


def normalize_search_text(text: str, **kwargs) -> str:
    """Convenience wrapper returning only the normalized string."""

    return normalize_search(text, **kwargs).text


def normalize_strict(text: str, **kwargs) -> NormalizedText:
    kwargs.setdefault("strict", True)
    return normalize_search(text, **kwargs)


def normalize_loose(text: str, **kwargs) -> NormalizedText:
    kwargs.setdefault("strict", False)
    return normalize_search(text, **kwargs)


def normalize_display(text: str) -> str:
    """Safe cleanup that keeps the source faithful for display and citations.

    Keeps harakat, tatweel, ZWNJ and presentation forms.  Removes only line
    ending inconsistencies, BOM, control characters and invisible BiDi marks
    that would otherwise corrupt rendering or copy/paste.
    """

    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = unicodedata.normalize("NFC", text)
    kept: list[str] = []
    for char in text:
        if char in {"\n", "\t"}:
            kept.append(char)
            continue
        if char in INVISIBLE_CHARS or _is_control(char):
            continue
        kept.append(char)
    cleaned = "".join(kept)
    # Trim trailing spaces on each line but preserve intentional blank lines.
    cleaned = "\n".join(line.rstrip() for line in cleaned.split("\n"))
    return cleaned.strip()


def strip_diacritics(text: str, *, keep_tatweel: bool = False) -> str:
    """Remove harakat/Quranic marks without otherwise changing letters."""

    result = []
    for char in text:
        if is_diacritic(char):
            continue
        if char == TATWEEL and not keep_tatweel:
            continue
        result.append(char)
    return "".join(result)


def strip_invisible(text: str, *, keep_zwnj: bool = True) -> str:
    """Remove control/BiDi/zero-width characters, optionally keeping ZWNJ."""

    return "".join(
        char
        for char in text
        if not _is_control(char)
        and char not in INVISIBLE_CHARS
        and (keep_zwnj or char != ZWNJ)
    )


def normalize_whitespace(text: str, *, preserve_newlines: bool = True) -> str:
    """Collapse spaces/tabs; optionally preserve paragraph breaks."""

    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if preserve_newlines:
        paragraphs = re.split(r"\n\s*\n", text)
        cleaned = []
        for paragraph in paragraphs:
            lines = [re.sub(r"[ \t\f\v]+", " ", line).strip() for line in paragraph.split("\n")]
            cleaned.append(" ".join(line for line in lines if line))
        return "\n\n".join(part for part in cleaned if part)
    return re.sub(r"\s+", " ", text).strip()


def fold_presentation_forms(text: str) -> str:
    """Convert Arabic presentation forms (U+FB50–FDFF, U+FE70–FEFF) to base letters."""

    return "".join(unicodedata.normalize("NFKC", char) for char in text)


def make_text_forms(text: str) -> TextForms:
    """Build display, loose and strict forms from one source string."""

    return TextForms(
        display=normalize_display(text),
        search=normalize_search(text, strict=False),
        strict=normalize_search(text, strict=True),
    )


def repair_line_breaks(text: str) -> str:
    """Join PDF-style broken lines conservatively.

    - hyphenated line endings are joined without the hyphen;
    - a line that does not end a sentence is joined to the next line when the
      next line starts with a letter (lowercase Latin or Arabic script);
    - blank lines always remain paragraph boundaries;
    - list markers and headings are not joined.
    """

    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    result: list[str] = []
    for raw_line in lines:
        line = raw_line.rstrip()
        if not line:
            result.append("")
            continue
        if result and result[-1] and not _LIST_MARKER.match(line):
            previous = result[-1]
            if _HYPHEN_END.search(previous) and line[:1].isalpha():
                result[-1] = previous[:-1] + line.lstrip()
                continue
            next_char = line.lstrip()[:1]
            starts_letter = bool(next_char) and (
                next_char.islower() or "\u0600" <= next_char <= "\u06ff"
            )
            ends_sentence = bool(_SENTENCE_END.search(previous))
            if starts_letter and not ends_sentence:
                joiner = "" if previous.endswith(ZWNJ) else " "
                result[-1] = previous + joiner + line.lstrip()
                continue
        result.append(line)
    return "\n".join(result)


def repair_persian_spacing(text: str) -> str:
    """Repair the most common Persian PDF spacing damage using ZWNJ.

    Only high-confidence patterns are changed: ``می خواهم`` → ``می‌خواهم`` and
    ``کتاب ها`` → ``کتاب‌ها``.  This function is opt-in in the ingestion
    pipeline because aggressive joining can alter meaning.
    """

    text = _PERSIAN_PREFIX_SPACE.sub(lambda m: f"{m.group(1)}{m.group(2)}{ZWNJ}{m.group(3)}", text)
    text = _PERSIAN_SUFFIX_SPACE.sub(lambda m: f"{m.group(1)}{ZWNJ}{m.group(2)}", text)
    return text


def repair_extracted_text(text: str, *, repair_persian: bool = False) -> str:
    """Apply safe line-break repair and optional Persian spacing repair."""

    text = repair_line_breaks(text)
    if repair_persian:
        text = repair_persian_spacing(text)
    return text


def find_all_normalized(haystack: NormalizedText, needle: NormalizedText) -> list[tuple[int, int]]:
    """Find all normalized needle occurrences and map them to source spans.

    Returns source spans, which is what the citation highlighter needs.
    """

    if not needle.text:
        return []
    spans: list[tuple[int, int]] = []
    start = 0
    while True:
        index = haystack.text.find(needle.text, start)
        if index < 0:
            return spans
        spans.append(haystack.source_span(index, index + len(needle.text)))
        start = index + 1


def iter_source_chars(text: str) -> Iterable[tuple[int, str]]:
    """Small helper for diagnostics and tests."""

    yield from enumerate(text)
