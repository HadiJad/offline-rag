"""Exam-question handling: question-bank lookup and answer-key extraction.

Question chunks produced by the chunker keep the question, options and answer
key together.  This module finds the closest question in that bank and answers
from the stored key, without asking the language model.  Supported formats:

* multiple choice, including several correct options;
* true/false;
* fill-in-the-blank (the exact expected term);
* descriptive (the stored model answer).

The lookup uses the existing hybrid retriever restricted to question chunks,
then scores question-to-question similarity.  Exact normalized matches win;
fuzzy matches require a configurable threshold and enough query tokens.  A
match without an answer key is reported as ``no_answer_key`` so the pipeline can
fall back to document QA rather than inventing an answer.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from django.conf import settings

from apps.documents.models import DocumentChunk
from apps.nlp.normalize import normalize_search_text
from apps.nlp.tokenize import tokenize_words
from apps.retrieval.search import (
    Citation,
    RetrievalFilters,
    SearchHit,
    SearchResponse,
    search_documents,
)

DEFAULT_MATCH_THRESHOLD = 0.90
DEFAULT_TOP_K = 10
MIN_FUZZY_TOKENS = 2

STATUS_ANSWERED = "answered"
STATUS_NO_MATCH = "no_match"
STATUS_NO_ANSWER_KEY = "no_answer_key"
STATUS_NEEDS_REVIEW = "needs_review"

_QUESTION_PREFIX_RE = re.compile(
    r"^\s*(?:(?:[\(\[]?\s*\d{1,4}\s*[\)\].:\-–]?\s*)|"
    r"(?:q(?:uestion)?|سؤال|سوال|پرسش)\s*[.:\-–]?\s*\d*\s*[.:\-–]?\s*)",
    re.IGNORECASE,
)
_OPTION_RE = re.compile(
    r"^\s*(?:[\(\[]?\s*([A-Za-z0-9\u0621-\u064A\u06F0-\u06F9\u0660-\u0669]{1,3})"
    r"\s*[\)\].:\-–]\s+)(?P<text>.+)$"
)
_ANSWER_RE = re.compile(
    r"^\s*(?:answer(?:\s*key|\s*sheet)?|correct(?:\s+answer)?|key|"
    r"پاسخ|پاسخنامه|جواب|کلید|الإجابة|الجواب)\s*[:：\-–]",
    re.IGNORECASE,
)
_KEY_PREFIX_RE = re.compile(
    r"^\s*(?:answer(?:\s*key|\s*sheet)?|correct(?:\s+answer)?|key|"
    r"پاسخنامه|پاسخ\s*صحیح|پاسخ|جواب|کلید|الإجابة|الجواب)\s*[:：\-–]\s*",
    re.IGNORECASE,
)
_TRUE_FALSE_RE = re.compile(
    r"(?:\btrue\b|\bfalse\b|\bcorrect\b|\bincorrect\b|صحیح|غلط|درست|نادرست|بله|خیر)",
    re.IGNORECASE,
)
_FILL_BLANK_RE = re.compile(
    r"(?:جای\s*خالی|جاى\s*خالى|پر\s*کنید|_{2,}|\.{3,}|fill\s+in)",
    re.IGNORECASE,
)
_TRUE_CUES = frozenset(
    {"true", "correct", "yes", "t", "صحیح", "درست", "بله", "1"}
)
_FALSE_CUES = frozenset(
    {"false", "incorrect", "no", "f", "غلط", "نادرست", "خیر", "0"}
)
_ALL_CUES = frozenset({"all", "all of the above", "همه", "همه موارد", "تمام", "كل"})
_DIGIT_MAP = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


@dataclass(frozen=True)
class ExamOption:
    label: str
    text: str
    selected: bool = False
    evidence: dict | None = None
    note: str = ""

    def as_dict(self) -> dict:
        return {
            "label": self.label,
            "text": self.text,
            "selected": self.selected,
            "evidence": self.evidence,
            "note": self.note,
        }


@dataclass(frozen=True)
class ExamMatch:
    hit: SearchHit
    question_text: str
    score: float
    kind: str
    warnings: tuple[str, ...] = ()

    def as_dict(self) -> dict:
        return {
            "chunk_id": self.hit.chunk_id,
            "document_id": self.hit.document_id,
            "question_text": self.question_text,
            "score": round(self.score, 4),
            "kind": self.kind,
            "warnings": list(self.warnings),
        }


@dataclass
class ExamAnswer:
    status: str
    question: str
    matched_question: str = ""
    format: str = "unknown"
    answer: str = ""
    match_score: float = 0.0
    match_kind: str = ""
    verdict: str | None = None
    options: list[ExamOption] = field(default_factory=list)
    citations: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    chunk_id: int | None = None
    document_id: int | None = None
    metadata: dict = field(default_factory=dict)

    @property
    def answered(self) -> bool:
        return self.status == STATUS_ANSWERED

    @property
    def matched(self) -> bool:
        return bool(self.matched_question)

    def as_dict(self) -> dict:
        return {
            "status": self.status,
            "question": self.question,
            "matched_question": self.matched_question,
            "format": self.format,
            "answer": self.answer,
            "match_score": round(self.match_score, 4),
            "match_kind": self.match_kind,
            "verdict": self.verdict,
            "options": [option.as_dict() for option in self.options],
            "citations": list(self.citations),
            "warnings": list(self.warnings),
            "chunk_id": self.chunk_id,
            "document_id": self.document_id,
            "metadata": self.metadata,
        }


def _setting_float(name: str, default: float) -> float:
    try:
        return float(getattr(settings, name, default))
    except (TypeError, ValueError):
        return default


def _setting_int(name: str, default: int) -> int:
    try:
        return int(getattr(settings, name, default))
    except (TypeError, ValueError):
        return default


def _normalized_question(text: str) -> str:
    value = str(text or "")
    value = _QUESTION_PREFIX_RE.sub("", value, count=1)
    value = normalize_search_text(value, strict=False)
    return re.sub(r"\s+", " ", value).strip()


def _question_body(text: str) -> str:
    """Extract the question stem before options or an answer line."""

    lines: list[str] = []
    for index, raw_line in enumerate(str(text or "").splitlines()):
        line = raw_line.strip()
        if not line:
            if lines:
                lines.append("")
            continue
        if _ANSWER_RE.match(line):
            break
        if index > 0 and _OPTION_RE.match(line):
            break
        if not lines:
            line = _QUESTION_PREFIX_RE.sub("", line, count=1).strip()
        lines.append(line)
    return "\n".join(lines).strip() or str(text or "").strip()


def _option_line(option: dict) -> str:
    label = str(option.get("label", "")).strip()
    text = str(option.get("text", "")).strip()
    return f"{label}) {text}".strip() if label else text


def _parse_options(text: str, metadata: dict) -> list[dict]:
    stored = metadata.get("options")
    if isinstance(stored, list) and stored:
        return [
            {
                "label": str(item.get("label", "")).strip(),
                "text": str(item.get("text", "")).strip(),
            }
            for item in stored
            if isinstance(item, dict) and str(item.get("text", "")).strip()
        ]
    options: list[dict] = []
    for line in str(text or "").splitlines()[1:]:
        match = _OPTION_RE.match(line.strip())
        if not match:
            continue
        options.append({"label": match.group(1).strip(), "text": match.group("text").strip()})
    return options


def _answer_key(metadata: dict, text: str) -> str:
    stored = str(metadata.get("answer", "") or "").strip()
    if stored:
        return stored
    lines: list[str] = []
    collecting = False
    for line in str(text or "").splitlines():
        if _ANSWER_RE.match(line):
            collecting = True
            lines.append(line.strip())
        elif collecting:
            if _OPTION_RE.match(line):
                break
            if line.strip():
                lines.append(line.strip())
    return "\n".join(lines).strip()


def _clean_answer_key(value: str) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    lines = text.splitlines()
    lines[0] = _KEY_PREFIX_RE.sub("", lines[0]).strip()
    return "\n".join(line.strip() for line in lines if line.strip()).strip()


def _question_format(metadata: dict, question_text: str, options: list[dict], key: str) -> str:
    stored = str(metadata.get("question_format", "") or "").strip().lower()
    if stored in {"multiple_choice", "true_false", "fill_blank", "descriptive"}:
        return stored
    if options:
        return "multiple_choice"
    if _TRUE_FALSE_RE.search(question_text):
        return "true_false"
    if _FILL_BLANK_RE.search(question_text):
        return "fill_blank"
    if _TRUE_FALSE_RE.fullmatch(_clean_answer_key(key)):
        return "true_false"
    return "descriptive"


def _similarity(query: str, candidate: str) -> tuple[float, str]:
    query_norm = _normalized_question(query)
    candidate_norm = _normalized_question(candidate)
    if not query_norm or not candidate_norm:
        return 0.0, "none"
    if query_norm == candidate_norm:
        return 1.0, "exact"
    query_tokens = tokenize_words(query_norm, remove_stopwords=True) or tokenize_words(query_norm)
    candidate_tokens = tokenize_words(candidate_norm, remove_stopwords=True) or tokenize_words(candidate_norm)
    query_set = set(query_tokens)
    candidate_set = set(candidate_tokens)
    if not query_set or not candidate_set:
        return 0.0, "none"
    containment = len(query_set & candidate_set) / len(query_set)
    union = query_set | candidate_set
    jaccard = len(query_set & candidate_set) / len(union) if union else 0.0
    ratio = SequenceMatcher(None, query_norm, candidate_norm).ratio()
    score = max(ratio, 0.65 * containment + 0.35 * jaccard)
    return min(1.0, score), "fuzzy"


def find_question(
    question: str,
    *,
    filters: RetrievalFilters | None = None,
    retriever=search_documents,
    top_k: int | None = None,
) -> ExamMatch | None:
    """Find the closest stored exam question, or ``None``."""

    query = str(question or "").strip()
    if not query:
        return None
    base_filters = filters or RetrievalFilters()
    question_filters = RetrievalFilters(
        document_ids=base_filters.document_ids,
        languages=base_filters.languages,
        chunk_types=(DocumentChunk.ChunkType.QUESTION,),
    )
    limit = max(
        1,
        int(top_k if top_k is not None else _setting_int("QA_EXAM_TOP_K", DEFAULT_TOP_K)),
    )
    try:
        response = retriever(
            query,
            filters=question_filters,
            top_k=limit,
            use_rerank=False,
            require_ready=True,
        )
    except Exception:  # noqa: BLE001 - exam lookup must not break chat
        return None
    if not isinstance(response, SearchResponse) or not response.hits:
        return None

    threshold = _setting_float("QA_EXAM_MATCH_THRESHOLD", DEFAULT_MATCH_THRESHOLD)
    best: ExamMatch | None = None
    for hit in response.hits:
        body = _question_body(hit.text)
        score, kind = _similarity(query, body)
        # Users often paste the options with the stem.  Compare against the
        # stem-plus-options form too, but never let the stored answer key make a
        # question look similar.
        options = _parse_options(hit.text, dict(hit.metadata or {}))
        if options:
            with_options = "\n".join(
                [body, *[_option_line(option) for option in options]]
            )
            option_score, option_kind = _similarity(query, with_options)
            if option_score > score:
                score, kind = option_score, option_kind
        query_tokens = tokenize_words(_normalized_question(query), remove_stopwords=True)
        if kind == "fuzzy" and len(query_tokens) < MIN_FUZZY_TOKENS:
            continue
        if score < threshold:
            continue
        if best is None or (score, -hit.chunk_id) > (best.score, -best.hit.chunk_id):
            best = ExamMatch(hit=hit, question_text=body, score=score, kind=kind)
    return best


def _normalized_option_label(label: str) -> str:
    value = unicodedata.normalize("NFKC", str(label or "")).strip().lower()
    value = value.strip("()[]{}.:-– ")
    value = value.translate(_DIGIT_MAP)
    return re.sub(r"\s+", "", value)


def _label_pattern(label: str) -> re.Pattern[str] | None:
    normalized = _normalized_option_label(label)
    if not normalized:
        return None
    escaped = re.escape(normalized)
    # Letters must be standalone; digits must not be part of a larger number.
    if normalized.isdigit():
        pattern = rf"(?<!\d){escaped}(?!\d)"
    else:
        pattern = rf"(?<![\w\u0621-\u064A]){escaped}(?![\w\u0621-\u064A])"
    return re.compile(pattern, re.IGNORECASE)


def _selected_labels(key: str, options: list[dict]) -> tuple[list[str], bool]:
    """Return selected labels and whether the key was explicit."""

    cleaned = _clean_answer_key(key)
    normalized_key = normalize_search_text(cleaned, strict=False)
    if not normalized_key:
        return [], False
    lowered = cleaned.casefold().strip().strip(".")
    if lowered in _ALL_CUES:
        return [str(option.get("label", "")) for option in options if option.get("label")], True
    selected: list[str] = []
    for option in options:
        label = str(option.get("label", "")).strip()
        text = str(option.get("text", "")).strip()
        if not label:
            continue
        pattern = _label_pattern(label)
        label_hit = bool(pattern and pattern.search(cleaned))
        text_hit = bool(text and normalize_search_text(text, strict=False) in normalized_key)
        if label_hit or text_hit:
            selected.append(label)
    explicit = bool(selected)
    return selected, explicit


def _true_false_verdict(key: str) -> str | None:
    normalized = _clean_answer_key(key).casefold().strip(" .!؟?")
    tokens = [token for token in re.split(r"[\s,،;؛]+", normalized) if token]
    for token in tokens:
        token = token.translate(_DIGIT_MAP).strip("()[]{}.:-–")
        if token in _TRUE_CUES:
            return "true"
        if token in _FALSE_CUES:
            return "false"
    if normalized in _TRUE_CUES:
        return "true"
    if normalized in _FALSE_CUES:
        return "false"
    return None


def _base_citation(hit: SearchHit, quote: str | None = None) -> dict:
    citation: Citation = hit.citation
    data = citation.as_dict()
    if quote is not None:
        data["quote"] = quote
    return data


def _dedupe_citations(citations: list[dict]) -> list[dict]:
    seen: set[tuple] = set()
    result: list[dict] = []
    for citation in citations:
        key = (
            citation.get("chunk_id"),
            citation.get("quote"),
            citation.get("document_id"),
        )
        if key in seen:
            continue
        seen.add(key)
        result.append(citation)
    return result


def answer_exam_question(
    question: str,
    *,
    filters: RetrievalFilters | None = None,
    retriever=search_documents,
) -> ExamAnswer:
    """Look up an exam question and answer from its stored key."""

    query = str(question or "").strip()
    if not query:
        return ExamAnswer(status=STATUS_NO_MATCH, question=query)
    match = find_question(query, filters=filters, retriever=retriever)
    if match is None:
        return ExamAnswer(status=STATUS_NO_MATCH, question=query)

    hit = match.hit
    metadata = dict(hit.metadata or {})
    options_raw = _parse_options(hit.text, metadata)
    key_raw = _answer_key(metadata, hit.text)
    key = _clean_answer_key(key_raw)
    question_format = _question_format(metadata, match.question_text, options_raw, key)
    warnings = list(match.warnings)
    citations = [_base_citation(hit)]
    result = ExamAnswer(
        status=STATUS_NO_ANSWER_KEY if not key else STATUS_ANSWERED,
        question=query,
        matched_question=match.question_text,
        format=question_format,
        answer=key,
        match_score=match.score,
        match_kind=match.kind,
        chunk_id=hit.chunk_id,
        document_id=hit.document_id,
        citations=citations,
        warnings=warnings,
        metadata={
            key_name: value
            for key_name, value in metadata.items()
            if key_name in {"question_number", "has_answer", "option_count", "question_format"}
        },
    )
    if not key:
        return result

    if question_format == "multiple_choice":
        selected, explicit = _selected_labels(key, options_raw)
        options: list[ExamOption] = []
        for option in options_raw:
            line = _option_line(option)
            options.append(
                ExamOption(
                    label=str(option.get("label", "")),
                    text=str(option.get("text", "")),
                    selected=str(option.get("label", "")) in selected,
                    evidence=_base_citation(hit, quote=line),
                )
            )
        result.options = options
        if not explicit:
            result.status = STATUS_NEEDS_REVIEW
            result.warnings.append("answer_key_labels_not_recognized")
        result.citations = _dedupe_citations(
            citations + [option.evidence for option in options if option.evidence]
        )
    elif question_format == "true_false":
        verdict = _true_false_verdict(key)
        result.verdict = verdict
        if verdict is None:
            result.status = STATUS_NEEDS_REVIEW
            result.warnings.append("true_false_key_not_recognized")
        else:
            result.answer = verdict
    elif question_format == "fill_blank":
        term = key.splitlines()[0].strip()
        term = re.sub(r"^(?:جای\s*خالی|جاى\s*خالى|پاسخ|جواب|answer)\s*[:：\-–]\s*", "", term, flags=re.IGNORECASE)
        result.answer = term.strip() or key
    else:
        result.answer = key
    return result


__all__ = [
    "DEFAULT_MATCH_THRESHOLD",
    "ExamAnswer",
    "ExamMatch",
    "ExamOption",
    "STATUS_ANSWERED",
    "STATUS_NEEDS_REVIEW",
    "STATUS_NO_ANSWER_KEY",
    "STATUS_NO_MATCH",
    "answer_exam_question",
    "find_question",
]
