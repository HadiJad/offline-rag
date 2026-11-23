"""Pack retrieval hits into a bounded, citation-labelled evidence block.

The LLM context window is shared by the system prompt, the evidence, the
conversation window and the answer.  This module reserves the answer budget,
never exceeds the backend's context size, truncates only at a word boundary and
records every dropped or truncated source.  It never silently omits the top hit.

The rendered evidence uses stable ``[S1]`` … labels.  Those labels are the only
citation identifiers accepted from the model; document ids and paths are never
placed in the prompt as citable handles.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from django.conf import settings

from apps.llm.base import DEFAULT_MAX_TOKENS, LLMBackend
from apps.retrieval.search import SearchHit, SearchResponse

DEFAULT_SAFETY_TOKENS = 128
DEFAULT_MAX_SOURCES = 6
MIN_SOURCE_TOKENS = 24


class ContextBudgetError(ValueError):
    """No evidence fits after reserving space for the answer."""


@dataclass(frozen=True)
class ContextSource:
    index: int
    chunk_id: int
    document_id: int
    filename: str
    page_start: int | None
    page_end: int | None
    section_path: str
    text: str
    quote: str
    tokens: int
    truncated: bool
    context_chunk_ids: tuple[int, ...] = ()

    def label(self) -> str:
        return f"S{self.index}"

    def citation(self) -> dict:
        return {
            "source_index": self.index,
            "label": self.label(),
            "document_id": self.document_id,
            "filename": self.filename,
            "chunk_id": self.chunk_id,
            "page_start": self.page_start,
            "page_end": self.page_end,
            "section_path": self.section_path,
            "quote": self.quote,
        }

    def as_dict(self) -> dict:
        data = self.citation()
        data.update(
            {
                "text": self.text,
                "tokens": self.tokens,
                "truncated": self.truncated,
                "context_chunk_ids": list(self.context_chunk_ids),
            }
        )
        return data


@dataclass
class ContextBundle:
    query: str
    sources: list[ContextSource]
    evidence: str
    tokens: int
    budget_tokens: int
    output_tokens: int
    truncated: bool
    dropped: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def source(self, index: int) -> ContextSource | None:
        for source in self.sources:
            if source.index == int(index):
                return source
        return None

    @property
    def source_count(self) -> int:
        return len(self.sources)

    def as_dict(self) -> dict:
        return {
            "query": self.query,
            "sources": [source.as_dict() for source in self.sources],
            "tokens": self.tokens,
            "budget_tokens": self.budget_tokens,
            "output_tokens": self.output_tokens,
            "truncated": self.truncated,
            "dropped": list(self.dropped),
            "warnings": list(self.warnings),
        }

    def citations(self) -> list[dict]:
        return [source.citation() for source in self.sources]


def _setting_int(name: str, default: int) -> int:
    try:
        return int(getattr(settings, name, default))
    except (TypeError, ValueError):
        return default


def truncate_text_to_tokens(
    text: str, backend: LLMBackend, max_tokens: int
) -> tuple[str, bool]:
    """Return the longest word-boundary prefix within ``max_tokens``."""

    value = str(text or "")
    limit = max(1, int(max_tokens))
    if not value:
        return "", False
    if backend.count_tokens(value) <= limit:
        return value, False
    low, high = 1, len(value)
    best = 1
    while low <= high:
        middle = (low + high) // 2
        if backend.count_tokens(value[:middle]) <= limit:
            best = middle
            low = middle + 1
        else:
            high = middle - 1
    cut = value[:best]
    boundary = max(cut.rfind(" "), cut.rfind("\n"), cut.rfind("،"), cut.rfind("."))
    if boundary >= max(1, best // 2):
        cut = cut[:boundary]
    cut = cut.rstrip()
    if not cut:
        cut = value[:best]
    return f"{cut} …", True


def _block_header(source: SearchHit, index: int) -> str:
    pages = ""
    if source.page_start is not None:
        if source.page_end is not None and source.page_end != source.page_start:
            pages = f" pages={source.page_start}-{source.page_end}"
        else:
            pages = f" page={source.page_start}"
    section = f' section="{source.section_path}"' if source.section_path else ""
    return f'[S{index}] file="{source.document_title}"{pages}{section}'


def _normalized_block(text: str) -> str:
    return " ".join(str(text or "").split()).casefold()


def build_context(
    response: SearchResponse,
    backend: LLMBackend,
    *,
    output_tokens: int | None = None,
    max_tokens: int | None = None,
    safety_tokens: int | None = None,
    max_sources: int | None = None,
) -> ContextBundle:
    """Render citation-labelled evidence that fits the model context window."""

    context_size = max(1, int(backend.context_size))
    reserved_output = max(
        1,
        int(
            output_tokens
            if output_tokens is not None
            else _setting_int("LLM_MAX_TOKENS", DEFAULT_MAX_TOKENS)
        ),
    )
    safety = max(
        0,
        int(
            safety_tokens
            if safety_tokens is not None
            else _setting_int("QA_CONTEXT_SAFETY_TOKENS", DEFAULT_SAFETY_TOKENS)
        ),
    )
    budget = context_size - reserved_output - safety
    explicit_cap = int(
        max_tokens if max_tokens is not None else _setting_int("QA_CONTEXT_MAX_TOKENS", 0)
    )
    if explicit_cap > 0:
        budget = min(budget, explicit_cap)
    if budget < MIN_SOURCE_TOKENS:
        raise ContextBudgetError(
            "The model context window is too small for any evidence after reserving "
            f"{reserved_output} answer tokens and {safety} safety tokens "
            f"(context={context_size}). Raise LLM_CONTEXT_SIZE or lower LLM_MAX_TOKENS."
        )

    limit = max(
        1,
        int(
            max_sources
            if max_sources is not None
            else _setting_int("QA_MAX_CONTEXT_SOURCES", DEFAULT_MAX_SOURCES)
        ),
    )
    sources: list[ContextSource] = []
    blocks: list[str] = []
    used = 0
    truncated_any = False
    dropped: list[dict] = []
    warnings: list[str] = []
    seen_text: list[str] = []
    index = 0

    for hit in response.hits:
        if len(sources) >= limit:
            dropped.append(
                {
                    "chunk_id": hit.chunk_id,
                    "reason": "max_sources",
                    "document_id": hit.document_id,
                }
            )
            continue
        candidate = str(hit.context or hit.text or "").strip()
        if not candidate:
            dropped.append(
                {"chunk_id": hit.chunk_id, "reason": "empty", "document_id": hit.document_id}
            )
            continue
        normalized = _normalized_block(candidate)
        if any(
            normalized in previous or previous in normalized
            for previous in seen_text
            if previous
        ):
            dropped.append(
                {
                    "chunk_id": hit.chunk_id,
                    "reason": "duplicate_context",
                    "document_id": hit.document_id,
                }
            )
            continue

        index += 1
        header = _block_header(hit, index)
        header_tokens = backend.count_tokens(header) + 2
        available = budget - used - header_tokens
        if available < MIN_SOURCE_TOKENS:
            index -= 1
            dropped.append(
                {
                    "chunk_id": hit.chunk_id,
                    "reason": "token_budget",
                    "document_id": hit.document_id,
                }
            )
            if not sources:
                continue
            break
        text, truncated = truncate_text_to_tokens(candidate, backend, available)
        if not text.strip():
            index -= 1
            dropped.append(
                {
                    "chunk_id": hit.chunk_id,
                    "reason": "token_budget",
                    "document_id": hit.document_id,
                }
            )
            continue
        tokens = backend.count_tokens(text) + header_tokens
        block = f"{header}\n{text.strip()}\n"
        used += tokens
        if used > budget:
            # count_tokens is deterministic, so this only guards backend
            # implementations whose estimation is not monotonic.
            index -= 1
            used -= tokens
            dropped.append(
                {
                    "chunk_id": hit.chunk_id,
                    "reason": "token_budget",
                    "document_id": hit.document_id,
                }
            )
            continue
        truncated_any = truncated_any or truncated
        if truncated:
            warnings.append(f"source_truncated: S{index}")
        sources.append(
            ContextSource(
                index=index,
                chunk_id=hit.chunk_id,
                document_id=hit.document_id,
                filename=hit.document_title,
                page_start=hit.page_start,
                page_end=hit.page_end,
                section_path=hit.section_path,
                text=text.strip(),
                quote=hit.citation.quote,
                tokens=tokens,
                truncated=truncated,
                context_chunk_ids=tuple(hit.context_chunk_ids),
            )
        )
        blocks.append(block)
        seen_text.append(normalized)

    if not sources:
        raise ContextBudgetError(
            "No retrieval hit fits the model context window while reserving "
            f"{reserved_output} tokens for the answer."
        )

    return ContextBundle(
        query=response.query,
        sources=sources,
        evidence="\n".join(blocks).strip(),
        tokens=used,
        budget_tokens=budget,
        output_tokens=reserved_output,
        truncated=truncated_any,
        dropped=dropped,
        warnings=warnings,
    )


__all__ = [
    "ContextBudgetError",
    "ContextBundle",
    "ContextSource",
    "build_context",
    "truncate_text_to_tokens",
]
