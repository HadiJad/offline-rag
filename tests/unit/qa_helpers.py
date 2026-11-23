"""Shared builders for grounded-QA tests.

No model weights, network or real index are needed: tests inject a scripted
``LLMBackend`` and retrieval responses shaped exactly like
:class:`apps.retrieval.search.SearchResponse`.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field

from apps.llm.base import (
    CancellationToken,
    ChatMessage,
    GenerationOptions,
    LLMBackend,
)
from apps.retrieval.search import (
    Citation,
    RetrievalFilters,
    SearchHit,
    SearchResponse,
)


class CharTokenBackend(LLMBackend):
    """Deterministic backend where one character equals one token."""

    def __init__(self, context_size: int = 4096, name: str = "char-token") -> None:
        self._context_size = int(context_size)
        self._name = name

    @property
    def model_name(self) -> str:
        return self._name

    @property
    def context_size(self) -> int:
        return self._context_size

    def count_tokens(self, text: str) -> int:
        return len(str(text or ""))

    def generate(
        self,
        messages: Sequence[ChatMessage | dict],
        *,
        options: GenerationOptions | None = None,
        cancellation: CancellationToken | None = None,
    ) -> Iterator[str]:
        yield "unused"


class FakeLLM(LLMBackend):
    """Scripted streaming backend with optional failure/cancellation hooks."""

    def __init__(
        self,
        responses: Sequence[str] | None = None,
        *,
        context_size: int = 4096,
        name: str = "fake-llm",
        error: Exception | None = None,
        chunks: int = 2,
        on_delta=None,
    ) -> None:
        self.responses = list(responses or [])
        self._context_size = int(context_size)
        self._name = name
        self.error = error
        self.chunks = max(1, int(chunks))
        self.on_delta = on_delta
        self.calls: list[dict] = []

    @property
    def model_name(self) -> str:
        return self._name

    @property
    def context_size(self) -> int:
        return self._context_size

    def count_tokens(self, text: str) -> int:
        # A realistic small ratio keeps long prompt tests fast.
        return max(1, len(str(text or "")) // 3)

    def generate(
        self,
        messages: Sequence[ChatMessage | dict],
        *,
        options: GenerationOptions | None = None,
        cancellation: CancellationToken | None = None,
    ) -> Iterator[str]:
        self.calls.append(
            {
                "messages": list(messages),
                "options": options,
                "cancellation": cancellation,
            }
        )
        if self.error is not None:
            raise self.error
        if not self.responses:
            raise AssertionError("FakeLLM has no scripted response left")
        text = self.responses.pop(0)
        size = max(1, len(text) // self.chunks)
        for index in range(0, len(text), size):
            if cancellation is not None and cancellation.is_cancelled:
                return
            piece = text[index : index + size]
            if self.on_delta is not None:
                self.on_delta(piece)
            yield piece


@dataclass
class FakeRetriever:
    """Return fixed responses in order and record every call."""

    response: SearchResponse | None = None
    responses: list[SearchResponse] = field(default_factory=list)
    error: Exception | None = None
    calls: list[dict] = field(default_factory=list)

    def __call__(
        self,
        query: str,
        *,
        filters: RetrievalFilters | None = None,
        top_k: int | None = None,
        **kwargs,
    ) -> SearchResponse | None:
        self.calls.append(
            {"query": query, "filters": filters, "top_k": top_k, "kwargs": kwargs}
        )
        if self.error is not None:
            raise self.error
        if self.responses:
            return self.responses.pop(0)
        return self.response


def make_citation(
    *,
    document_id: int = 1,
    filename: str = "sample.pdf",
    chunk_id: int = 1,
    ordinal: int = 0,
    page: int | None = 3,
    section: str = "Introduction",
    quote: str = "",
) -> Citation:
    return Citation(
        document_id=document_id,
        filename=filename,
        chunk_id=chunk_id,
        ordinal=ordinal,
        page_start=page,
        page_end=page,
        section_path=section,
        quote=quote,
        source_start=0,
        source_end=len(quote),
    )


def make_hit(
    text: str,
    *,
    chunk_id: int = 1,
    document_id: int = 1,
    title: str = "sample.pdf",
    page: int | None = 3,
    section: str = "Introduction",
    context: str | None = None,
    metadata: dict | None = None,
    chunk_type: str = "text",
    language: str = "en",
    score: float = 0.9,
) -> SearchHit:
    context_text = text if context is None else context
    return SearchHit(
        chunk_id=chunk_id,
        document_id=document_id,
        document_title=title,
        rank=1,
        text=text,
        context=context_text,
        context_chunk_ids=(),
        context_tokens=len(context_text.split()),
        context_truncated=False,
        citation=make_citation(
            document_id=document_id,
            filename=title,
            chunk_id=chunk_id,
            page=page,
            section=section,
            quote=text,
        ),
        score=score,
        rrf_score=0.1,
        dense_score=0.8,
        lexical_score=0.7,
        lexical_bm25=2.0,
        rerank_score=0.9,
        coverage=0.8,
        phrase_match=True,
        language=language,
        chunk_type=chunk_type,
        ordinal=0,
        page_start=page,
        page_end=page,
        section_path=section,
        token_count=len(text.split()),
        metadata=dict(metadata or {}),
    )


def make_response(
    hits: Sequence[SearchHit] | None = None,
    *,
    query: str = "question",
    sufficient: bool = True,
    confidence: float = 0.82,
    reason: str = "",
    warnings: Sequence[str] | None = None,
    filters: RetrievalFilters | None = None,
) -> SearchResponse:
    hit_list = list(hits or [])
    return SearchResponse(
        query=query,
        normalized_query=query,
        hits=hit_list,
        evidence_sufficient=bool(sufficient and hit_list),
        confidence=float(confidence),
        confidence_label="high" if confidence >= 0.7 else "low",
        refusal_reason=reason,
        mode="hybrid",
        warnings=list(warnings or []),
        stats={"candidates": len(hit_list)},
        filters=filters or RetrievalFilters(),
    )


def grounded_answer(
    *,
    answer: str = "Paris is the capital of France [S1].",
    quote: str = "The capital of France is Paris.",
    source: int = 1,
) -> str:
    return (
        "ANSWER:\n"
        f"{answer}\n"
        "SOURCES: "
        f"[S{source}]\n"
        "QUOTES:\n"
        f'[S{source}] "{quote}"'
    )
