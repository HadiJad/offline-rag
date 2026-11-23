"""Text-quality scoring and reversal repair for PDF/OCR output.

Persian/Arabic PDFs often extract with presentation forms, missing ZWNJ,
reversed word/character order or replacement glyphs.  Rather than trusting the
PDF text layer, the extractor scores it; if the score is poor it tries a
reversal repair and/or OCR, then keeps the better result.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass

from apps.nlp.constants import (
    ARABIC_WORD_CUES,
    ENGLISH_STOPWORDS,
    PERSIAN_WORD_CUES,
    PRESENTATION_FORMS_A_END,
    PRESENTATION_FORMS_A_START,
    PRESENTATION_FORMS_B_END,
    PRESENTATION_FORMS_B_START,
    WORD_RE,
    is_arabic_script_char,
)

DEFAULT_ACCEPT_THRESHOLD = 0.55
REVERSAL_MIN_IMPROVEMENT = 0.03


@dataclass(frozen=True)
class QualityScore:
    score: float
    valid_ratio: float
    letter_ratio: float
    word_plausibility: float
    script_consistency: float
    dictionary_ratio: float
    presentation_ratio: float
    replacement_ratio: float
    control_ratio: float
    length_factor: float
    reasons: tuple[str, ...] = ()

    @property
    def acceptable(self) -> bool:
        return self.score >= DEFAULT_ACCEPT_THRESHOLD

    def to_dict(self) -> dict[str, float | str | list[str]]:
        return {
            "score": self.score,
            "valid_ratio": self.valid_ratio,
            "letter_ratio": self.letter_ratio,
            "word_plausibility": self.word_plausibility,
            "script_consistency": self.script_consistency,
            "dictionary_ratio": self.dictionary_ratio,
            "presentation_ratio": self.presentation_ratio,
            "replacement_ratio": self.replacement_ratio,
            "control_ratio": self.control_ratio,
            "length_factor": self.length_factor,
            "reasons": list(self.reasons),
        }


@dataclass(frozen=True)
class ReversalRepair:
    repaired: str
    changed: bool
    method: str
    original_score: float
    repaired_score: float


def _is_presentation_form(char: str) -> bool:
    code = ord(char)
    return (
        PRESENTATION_FORMS_A_START <= code <= PRESENTATION_FORMS_A_END
        or PRESENTATION_FORMS_B_START <= code <= PRESENTATION_FORMS_B_END
    )


def _dictionary_hits(tokens: list[str]) -> int:
    hits = 0
    for token in tokens:
        lowered = token.lower()
        if lowered in ENGLISH_STOPWORDS:
            hits += 1
        elif token in PERSIAN_WORD_CUES or token in ARABIC_WORD_CUES:
            hits += 1
    return hits


def score_text_quality(text: str) -> QualityScore:
    """Return a 0–1 quality score with diagnostic ratios."""

    if not text or not text.strip():
        return QualityScore(
            score=0.0,
            valid_ratio=0.0,
            letter_ratio=0.0,
            word_plausibility=0.0,
            script_consistency=0.0,
            dictionary_ratio=0.0,
            presentation_ratio=0.0,
            replacement_ratio=0.0,
            control_ratio=0.0,
            length_factor=0.0,
            reasons=("empty",),
        )

    length = len(text)
    valid = 0
    letters = 0
    arabic_letters = 0
    latin_letters = 0
    other_letters = 0
    presentation = 0
    replacements = 0
    controls = 0
    for char in text:
        if char == "\ufffd":
            replacements += 1
            continue
        if unicodedata.category(char) in {"Cc", "Cf", "Co", "Cs", "Cn"}:
            if char in "\n\r\t" or char == "\u200c":
                valid += 1
            else:
                controls += 1
            continue
        if char.isprintable() or char.isspace():
            valid += 1
        if char.isalpha():
            letters += 1
            if is_arabic_script_char(char):
                arabic_letters += 1
                if _is_presentation_form(char):
                    presentation += 1
            elif unicodedata.name(char, "").startswith("LATIN") or char.isascii():
                latin_letters += 1
            else:
                other_letters += 1

    tokens = [token for token in WORD_RE.findall(text) if any(ch.isalnum() for ch in token)]
    plausible_tokens = sum(1 for token in tokens if 1 <= len(token) <= 30)
    word_plausibility = plausible_tokens / len(tokens) if tokens else 0.0
    dictionary_ratio = _dictionary_hits(tokens) / len(tokens) if tokens else 0.0

    if arabic_letters and latin_letters:
        script_consistency = 1.0
    elif arabic_letters or latin_letters:
        script_consistency = 1.0 if not other_letters else 0.6
    elif other_letters:
        script_consistency = 0.2
    else:
        script_consistency = 0.0

    valid_ratio = valid / length
    letter_ratio = letters / max(1, sum(1 for char in text if not char.isspace()))
    presentation_ratio = presentation / max(1, arabic_letters)
    replacement_ratio = replacements / length
    control_ratio = controls / length
    length_factor = min(1.0, max(0.25, letters / 40.0))

    score = (
        0.30 * valid_ratio
        + 0.15 * letter_ratio
        + 0.15 * word_plausibility
        + 0.15 * script_consistency
        + 0.10 * length_factor
        + 0.15 * dictionary_ratio
        - 0.50 * presentation_ratio
        - 0.60 * replacement_ratio
        - 0.40 * control_ratio
    )
    reasons: list[str] = []
    if presentation_ratio > 0.2:
        reasons.append("presentation_forms")
    if replacement_ratio > 0:
        reasons.append("replacement_chars")
    if control_ratio > 0:
        reasons.append("control_chars")
    if valid_ratio < 0.8:
        reasons.append("low_valid_ratio")
    if dictionary_ratio == 0 and letters >= 10:
        reasons.append("no_dictionary_hits")
    score = round(max(0.0, min(1.0, score)), 4)
    return QualityScore(
        score=score,
        valid_ratio=round(valid_ratio, 4),
        letter_ratio=round(letter_ratio, 4),
        word_plausibility=round(word_plausibility, 4),
        script_consistency=round(script_consistency, 4),
        dictionary_ratio=round(dictionary_ratio, 4),
        presentation_ratio=round(presentation_ratio, 4),
        replacement_ratio=round(replacement_ratio, 4),
        control_ratio=round(control_ratio, 4),
        length_factor=round(length_factor, 4),
        reasons=tuple(reasons),
    )


def _arabic_letter_ratio(text: str) -> float:
    letters = [char for char in text if char.isalpha()]
    if not letters:
        return 0.0
    return sum(1 for char in letters if is_arabic_script_char(char)) / len(letters)


def _candidates(text: str) -> list[tuple[str, str]]:
    lines = text.splitlines()
    line_char_reversed = "\n".join(line[::-1] for line in lines)
    word_reversed = " ".join(reversed(text.split(" ")))
    line_word_reversed = "\n".join(" ".join(reversed(line.split(" "))) for line in lines)
    # Prefer candidates that preserve line order: reversing the whole page also
    # reverses line order and would scramble multi-line paragraphs even when
    # each line is repaired correctly.
    return [
        (text, "original"),
        (line_char_reversed, "line_char_reverse"),
        (text[::-1], "char_reverse"),
        (line_word_reversed, "line_word_reverse"),
        (word_reversed, "word_reverse"),
    ]


def repair_reversed_text(text: str) -> ReversalRepair:
    """Try reversal repairs for Arabic-script text and keep the best-scoring one."""

    original = score_text_quality(text)
    if _arabic_letter_ratio(text) < 0.4 or len(text.strip()) < 8:
        return ReversalRepair(text, False, "not_applicable", original.score, original.score)

    best_text = text
    best_method = "original"
    best_score = original.score
    for candidate, method in _candidates(text):
        if candidate == text:
            continue
        candidate_score = score_text_quality(candidate).score
        if candidate_score > best_score + 1e-9:
            best_text = candidate
            best_method = method
            best_score = candidate_score

    # Strong structural cue: a reversed line often starts with sentence
    # punctuation and ends with a letter.
    stripped = text.strip()
    if (
        stripped
        and stripped[0] in ".!?؟۔:;؛"
        and stripped[-1].isalpha()
        and best_method == "original"
    ):
        for candidate, method in _candidates(text):
            if candidate == text:
                continue
            candidate_score = score_text_quality(candidate).score
            if candidate_score >= best_score - 0.02:
                best_text, best_method, best_score = candidate, method, candidate_score
                break

    changed = best_text != text and best_score >= original.score + REVERSAL_MIN_IMPROVEMENT
    if not changed:
        return ReversalRepair(text, False, "original", original.score, original.score)
    return ReversalRepair(
        repaired=best_text,
        changed=True,
        method=best_method,
        original_score=original.score,
        repaired_score=round(best_score, 4),
    )


def looks_reversed(text: str) -> bool:
    return repair_reversed_text(text).changed


def needs_ocr(
    text: str,
    *,
    threshold: float = DEFAULT_ACCEPT_THRESHOLD,
    presentation_threshold: float = 0.15,
    replacement_threshold: float = 0.002,
) -> bool:
    """Decide whether a PDF text layer is too damaged to trust.

    Empty pages always need OCR.  Presentation forms are not automatically
    fatal (some legitimate PDFs use them), but a high ratio combined with a
    mediocre score is a strong signal of a broken text layer.
    """

    if not text or not text.strip():
        return True
    quality = score_text_quality(text)
    if quality.score < threshold:
        return True
    if quality.presentation_ratio > presentation_threshold and quality.score < 0.75:
        return True
    if quality.replacement_ratio > replacement_threshold:
        return True
    if quality.control_ratio > 0.02:
        return True
    return False


def prefer_candidate(native: str, candidate: str, *, margin: float = 0.02) -> bool:
    """Return True when ``candidate`` is meaningfully better than ``native``.

    Used to compare a repaired/OCR page against the original text layer.  An
    empty native layer always loses to non-empty candidate text.
    """

    if not candidate or not candidate.strip():
        return False
    if not native or not native.strip():
        return True
    return score_text_quality(candidate).score > score_text_quality(native).score + margin
