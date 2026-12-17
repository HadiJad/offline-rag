"""Parse and verify citation-grounded model answers.

Grounded prompts ask for three English-labelled sections (``ANSWER``,
``SOURCES``, ``QUOTES``).  Real local models are imperfect, so parsing is
deliberately tolerant: markdown decorations, Persian/Arabic labels, guillemets
and missing section headers are accepted.  Verification is deliberately strict:

* every cited ``[S#]`` must refer to supplied evidence;
* every quotation must occur verbatim (loose normalization: harakat,
  Persian/Arabic yeh-kaf, digits and ZWNJ variants) in the cited source;
* a cited source must back at least one verified quotation;
* a factual answer must contain at least one inline citation.

``NOT_FOUND`` is a valid model output and is treated as a refusal, never as an
answer.  Issues are returned as data so the pipeline can either regenerate once
with precise feedback or refuse without exposing an unsupported claim.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from django.conf import settings

from apps.nlp.normalize import normalize_search_text
from apps.qa.context import ContextBundle

DEFAULT_QUOTE_MIN_CHARS = 8
MAX_QUOTES = 24

INLINE_CITATION_RE = re.compile(r"\[\s*[Ss](\d{1,3})\s*\]")
_QUOTE_CHARS = "\"'`«»“”„‟‹›‚‘’"
_TERMINAL_PUNCTUATION = ".!?؟۔…:;،,"
_SECTION_ALIASES = {
    "answer": ("answer", "پاسخ", "جواب"),
    "sources": ("sources", "source", "منابع", "منبع"),
    "quotes": ("quotes", "quote", "نقل قول", "نقل\u200cقول", "اقتباس", "شواهد"),
}
_SECTION_RE = re.compile(
    r"^\s*(?:[#>*_]{1,3}\s*)*(?:\*\*)?\s*"
    r"(?P<label>answer|sources?|quotes?|پاسخ|جواب|منابع|منبع|نقل\s*قول|نقل\u200cقول|اقتباس|شواهد)"
    r"\s*(?:\*\*)?\s*[:：]?\s*(?P<rest>.*)$",
    re.IGNORECASE,
)
_QUOTE_LINE_RE = re.compile(
    r"^\s*(?:[-*•]\s*)?(?:\[\s*[Ss](\d{1,3})\s*\]|[Ss](\d{1,3}))\s*[:：\-–]?\s*(?P<quote>.*)$"
)
_INLINE_QUOTE_RE = re.compile(r"[\"“«]([^\"”»\n]{4,300})[\"”»]")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?؟۔])\s+|\n+")


@dataclass(frozen=True)
class ParsedQuote:
    source_index: int
    quote: str

    def as_dict(self) -> dict:
        return {"source_index": self.source_index, "quote": self.quote}


@dataclass
class ParsedAnswer:
    raw: str
    answer: str
    cited_ids: list[int] = field(default_factory=list)
    quotes: list[ParsedQuote] = field(default_factory=list)
    inline_ids: list[int] = field(default_factory=list)
    not_found: bool = False
    had_sections: bool = False
    warnings: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "raw": self.raw,
            "answer": self.answer,
            "cited_ids": list(self.cited_ids),
            "quotes": [quote.as_dict() for quote in self.quotes],
            "inline_ids": list(self.inline_ids),
            "not_found": self.not_found,
            "had_sections": self.had_sections,
            "warnings": list(self.warnings),
        }


@dataclass(frozen=True)
class VerificationIssue:
    code: str
    message: str
    source_index: int | None = None
    quote: str = ""

    def as_dict(self) -> dict:
        return {
            "code": self.code,
            "message": self.message,
            "source_index": self.source_index,
            "quote": self.quote,
        }


@dataclass
class VerificationReport:
    ok: bool
    issues: list[VerificationIssue]
    parsed: ParsedAnswer
    verified_quotes: list[dict] = field(default_factory=list)
    citation_ids: list[int] = field(default_factory=list)
    uncited_claims: list[str] = field(default_factory=list)

    def issue_codes(self) -> list[str]:
        return [issue.code for issue in self.issues]

    def feedback_lines(self) -> list[str]:
        return [issue.message for issue in self.issues]

    def as_dict(self) -> dict:
        return {
            "ok": self.ok,
            "issues": [issue.as_dict() for issue in self.issues],
            "verified_quotes": list(self.verified_quotes),
            "citation_ids": list(self.citation_ids),
            "uncited_claims": list(self.uncited_claims),
            "parsed": self.parsed.as_dict(),
        }


def _canonical_label(label: str) -> str | None:
    lowered = unicodedata.normalize("NFKC", label).casefold().strip()
    lowered = re.sub(r"\s+", " ", lowered)
    for key, aliases in _SECTION_ALIASES.items():
        if any(lowered == alias or (key == "quotes" and lowered.startswith("نقل")) for alias in aliases):
            return key
    return None


def _strip_quote(text: str) -> str:
    value = unicodedata.normalize("NFKC", str(text or "")).strip()
    value = re.sub(r"\[\s*[Ss]\d{1,3}\s*\]", "", value).strip()
    value = value.strip(_QUOTE_CHARS + " \t")
    value = value.rstrip(_TERMINAL_PUNCTUATION + " ")
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def _unique(values: list[int]) -> list[int]:
    seen: set[int] = set()
    result: list[int] = []
    for value in values:
        number = int(value)
        if number not in seen:
            seen.add(number)
            result.append(number)
    return result


def parse_answer(raw: str) -> ParsedAnswer:
    """Parse the structured answer format tolerantly."""

    text = str(raw or "").replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"^\s*```[A-Za-z0-9_-]*\s*\n", "", text)
    text = re.sub(r"\n\s*```\s*$", "", text)
    lines = text.split("\n")
    sections: list[tuple[str, int, str]] = []
    for index, line in enumerate(lines):
        match = _SECTION_RE.match(line)
        if not match:
            continue
        label = _canonical_label(match.group("label"))
        if label is None:
            continue
        sections.append((label, index, match.group("rest").strip()))

    parsed = ParsedAnswer(raw=text, answer="", had_sections=bool(sections))
    answer_parts: list[str] = []
    source_parts: list[str] = []
    quote_parts: list[str] = []

    if sections:
        first_index = sections[0][1]
        if sections[0][0] != "answer":
            answer_parts.extend(lines[:first_index])
        for position, (label, line_index, rest) in enumerate(sections):
            end = sections[position + 1][1] if position + 1 < len(sections) else len(lines)
            body = ([rest] if rest else []) + lines[line_index + 1 : end]
            if label == "answer":
                answer_parts.extend(body)
            elif label == "sources":
                source_parts.extend(body)
            else:
                quote_parts.extend(body)
    else:
        answer_parts = lines
        parsed.warnings.append("missing_section_labels")

    answer = "\n".join(answer_parts).strip()
    answer = re.sub(r"^\s*(?:\*\*)?\s*answer\s*(?:\*\*)?\s*[:：]\s*", "", answer, flags=re.IGNORECASE)
    parsed.answer = answer.strip()

    source_text = "\n".join(source_parts)
    source_ids = [int(match) for match in INLINE_CITATION_RE.findall(source_text)]
    inline_ids = [int(match) for match in INLINE_CITATION_RE.findall(parsed.answer)]

    quotes: list[ParsedQuote] = []
    current_source: int | None = None
    for line in quote_parts:
        stripped = line.strip()
        if not stripped:
            continue
        match = _QUOTE_LINE_RE.match(stripped)
        if match:
            identifier = match.group(1) or match.group(2)
            current_source = int(identifier)
            value = _strip_quote(match.group("quote"))
            if value:
                quotes.append(ParsedQuote(current_source, value))
            continue
        value = _strip_quote(stripped)
        if value and current_source is not None:
            # Continuation of a multi-line quotation.
            previous = quotes[-1] if quotes and quotes[-1].source_index == current_source else None
            if previous is not None:
                quotes[-1] = ParsedQuote(
                    current_source, f"{previous.quote} {value}".strip()
                )
            else:
                quotes.append(ParsedQuote(current_source, value))
        elif value:
            parsed.warnings.append("quote_without_source")

    if not quotes:
        # Some models quote inside the answer despite omitting QUOTES.  Accept a
        # quotation only when an inline citation is adjacent to it.
        for match in _INLINE_QUOTE_RE.finditer(parsed.answer):
            before = parsed.answer[max(0, match.start() - 80) : match.start()]
            after = parsed.answer[match.end() : match.end() + 80]
            identifiers = INLINE_CITATION_RE.findall(after) or INLINE_CITATION_RE.findall(before)
            if not identifiers:
                continue
            value = _strip_quote(match.group(1))
            if value:
                quotes.append(ParsedQuote(int(identifiers[-1]), value))

    parsed.cited_ids = _unique(source_ids + inline_ids + [quote.source_index for quote in quotes])
    parsed.inline_ids = _unique(inline_ids)
    parsed.quotes = quotes[:MAX_QUOTES]
    normalized_answer = unicodedata.normalize("NFKC", parsed.answer).strip().upper()
    parsed.not_found = normalized_answer in {"NOT_FOUND", "NOT FOUND", "NOTFOUND"} or normalized_answer.startswith(
        "NOT_FOUND"
    )
    if not parsed.answer and not parsed.not_found:
        parsed.warnings.append("empty_answer")
    return parsed


def normalize_quote(text: str) -> str:
    """Loose normalization used for quote-in-evidence checks."""

    value = _strip_quote(text)
    return normalize_search_text(value, strict=False)


def _quote_in_source(quote: str, source_text: str) -> bool:
    normalized_quote = normalize_quote(quote)
    if not normalized_quote:
        return False
    normalized_source = normalize_search_text(source_text or "", strict=False)
    return normalized_quote in normalized_source


def _content_sentences(answer: str) -> list[str]:
    sentences = []
    for part in _SENTENCE_SPLIT_RE.split(answer or ""):
        sentence = part.strip()
        if len(sentence) < 20:
            continue
        if INLINE_CITATION_RE.search(sentence):
            continue
        sentences.append(sentence)
    return sentences


def _setting_int(name: str, default: int) -> int:
    try:
        return int(getattr(settings, name, default))
    except (TypeError, ValueError):
        return default


def _setting_bool(name: str, default: bool) -> bool:
    value = getattr(settings, name, default)
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def verify_answer(
    raw: str,
    bundle: ContextBundle,
    *,
    require_sentence_citations: bool | None = None,
    quote_min_chars: int | None = None,
) -> VerificationReport:
    """Verify a generated answer against the exact packed evidence."""

    parsed = parse_answer(raw)
    issues: list[VerificationIssue] = []
    verified_quotes: list[dict] = []
    valid_ids = {source.index for source in bundle.sources}

    if parsed.not_found:
        issues.append(
            VerificationIssue(
                "not_found",
                "The model reported that the evidence does not contain the answer.",
            )
        )
        return VerificationReport(False, issues, parsed)

    if not parsed.answer:
        issues.append(
            VerificationIssue("unparseable_answer", "The answer text is empty.")
        )
    if not parsed.cited_ids:
        issues.append(
            VerificationIssue(
                "no_citations",
                "No [S#] citation was provided for the answer.",
            )
        )
    for identifier in parsed.cited_ids:
        if identifier not in valid_ids:
            issues.append(
                VerificationIssue(
                    "unknown_citation",
                    f"Citation [S{identifier}] does not exist in the evidence.",
                    source_index=identifier,
                )
            )

    if not parsed.quotes:
        issues.append(
            VerificationIssue(
                "no_quotes",
                "No verbatim quotation from the evidence was provided.",
            )
        )

    minimum = max(
        4,
        int(
            quote_min_chars
            if quote_min_chars is not None
            else _setting_int("QA_QUOTE_MIN_CHARS", DEFAULT_QUOTE_MIN_CHARS)
        ),
    )
    verified_by_source: dict[int, str] = {}
    for quote in parsed.quotes:
        if quote.source_index not in valid_ids:
            issues.append(
                VerificationIssue(
                    "unknown_quote_source",
                    f"Quotation refers to [S{quote.source_index}], which is not in the evidence.",
                    source_index=quote.source_index,
                    quote=quote.quote,
                )
            )
            continue
        if len(normalize_quote(quote.quote)) < minimum:
            issues.append(
                VerificationIssue(
                    "quote_too_short",
                    f"Quotation for [S{quote.source_index}] is too short to verify.",
                    source_index=quote.source_index,
                    quote=quote.quote,
                )
            )
            continue
        source = bundle.source(quote.source_index)
        if source is None:
            continue
        if _quote_in_source(quote.quote, source.text):
            verified_by_source[quote.source_index] = quote.quote
            verified_quotes.append(
                {
                    "source_index": source.index,
                    "label": source.label(),
                    "quote": quote.quote,
                    "document_id": source.document_id,
                    "filename": source.filename,
                    "page_start": source.page_start,
                    "page_end": source.page_end,
                    "section_path": source.section_path,
                }
            )
            continue
        other = next(
            (
                candidate
                for candidate in bundle.sources
                if candidate.index != source.index
                and _quote_in_source(quote.quote, candidate.text)
            ),
            None,
        )
        if other is not None:
            issues.append(
                VerificationIssue(
                    "quote_source_mismatch",
                    f"The quotation attributed to [S{source.index}] appears in "
                    f"[S{other.index}], not in the cited source.",
                    source_index=source.index,
                    quote=quote.quote,
                )
            )
        else:
            issues.append(
                VerificationIssue(
                    "quote_not_in_source",
                    f"The quotation attributed to [S{source.index}] does not occur "
                    "verbatim in the evidence.",
                    source_index=source.index,
                    quote=quote.quote,
                )
            )

    for identifier in parsed.cited_ids:
        if identifier in valid_ids and identifier not in verified_by_source:
            issues.append(
                VerificationIssue(
                    "citation_without_quote",
                    f"Citation [S{identifier}] is not backed by a verified quotation.",
                    source_index=identifier,
                )
            )

    if not parsed.inline_ids and parsed.answer:
        issues.append(
            VerificationIssue(
                "answer_missing_inline_citations",
                "The answer text has no inline [S#] citation.",
            )
        )

    require_sentences = (
        _setting_bool("QA_REQUIRE_SENTENCE_CITATIONS", False)
        if require_sentence_citations is None
        else bool(require_sentence_citations)
    )
    uncited_claims = _content_sentences(parsed.answer) if require_sentences else []
    if uncited_claims:
        issues.append(
            VerificationIssue(
                "uncited_claim",
                f"{len(uncited_claims)} factual sentence(s) have no inline citation.",
            )
        )

    # Small local models often emit valid SOURCES/QUOTES sections but forget to
    # repeat the [S#] marker inside the ANSWER text.  When that placement is
    # the *only* problem and every cited source is backed by a verbatim quote,
    # attach the verified citation instead of discarding an otherwise grounded
    # answer.  Any other issue (unknown citation, bad quote, uncited claim...)
    # still fails verification.
    if (
        parsed.answer
        and verified_by_source
        and issues
        and all(issue.code == "answer_missing_inline_citations" for issue in issues)
    ):
        markers = "".join(f"[S{index}]" for index in sorted(verified_by_source))
        parsed.answer = f"{parsed.answer.rstrip()} {markers}".strip()
        parsed.inline_ids = _unique(sorted(verified_by_source))
        parsed.warnings.append("inline_citation_completed")
        issues = []

    # Stable order makes feedback deterministic for tests and logs.
    issues.sort(key=lambda issue: (issue.code, issue.source_index or 0, issue.quote))
    return VerificationReport(
        ok=not issues,
        issues=issues,
        parsed=parsed,
        verified_quotes=verified_quotes,
        citation_ids=[identifier for identifier in parsed.cited_ids if identifier in valid_ids],
        uncited_claims=uncited_claims,
    )


__all__ = [
    "INLINE_CITATION_RE",
    "MAX_QUOTES",
    "ParsedAnswer",
    "ParsedQuote",
    "VerificationIssue",
    "VerificationReport",
    "normalize_quote",
    "parse_answer",
    "verify_answer",
]
