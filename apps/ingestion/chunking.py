"""Structure-aware, token-aware chunking with parent/child sections.

Extraction produces ordered blocks.  This module turns them into retrieval
units without losing structure:

* headings open sections and are included with the following text;
* tables stay row-aligned (a header row is repeated if a table is split);
* list items are never merged with a neighbouring item's sentence;
* fa/ar/en sentences are split on their own punctuation, never inside quotes;
* exam questions are detected together with their options and answer key, and
  kept in a single chunk so an MCQ can never be retrieved without its options.

Each child chunk is small enough for precise dense retrieval (default target
500 tokens, 12% overlap).  Children are grouped into coarser **parent** chunks
that carry the section context used later for context expansion.  Parent chunks
are marked ``is_parent`` and are not embedded by the retrieval layer.

Token counts use the embedding tokenizer when a local tokenizer directory is
configured and loadable; otherwise a deterministic language-aware estimate is
used.  Both paths are exposed through :class:`TokenCounter` so tests and future
embedding backends can swap them safely.
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from django.conf import settings
from django.db import transaction

from apps.documents.models import Document, DocumentChunk
from apps.ingestion.types import BlockType, ExtractionResult
from apps.nlp.language import detect_language
from apps.nlp.normalize import make_text_forms
from apps.nlp.tokenize import tokenize_words

logger = logging.getLogger(__name__)

CHUNKING_VERSION = "2026-11-21.1"

DEFAULT_TARGET_TOKENS = 500
DEFAULT_MAX_TOKENS = 650
DEFAULT_MIN_TOKENS = 60
DEFAULT_OVERLAP_RATIO = 0.12
DEFAULT_PARENT_TARGET_TOKENS = 1400
DEFAULT_QUESTION_MAX_TOKENS = 1200

_SENTENCE_END = ".!?؟؛۔…"
_OPEN_QUOTES = "\"«“‘"
_CLOSE_QUOTES = "\"»”’"
_ABBREVIATIONS = {
    "dr",
    "mr",
    "mrs",
    "ms",
    "prof",
    "sr",
    "jr",
    "st",
    "vs",
    "etc",
    "e.g",
    "i.e",
    "fig",
    "no",
    "vol",
    "ch",
    "ص",
    "ج",
    "ش",
    "م",
    "ق.م",
}
_SENTENCE_BOUNDARY = re.compile(r"[.!?؟؛۔…]+[\"'”’»)\]]*\s+")

_NUMBER = r"(?:\d{1,4}|[\u06F0-\u06F9]{1,4}|[\u0660-\u0669]{1,4})"
_OPTION_LETTERS = (
    "ABCDabcd"
    "بجدهوزحطیکلمنسصقرفتثخ"
    "أإآابجدهوزحطیکلمنسصقرفتثخ"
)
QUESTION_START_RE = re.compile(
    rf"^\s*(?:"
    rf"[\(\[]\s*{_NUMBER}\s*[\)\]]"
    rf"|{_NUMBER}\s*[\.\)\-–:]"
    rf"|(?:q|question|سؤال|سوال|پرسش)\s*[.:\-]?\s*{_NUMBER}\s*[\.\)\-–:]?"
    rf")\s*"
)
OPTION_MARKER_RE = re.compile(
    rf"^\s*[\(\[]?\s*(?:الف|ألف|[{_OPTION_LETTERS}]|{_NUMBER})\s*[\)\].:\-–]\s*"
)
OPTION_RE = re.compile(OPTION_MARKER_RE.pattern + r"\S")
ANSWER_RE = re.compile(
    r"^\s*(?:پاسخ(?:\s*نامه)?|جواب|کلید|توضیح(?:ات)?|راهنمایی|"
    r"answers?|keys?|explanations?|solutions?)\s*[:：\-–]?\s*",
    re.IGNORECASE,
)
QUESTION_CUE_RE = re.compile(
    r"(?:\?|؟|درست\s*/\s*غلط|صحیح\s*/\s*غلط|صح\s*/\s*خطأ|"
    r"true\s*/\s*false|true\s+or\s+false|fill\s+in\s+the\s+blank|"
    r"complete\s+the|جای\s*خالی|_{2,}|کدام|چرا|چگونه|چه\s|کجا|کی\s|true|false)",
    re.IGNORECASE,
)
_TRUE_FALSE_RE = re.compile(
    r"(?:درست\s*/\s*غلط|صحیح\s*/\s*غلط|صح\s*/\s*خطأ|true\s*/\s*false|"
    r"true\s+or\s+false|درست|غلط|صحیح|true|false)",
    re.IGNORECASE,
)

class TokenCounter(Protocol):
    """Minimal token-counting contract used by the chunker."""

    def count(self, text: str) -> int: ...

    @property
    def name(self) -> str: ...


class HeuristicTokenCounter:
    """Deterministic estimate used when no local tokenizer is available.

    Multilingual sentencepiece tokenizers average roughly one token per 2.6–3.2
    characters for Persian/Arabic and one per 4 characters for English.  Word
    count with a small multiplier is a conservative upper bound that keeps
    chunks safely below model limits without downloading anything.
    """

    name = "heuristic"

    def count(self, text: str) -> int:
        if not text or not text.strip():
            return 0
        words = tokenize_words(text, normalize=False)
        word_estimate = math.ceil(len(words) * 1.35)
        char_estimate = math.ceil(len(text) / 3.0)
        return max(1, word_estimate, char_estimate)


class TransformersTokenCounter:
    """Local Hugging Face tokenizer (loaded only from a configured path)."""

    name = "transformers"

    def __init__(self, tokenizer: Any) -> None:
        self._tokenizer = tokenizer

    def count(self, text: str) -> int:
        if not text or not text.strip():
            return 0
        return len(self._tokenizer.encode(text, add_special_tokens=False))


def load_token_counter(path: str | Path | None = None) -> TokenCounter:
    """Load a local tokenizer if configured; never touch the network."""

    configured = path or getattr(settings, "CHUNK_TOKENIZER_PATH", "")
    if not configured:
        return HeuristicTokenCounter()
    tokenizer_dir = Path(configured)
    if not tokenizer_dir.is_dir():
        logger.info("Tokenizer directory %s is missing; using heuristic counter", tokenizer_dir)
        return HeuristicTokenCounter()
    try:  # pragma: no cover - exercised only with a real local tokenizer
        from transformers import AutoTokenizer

        tokenizer = AutoTokenizer.from_pretrained(
            str(tokenizer_dir), local_files_only=True, trust_remote_code=False
        )
        return TransformersTokenCounter(tokenizer)
    except Exception as exc:  # pragma: no cover - optional dependency
        logger.warning("Could not load local tokenizer %s: %s", tokenizer_dir, exc)
        return HeuristicTokenCounter()


@dataclass(frozen=True)
class ChunkingOptions:
    target_tokens: int = DEFAULT_TARGET_TOKENS
    max_tokens: int = DEFAULT_MAX_TOKENS
    min_tokens: int = DEFAULT_MIN_TOKENS
    overlap_ratio: float = DEFAULT_OVERLAP_RATIO
    parent_target_tokens: int = DEFAULT_PARENT_TARGET_TOKENS
    question_max_tokens: int = DEFAULT_QUESTION_MAX_TOKENS
    include_headings: bool = True
    tokenizer_path: str = ""

    def __post_init__(self) -> None:
        if self.target_tokens < 20:
            raise ValueError("target_tokens must be at least 20")
        if self.max_tokens < self.target_tokens:
            raise ValueError("max_tokens must be >= target_tokens")
        if not 0.0 <= self.overlap_ratio <= 0.45:
            raise ValueError("overlap_ratio must be between 0 and 0.45")
        if self.parent_target_tokens < self.target_tokens:
            raise ValueError("parent_target_tokens must be >= target_tokens")

    @classmethod
    def from_settings(cls) -> ChunkingOptions:
        target = int(getattr(settings, "CHUNK_TARGET_TOKENS", DEFAULT_TARGET_TOKENS))
        overlap = float(getattr(settings, "CHUNK_OVERLAP_RATIO", DEFAULT_OVERLAP_RATIO))
        return cls(
            target_tokens=target,
            max_tokens=int(getattr(settings, "CHUNK_MAX_TOKENS", max(target, DEFAULT_MAX_TOKENS))),
            min_tokens=int(getattr(settings, "CHUNK_MIN_TOKENS", DEFAULT_MIN_TOKENS)),
            overlap_ratio=overlap,
            parent_target_tokens=int(
                getattr(settings, "CHUNK_PARENT_TARGET_TOKENS", DEFAULT_PARENT_TARGET_TOKENS)
            ),
            question_max_tokens=int(
                getattr(settings, "CHUNK_QUESTION_MAX_TOKENS", DEFAULT_QUESTION_MAX_TOKENS)
            ),
            include_headings=bool(getattr(settings, "CHUNK_INCLUDE_HEADINGS", True)),
            tokenizer_path=str(getattr(settings, "CHUNK_TOKENIZER_PATH", "")),
        )


@dataclass
class ChunkDraft:
    text: str
    chunk_type: str = DocumentChunk.ChunkType.TEXT
    page_start: int | None = None
    page_end: int | None = None
    section_path: str = ""
    source_start: int | None = None
    source_end: int | None = None
    language: str = "unknown"
    token_count: int = 0
    ocr: bool = False
    ocr_confidence: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    is_parent: bool = False
    parent_index: int | None = None

    def content_hash(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()


@dataclass
class ParentGroup:
    parent: ChunkDraft
    children: list[ChunkDraft]


@dataclass
class ChunkingResult:
    parents: list[ParentGroup] = field(default_factory=list)
    orphan_children: list[ChunkDraft] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)

    @property
    def children(self) -> list[ChunkDraft]:
        result: list[ChunkDraft] = []
        for group in self.parents:
            result.extend(group.children)
        result.extend(self.orphan_children)
        return result

    @property
    def parent_chunks(self) -> list[ChunkDraft]:
        return [group.parent for group in self.parents]


@dataclass
class _Unit:
    text: str
    block_type: BlockType = BlockType.TEXT
    page_start: int | None = None
    page_end: int | None = None
    section_path: str = ""
    source_start: int | None = None
    source_end: int | None = None
    language: str = ""
    ocr: bool = False
    ocr_confidence: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


def _clean(text: str) -> str:
    return re.sub(r"[ \t]+\n", "\n", str(text or "")).strip()


def _unit_token_count(counter: TokenCounter, text: str) -> int:
    return counter.count(text)


def _page_range(units: list[_Unit]) -> tuple[int | None, int | None]:
    values = [unit.page_start for unit in units if unit.page_start is not None]
    ends = [unit.page_end for unit in units if unit.page_end is not None]
    start = min(values) if values else None
    end = max(ends) if ends else start
    return start, end


def _span(units: list[_Unit]) -> tuple[int | None, int | None]:
    starts = [unit.source_start for unit in units if unit.source_start is not None]
    ends = [unit.source_end for unit in units if unit.source_end is not None]
    return (min(starts) if starts else None, max(ends) if ends else None)


def _split_sentences(text: str) -> list[tuple[int, int]]:
    """Return sentence spans, never splitting inside quotes or decimals."""

    spans: list[tuple[int, int]] = []
    start = 0
    double_open = False
    guillemet_open = False
    for match in _SENTENCE_BOUNDARY.finditer(text):
        boundary = match.start()
        segment = text[start:boundary]
        for char in segment:
            if char == '"':
                double_open = not double_open
            elif char == "«":
                guillemet_open = True
            elif char == "»":
                guillemet_open = False
        if double_open or guillemet_open:
            continue
        punctuation = text[boundary]
        if punctuation == ".":
            before = text[boundary - 1] if boundary > 0 else ""
            after_index = match.end()
            after = text[after_index] if after_index < len(text) else ""
            if before.isdigit() and after.isdigit():
                continue
        previous_word_match = re.search(r"([A-Za-z\u0600-\u06FF\.]+)\s*$", text[:boundary])
        if previous_word_match:
            word = previous_word_match.group(1).lower().strip(".")
            if word in _ABBREVIATIONS:
                continue
        end = match.end()
        # Keep punctuation and closing quotes, but trim the boundary whitespace.
        sentence_end = end
        while sentence_end > start and text[sentence_end - 1].isspace():
            sentence_end -= 1
        if sentence_end > start:
            spans.append((start, sentence_end))
        start = end
    if start < len(text):
        tail = text[start:]
        if tail.strip():
            start_trim = start + (len(tail) - len(tail.lstrip()))
            spans.append((start_trim, len(text)))
    if not spans:
        return [(0, len(text))] if text.strip() else []
    return spans


def _split_table(text: str, *, rows_per_chunk: int) -> list[str]:
    """Split a Markdown table by rows while repeating the header."""

    lines = [line for line in text.splitlines() if line.strip()]
    if len(lines) <= rows_per_chunk + 2:
        return [text]
    header: list[str] = []
    body: list[str] = []
    for index, line in enumerate(lines):
        if index < 2:
            header.append(line)
        else:
            body.append(line)
    if not header:
        return [text]
    chunks: list[str] = []
    for start in range(0, len(body), max(1, rows_per_chunk)):
        chunks.append("\n".join(header + body[start : start + rows_per_chunk]))
    return chunks


def _hard_split(text: str, *, max_tokens: int, counter: TokenCounter) -> list[str]:
    words = text.split()
    if not words:
        return []
    chunks: list[str] = []
    current: list[str] = []
    for word in words:
        candidate = " ".join(current + [word])
        if current and counter.count(candidate) > max_tokens:
            chunks.append(" ".join(current))
            current = [word]
        else:
            current.append(word)
    if current:
        chunks.append(" ".join(current))
    return chunks


def _split_long_unit(
    unit: _Unit, *, target: int, max_tokens: int, counter: TokenCounter
) -> list[_Unit]:
    """Break one oversized block into sentence/row/word-sized units."""

    if unit.block_type == BlockType.TABLE:
        pieces = _split_table(unit.text, rows_per_chunk=40)
        return [
            _Unit(
                text=piece,
                block_type=BlockType.TABLE,
                page_start=unit.page_start,
                page_end=unit.page_end,
                section_path=unit.section_path,
                source_start=unit.source_start,
                source_end=unit.source_end,
                language=unit.language,
                ocr=unit.ocr,
                ocr_confidence=unit.ocr_confidence,
                metadata=dict(unit.metadata),
            )
            for piece in pieces
        ]

    if unit.block_type == BlockType.QUESTION:
        # Never split a question from its options unless it is absurdly large.
        if counter.count(unit.text) <= max(unit.metadata.get("question_max_tokens", 1200), max_tokens):
            return [unit]

    text = unit.text
    spans = _split_sentences(text)
    pieces: list[str] = []
    for start, end in spans:
        sentence = text[start:end].strip()
        if counter.count(sentence) > max_tokens:
            pieces.extend(_hard_split(sentence, max_tokens=max_tokens, counter=counter))
        elif sentence:
            pieces.append(sentence)
    if not pieces:
        return [unit]
    result: list[_Unit] = []
    offset = unit.source_start or 0
    for piece in pieces:
        result.append(
            _Unit(
                text=piece,
                block_type=unit.block_type,
                page_start=unit.page_start,
                page_end=unit.page_end,
                section_path=unit.section_path,
                source_start=offset,
                source_end=offset + len(piece),
                language=unit.language,
                ocr=unit.ocr,
                ocr_confidence=unit.ocr_confidence,
                metadata=dict(unit.metadata),
            )
        )
        offset += len(piece) + 1
    return result


def _line_options(text: str) -> list[dict[str, str]]:
    options: list[dict[str, str]] = []
    first_line = True
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if first_line:
            first_line = False
            # The numbered question line is not one of its own options.
            if QUESTION_START_RE.match(stripped):
                continue
        match = OPTION_MARKER_RE.match(stripped)
        if not match:
            continue
        label = stripped[: match.end()].strip()
        label = re.sub(r"[\)\].:\-–\s]+$", "", label).lstrip("([")
        body = stripped[match.end() :].strip()
        if body:
            options.append({"label": label, "text": body})
    return options


def _option_label(text: str) -> str:
    match = OPTION_MARKER_RE.match(text.strip())
    if not match:
        return ""
    label = text.strip()[: match.end()].strip()
    return re.sub(r"[\)\].:\-–\s]+$", "", label).lstrip("([")


def _looks_like_question(unit: _Unit, following: list[_Unit]) -> bool:
    text = unit.text.strip()
    if not text:
        return False
    starts_numbered = bool(QUESTION_START_RE.match(text))
    cue = bool(QUESTION_CUE_RE.search(text))
    inline_options = len(_line_options(text)) >= 2
    following_labels = [
        _option_label(candidate.text)
        for candidate in following[:6]
        if candidate.block_type != BlockType.HEADING
        and OPTION_RE.match(candidate.text.strip())
    ]
    letter_options = [
        label for label in following_labels if label[:1].isalpha()
    ]
    starts_answer = bool(ANSWER_RE.match(text))
    if unit.block_type == BlockType.QUESTION:
        return True
    if starts_numbered and (cue or inline_options):
        return True
    if (
        starts_numbered
        and len(following_labels) >= 2
        and letter_options
        and not starts_answer
    ):
        return True
    if not starts_numbered and cue and (inline_options or len(following_labels) >= 2):
        return True
    if starts_numbered and _TRUE_FALSE_RE.search(text) and not starts_answer:
        return True
    return False


def _parse_question_group(units: list[_Unit]) -> dict[str, Any]:
    text = "\n".join(unit.text for unit in units)
    options = _line_options(text)
    answer_lines: list[str] = []
    in_answer = False
    for line in text.splitlines():
        if ANSWER_RE.match(line):
            in_answer = True
            answer_lines.append(line.strip())
        elif in_answer and line.strip():
            answer_lines.append(line.strip())
    metadata: dict[str, Any] = {
        "has_options": bool(options),
        "options": options,
        "option_count": len(options),
        "question_number": _question_number(text),
    }
    if answer_lines:
        metadata["answer"] = "\n".join(answer_lines)
        metadata["has_answer"] = True
    if _TRUE_FALSE_RE.search(text):
        metadata["question_format"] = "true_false"
    elif options:
        metadata["question_format"] = "multiple_choice"
    elif re.search(r"(?:جای\s*خالی|_{2,}|\.{3,}|fill\s+in)", text, re.IGNORECASE):
        metadata["question_format"] = "fill_blank"
    else:
        metadata["question_format"] = "descriptive"
    return metadata


def _question_number(text: str) -> str:
    match = re.match(
        rf"^\s*(?:[\(\[]\s*({_NUMBER})|({_NUMBER})|(?:q|question|سؤال|سوال|پرسش)\s*[.:\-]?\s*({_NUMBER}))",
        text,
        re.IGNORECASE,
    )
    if not match:
        return ""
    return next((group for group in match.groups() if group), "")


def _group_units(units: list[_Unit], counter: TokenCounter) -> list[_Unit]:
    """Merge question units with their options and answer lines."""

    grouped: list[_Unit] = []
    index = 0
    while index < len(units):
        unit = units[index]
        if unit.block_type in {BlockType.HEADING, BlockType.TABLE}:
            grouped.append(unit)
            index += 1
            continue
        following = units[index + 1 :]
        if not (
            _looks_like_question(unit, following)
            or unit.block_type == BlockType.QUESTION
        ):
            grouped.append(unit)
            index += 1
            continue

        group = [unit]
        group_tokens = counter.count(unit.text)
        seen_answer = bool(ANSWER_RE.search(unit.text))
        seen_options = len(_line_options(unit.text)) >= 2
        cursor = index + 1
        while cursor < len(units):
            candidate = units[cursor]
            if candidate.block_type in {BlockType.HEADING, BlockType.TABLE}:
                break
            candidate_text = candidate.text.strip()
            candidate_looks_question = _looks_like_question(
                candidate, units[cursor + 1 :]
            )
            candidate_is_option = bool(OPTION_RE.match(candidate_text)) and not (
                QUESTION_START_RE.match(candidate_text)
                and (
                    QUESTION_CUE_RE.search(candidate_text)
                    or len(candidate_text) > 40
                )
            )
            if candidate_looks_question and not candidate_is_option:
                break
            candidate_tokens = counter.count(candidate.text)
            if group_tokens + candidate_tokens > 1400:
                break
            is_option = candidate_is_option
            is_answer = bool(ANSWER_RE.match(candidate_text))
            is_explanation = bool(
                re.match(
                    r"^\s*(?:توضیح|توضیحات|یادداشت|راهنما|note|explanation)",
                    candidate.text.strip(),
                    re.IGNORECASE,
                )
            )
            # Once a question already has options (and usually an answer), a
            # normal paragraph is almost certainly the next section's prose.
            # Short notes or explicitly marked explanations still belong to
            # the question and are kept.
            if (
                seen_options
                and not is_option
                and not is_answer
                and not is_explanation
            ):
                limit = 12 if seen_answer else 80
                if candidate_tokens > limit:
                    break
            group.append(candidate)
            group_tokens += candidate_tokens
            seen_options = seen_options or is_option or len(_line_options(candidate.text)) >= 2
            seen_answer = seen_answer or is_answer
            cursor += 1
            if cursor - index > 14:
                break

        if len(group) == 1 and not _line_options(unit.text) and not ANSWER_RE.search(unit.text):
            # A numbered true/false item still deserves grouping if an answer
            # line follows; otherwise treat it as an ordinary list item.
            if not _TRUE_FALSE_RE.search(unit.text):
                grouped.append(unit)
                index += 1
                continue

        page_start, page_end = _page_range(group)
        source_start, source_end = _span(group)
        metadata = _parse_question_group(group)
        metadata["question_max_tokens"] = 1200
        grouped.append(
            _Unit(
                text="\n".join(item.text for item in group),
                block_type=BlockType.QUESTION,
                page_start=page_start,
                page_end=page_end,
                section_path=group[0].section_path,
                source_start=source_start,
                source_end=source_end,
                language=group[0].language,
                ocr=any(item.ocr for item in group),
                ocr_confidence=_min_confidence(group),
                metadata=metadata,
            )
        )
        index = cursor
    return grouped


def _min_confidence(units: list[_Unit]) -> float | None:
    values = [unit.ocr_confidence for unit in units if unit.ocr_confidence is not None]
    return min(values) if values else None


def _build_units(
    result: ExtractionResult,
    *,
    options: ChunkingOptions,
    counter: TokenCounter,
) -> list[_Unit]:
    units: list[_Unit] = []
    section_stack: list[tuple[int, str]] = []
    cursor = 0
    for block in result.blocks:
        text = _clean(block.text)
        if not text:
            continue
        source_start = block.source_start if block.source_start is not None else cursor
        source_end = block.source_end if block.source_end is not None else source_start + len(text)
        cursor = max(cursor, source_end + 2)
        section_path = block.section_path.strip()
        if block.block_type == BlockType.HEADING:
            level = int(block.metadata.get("level", 1) or 1)
            while section_stack and section_stack[-1][0] >= level:
                section_stack.pop()
            section_stack.append((level, text))
            section_path = " / ".join(item[1] for item in section_stack)
        elif not section_path and section_stack:
            section_path = " / ".join(item[1] for item in section_stack)

        unit = _Unit(
            text=text,
            block_type=block.block_type,
            page_start=block.page_number,
            page_end=block.page_number,
            section_path=section_path,
            source_start=source_start,
            source_end=source_end,
            language=block.language,
            ocr=block.ocr,
            ocr_confidence=block.ocr_confidence,
            metadata=dict(block.metadata),
        )
        if block.block_type == BlockType.LIST and "\n" in text:
            offset = source_start
            for line in text.splitlines():
                stripped = line.strip()
                if not stripped:
                    offset += len(line) + 1
                    continue
                units.append(
                    _Unit(
                        text=stripped,
                        block_type=BlockType.LIST,
                        page_start=block.page_number,
                        page_end=block.page_number,
                        section_path=section_path,
                        source_start=offset,
                        source_end=offset + len(stripped),
                        language=block.language,
                        ocr=block.ocr,
                        ocr_confidence=block.ocr_confidence,
                        metadata=dict(block.metadata),
                    )
                )
                offset += len(line) + 1
            continue
        units.append(unit)

    grouped = _group_units(units, counter)
    expanded: list[_Unit] = []
    for unit in grouped:
        if unit.block_type == BlockType.QUESTION or counter.count(unit.text) <= options.max_tokens:
            expanded.append(unit)
        else:
            expanded.extend(
                _split_long_unit(
                    unit,
                    target=options.target_tokens,
                    max_tokens=options.max_tokens,
                    counter=counter,
                )
            )
    return [unit for unit in expanded if unit.text.strip()]


def _overlap_tail(units: list[_Unit], *, budget: int, counter: TokenCounter) -> list[_Unit]:
    tail: list[_Unit] = []
    total = 0
    for unit in reversed(units):
        if unit.block_type in {BlockType.HEADING, BlockType.QUESTION, BlockType.TABLE}:
            break
        tokens = counter.count(unit.text)
        if tail and total + tokens > budget:
            break
        tail.insert(0, unit)
        total += tokens
        if total >= budget:
            break
    return tail


def _pack(units: list[_Unit], *, options: ChunkingOptions, counter: TokenCounter) -> list[ChunkDraft]:
    chunks: list[ChunkDraft] = []
    current: list[_Unit] = []
    current_tokens = 0
    overlap_budget = max(0, int(options.target_tokens * options.overlap_ratio))

    def emit() -> None:
        nonlocal current, current_tokens
        if not current:
            return
        text = "\n\n".join(unit.text for unit in current)
        page_start, page_end = _page_range(current)
        source_start, source_end = _span(current)
        first = current[0]
        language = first.language
        if not language or language == "unknown":
            language = detect_language(text).code
        chunk_type = first.block_type
        if chunk_type == BlockType.HEADING and len(current) > 1:
            chunk_type = BlockType.TEXT
        if chunk_type in {
            BlockType.LIST,
            BlockType.FOOTNOTE,
            BlockType.CAPTION,
            BlockType.IMAGE_TEXT,
        }:
            chunk_type = BlockType.TEXT
        metadata: dict[str, Any] = {
            "block_types": sorted({unit.block_type.value for unit in current}),
            "unit_count": len(current),
        }
        for unit in current:
            if unit.block_type == BlockType.QUESTION:
                metadata.update(unit.metadata)
                break
        chunks.append(
            ChunkDraft(
                text=text,
                chunk_type=chunk_type.value,
                page_start=page_start,
                page_end=page_end,
                section_path=first.section_path,
                source_start=source_start,
                source_end=source_end,
                language=language or "unknown",
                token_count=counter.count(text),
                ocr=any(unit.ocr for unit in current),
                ocr_confidence=_min_confidence(current),
                metadata=metadata,
            )
        )
        current = []
        current_tokens = 0

    for unit in units:
        tokens = counter.count(unit.text)
        if unit.block_type == BlockType.QUESTION:
            emit()
            current = [unit]
            current_tokens = tokens
            emit()
            continue
        if unit.block_type == BlockType.HEADING and current:
            # A new heading always starts a new chunk; never blend sections.
            emit()
        if current and current_tokens + tokens > options.max_tokens:
            previous = list(current)
            emit()
            if overlap_budget and options.overlap_ratio > 0:
                tail = _overlap_tail(previous, budget=overlap_budget, counter=counter)
                if tail and not (len(tail) == 1 and tail[0].text == unit.text):
                    current = tail
                    current_tokens = sum(counter.count(item.text) for item in tail)
        current.append(unit)
        current_tokens += tokens
    emit()

    # Merge very small trailing chunks when they share a section and fit.
    merged: list[ChunkDraft] = []
    for chunk in chunks:
        if (
            merged
            and chunk.token_count < options.min_tokens
            and merged[-1].chunk_type == chunk.chunk_type
            and merged[-1].section_path == chunk.section_path
            and merged[-1].token_count + chunk.token_count <= options.max_tokens
        ):
            merged[-1].text = f"{merged[-1].text}\n\n{chunk.text}"
            merged[-1].token_count = counter.count(merged[-1].text)
            merged[-1].page_end = chunk.page_end or merged[-1].page_end
            merged[-1].source_end = chunk.source_end or merged[-1].source_end
            merged[-1].ocr = merged[-1].ocr or chunk.ocr
            merged[-1].ocr_confidence = (
                chunk.ocr_confidence
                if merged[-1].ocr_confidence is None
                else merged[-1].ocr_confidence
            )
        else:
            merged.append(chunk)
    return merged


def _dedupe_join(texts: list[str]) -> str:
    """Join child texts, removing an exact overlap prefix from the next child."""

    result = ""
    for text in texts:
        if not result:
            result = text
            continue
        max_check = min(len(result), len(text), 600)
        overlap = 0
        for size in range(max_check, 19, -1):
            if result.endswith(text[:size]):
                overlap = size
                break
        result = f"{result}\n\n{text[overlap:].lstrip()}" if overlap else f"{result}\n\n{text}"
    return result


def _build_parents(
    children: list[ChunkDraft],
    *,
    options: ChunkingOptions,
    counter: TokenCounter,
) -> ChunkingResult:
    groups: list[ParentGroup] = []
    orphans: list[ChunkDraft] = []
    index = 0
    while index < len(children):
        current: list[ChunkDraft] = [children[index]]
        total = children[index].token_count
        cursor = index + 1
        while (
            cursor < len(children)
            and children[cursor].section_path == children[index].section_path
            and total + children[cursor].token_count <= options.parent_target_tokens
        ):
            current.append(children[cursor])
            total += children[cursor].token_count
            cursor += 1
        if len(current) == 1:
            orphans.append(current[0])
        else:
            text = _dedupe_join([child.text for child in current])
            parent = ChunkDraft(
                text=text,
                chunk_type=DocumentChunk.ChunkType.PARENT,
                page_start=min(
                    (child.page_start for child in current if child.page_start is not None),
                    default=None,
                ),
                page_end=max(
                    (child.page_end for child in current if child.page_end is not None),
                    default=None,
                ),
                section_path=current[0].section_path,
                source_start=min(
                    (child.source_start for child in current if child.source_start is not None),
                    default=None,
                ),
                source_end=max(
                    (child.source_end for child in current if child.source_end is not None),
                    default=None,
                ),
                language=current[0].language,
                token_count=counter.count(text),
                ocr=any(child.ocr for child in current),
                ocr_confidence=_min_confidence_drafts(current),
                metadata={"child_count": len(current), "retrieval_eligible": False},
                is_parent=True,
            )
            groups.append(ParentGroup(parent=parent, children=current))
        index = cursor
    return ChunkingResult(parents=groups, orphan_children=orphans)


def _min_confidence_drafts(chunks: list[ChunkDraft]) -> float | None:
    values = [chunk.ocr_confidence for chunk in chunks if chunk.ocr_confidence is not None]
    return min(values) if values else None


def build_chunks(
    result: ExtractionResult,
    *,
    options: ChunkingOptions | None = None,
    counter: TokenCounter | None = None,
) -> ChunkingResult:
    """Turn an extraction result into parent/child chunk drafts."""

    options = options or ChunkingOptions.from_settings()
    counter = counter or load_token_counter(options.tokenizer_path)
    units = _build_units(result, options=options, counter=counter)
    children = _pack(units, options=options, counter=counter)
    for index, child in enumerate(children):
        child.metadata.setdefault("chunk_index", index)
    chunked = _build_parents(children, options=options, counter=counter)
    child_count = len(children)
    question_count = sum(
        1 for child in children if child.chunk_type == DocumentChunk.ChunkType.QUESTION
    )
    total_tokens = sum(child.token_count for child in children)
    chunked.stats = {
        "version": CHUNKING_VERSION,
        "token_counter": counter.name,
        "child_chunks": child_count,
        "parent_chunks": len(chunked.parents),
        "question_chunks": question_count,
        "table_chunks": sum(
            1 for child in children if child.chunk_type == DocumentChunk.ChunkType.TABLE
        ),
        "total_tokens": total_tokens,
        "average_tokens": round(total_tokens / child_count, 1) if child_count else 0.0,
        "max_tokens": max((child.token_count for child in children), default=0),
        "target_tokens": options.target_tokens,
    }
    return chunked


def _make_chunk(document: Document, draft: ChunkDraft, ordinal: int) -> DocumentChunk:
    forms = make_text_forms(draft.text)
    return DocumentChunk(
        document=document,
        ordinal=ordinal,
        text=forms.display,
        normalized_text=forms.search.text,
        strict_text=forms.strict.text,
        language=draft.language if draft.language in {"fa", "ar", "en", "mixed", "unknown"} else "unknown",
        chunk_type=draft.chunk_type,
        page_start=draft.page_start,
        page_end=draft.page_end,
        section_path=draft.section_path[:1024],
        source_start=draft.source_start,
        source_end=draft.source_end,
        content_hash=draft.content_hash(),
        token_count=draft.token_count,
        ocr=draft.ocr,
        ocr_confidence=draft.ocr_confidence,
        metadata=draft.metadata,
        is_parent=draft.is_parent,
    )


def persist_chunks(
    document: Document,
    chunking: ChunkingResult,
    *,
    progress: int | None = None,
) -> Document:
    """Replace all chunks for ``document`` atomically.

    Re-chunking is idempotent: old chunks (and their parent links) are deleted
    inside the same transaction, so a crash cannot leave a half-updated index.
    """

    with transaction.atomic():
        # Retrieval cleanup must see the old chunk ids before the cascade
        # delete; otherwise FTS/FAISS rows could become unreachable orphans.
        try:
            from apps.retrieval.indexing import remove_document_from_indexes

            remove_document_from_indexes(document, strict=False)
        except Exception:  # pragma: no cover - cleanup must not block re-chunking
            logger.exception("Could not clean retrieval indexes for document %s", document.pk)
        DocumentChunk.objects.filter(document=document).delete()
        ordinal = 0
        created = 0
        for group in chunking.parents:
            parent = _make_chunk(document, group.parent, ordinal)
            parent.save()
            ordinal += 1
            created += 1
            for child in group.children:
                row = _make_chunk(document, child, ordinal)
                row.parent = parent
                row.save()
                ordinal += 1
                created += 1
        for child in chunking.orphan_children:
            row = _make_chunk(document, child, ordinal)
            row.save()
            ordinal += 1
            created += 1

        children_count = len(chunking.children)
        document.chunk_count = children_count
        document.status = Document.Status.EXTRACTING
        document.stage = "chunked"
        document.last_error = ""
        document.indexed_at = None
        if progress is not None:
            document.progress = max(0, min(100, progress))
        metadata = dict(document.metadata or {})
        metadata["chunking"] = chunking.stats
        metadata["parent_chunks"] = len(chunking.parents)
        # Old vectors/rows were removed above; do not keep a stale claim that
        # this document is still indexed until index_document runs again.
        metadata.pop("retrieval", None)
        document.metadata = metadata
        update_fields = [
            "chunk_count",
            "status",
            "stage",
            "last_error",
            "metadata",
            "indexed_at",
            "updated_at",
        ]
        if progress is not None:
            update_fields.append("progress")
        document.save(update_fields=update_fields)
    logger.info(
        "Chunked document %s: %s children, %s parents, %s tokens",
        document.pk,
        children_count,
        len(chunking.parents),
        chunking.stats.get("total_tokens"),
    )
    return document


def chunk_document(
    document: Document,
    result: ExtractionResult,
    *,
    options: ChunkingOptions | None = None,
    counter: TokenCounter | None = None,
    progress: int | None = None,
) -> ChunkingResult:
    """Build and persist chunks for one extracted document."""

    chunking = build_chunks(result, options=options, counter=counter)
    if progress is None:
        extraction_progress = 50 if document.ocr_page_count else 25
        progress = min(100, extraction_progress + 5)
    persist_chunks(document, chunking, progress=progress)
    return chunking


__all__ = [
    "CHUNKING_VERSION",
    "ChunkDraft",
    "ChunkingOptions",
    "ChunkingResult",
    "HeuristicTokenCounter",
    "ParentGroup",
    "TokenCounter",
    "TransformersTokenCounter",
    "build_chunks",
    "chunk_document",
    "load_token_counter",
    "persist_chunks",
]
