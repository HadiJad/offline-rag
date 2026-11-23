"""Hybrid retrieval: dense FAISS + lexical FTS5, fused with weighted RRF.

The public entry point is :func:`search_documents`.  It returns structured hits
with verbatim citation data, expanded parent/neighbour context, explicit degraded
mode warnings and an evidence-sufficiency decision that QA can use to refuse
instead of guessing.

Safety properties:
- only ``READY`` documents and non-parent, retrieval-eligible chunks are returned;
- ``document_ids=None`` means all documents, while an empty sequence means none;
- a missing embedding model/index degrades to lexical retrieval with a warning,
  never to a silent random/hash embedding;
- a reranker failure keeps RRF order and records the fallback.
"""

from __future__ import annotations

import logging
import math
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from django.conf import settings
from django.db.models import Q

from apps.documents.models import Document, DocumentChunk
from apps.nlp.tokenize import is_stopword, tokenize_for_index, tokenize_words
from apps.nlp.variants import QueryVariant, generate_query_variants
from apps.retrieval import fts
from apps.retrieval.embeddings import (
    EmbeddingBackend,
    EmbeddingUnavailableError,
    resolve_embedding_backend,
)
from apps.retrieval.faiss_store import FaissChunkStore, FaissStoreError
from apps.retrieval.indexing import default_faiss_store
from apps.retrieval.rerank import Reranker, RerankerUnavailableError, resolve_reranker

logger = logging.getLogger(__name__)

DEFAULT_TOP_K = 8
DEFAULT_CANDIDATE_K = 20
DEFAULT_RRF_K = 60
DEFAULT_CONFIDENCE_THRESHOLD = 0.35
DEFAULT_MIN_COVERAGE = 0.30
DEFAULT_CONTEXT_TOKENS = 3000
MIN_CONTEXT_PER_HIT = 240


@dataclass(frozen=True)
class RetrievalFilters:
    """Scope constraints. ``None`` means “all”; ``()`` means “none”."""

    document_ids: tuple[int, ...] | None = None
    languages: tuple[str, ...] | None = None
    chunk_types: tuple[str, ...] | None = None


@dataclass(frozen=True)
class Citation:
    document_id: int
    filename: str
    chunk_id: int
    ordinal: int
    page_start: int | None
    page_end: int | None
    section_path: str
    quote: str
    source_start: int | None
    source_end: int | None

    def as_dict(self) -> dict:
        return {
            "document_id": self.document_id,
            "filename": self.filename,
            "chunk_id": self.chunk_id,
            "ordinal": self.ordinal,
            "page_start": self.page_start,
            "page_end": self.page_end,
            "section_path": self.section_path,
            "quote": self.quote,
            "source_start": self.source_start,
            "source_end": self.source_end,
        }


@dataclass
class SearchHit:
    chunk_id: int
    document_id: int
    document_title: str
    rank: int
    text: str
    context: str
    context_chunk_ids: tuple[int, ...]
    context_tokens: int
    context_truncated: bool
    citation: Citation
    score: float
    rrf_score: float
    dense_score: float | None
    lexical_score: float | None
    lexical_bm25: float | None
    rerank_score: float | None
    coverage: float
    phrase_match: bool
    language: str
    chunk_type: str
    ordinal: int
    page_start: int | None
    page_end: int | None
    section_path: str
    token_count: int
    metadata: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "chunk_id": self.chunk_id,
            "document_id": self.document_id,
            "document_title": self.document_title,
            "rank": self.rank,
            "text": self.text,
            "context": self.context,
            "context_chunk_ids": list(self.context_chunk_ids),
            "context_tokens": self.context_tokens,
            "context_truncated": self.context_truncated,
            "citation": self.citation.as_dict(),
            "score": round(self.score, 6),
            "rrf_score": round(self.rrf_score, 8),
            "dense_score": self.dense_score,
            "lexical_score": self.lexical_score,
            "lexical_bm25": self.lexical_bm25,
            "rerank_score": self.rerank_score,
            "coverage": round(self.coverage, 4),
            "phrase_match": self.phrase_match,
            "language": self.language,
            "chunk_type": self.chunk_type,
            "ordinal": self.ordinal,
            "page_start": self.page_start,
            "page_end": self.page_end,
            "section_path": self.section_path,
            "token_count": self.token_count,
            "metadata": self.metadata,
        }


@dataclass
class SearchResponse:
    query: str
    normalized_query: str
    hits: list[SearchHit]
    evidence_sufficient: bool
    confidence: float
    confidence_label: str
    refusal_reason: str
    mode: str
    warnings: list[str]
    stats: dict
    filters: RetrievalFilters
    variants: tuple[str, ...] = ()

    def as_dict(self) -> dict:
        return {
            "query": self.query,
            "normalized_query": self.normalized_query,
            "hits": [hit.as_dict() for hit in self.hits],
            "evidence_sufficient": self.evidence_sufficient,
            "confidence": round(self.confidence, 4),
            "confidence_label": self.confidence_label,
            "refusal_reason": self.refusal_reason,
            "mode": self.mode,
            "warnings": list(self.warnings),
            "stats": self.stats,
            "filters": {
                "document_ids": (
                    list(self.filters.document_ids)
                    if self.filters.document_ids is not None
                    else None
                ),
                "languages": (
                    list(self.filters.languages) if self.filters.languages is not None else None
                ),
                "chunk_types": (
                    list(self.filters.chunk_types)
                    if self.filters.chunk_types is not None
                    else None
                ),
            },
            "variants": list(self.variants),
        }


@dataclass
class _Candidate:
    chunk_id: int
    rrf_score: float = 0.0
    dense_score: float | None = None
    dense_rank: int | None = None
    lexical_score: float | None = None
    lexical_bm25: float | None = None
    lexical_rank: int | None = None


def _setting_int(name: str, default: int) -> int:
    try:
        return int(getattr(settings, name, default))
    except (TypeError, ValueError):
        return default


def _setting_float(name: str, default: float) -> float:
    try:
        return float(getattr(settings, name, default))
    except (TypeError, ValueError):
        return default


def _normalized_filters(filters: RetrievalFilters | None) -> RetrievalFilters:
    if filters is None:
        return RetrievalFilters()

    def _tuple(values: Iterable | None, transform=None):
        if values is None:
            return None
        result = []
        seen = set()
        for value in values:
            normalized = transform(value) if transform else value
            if normalized not in seen:
                seen.add(normalized)
                result.append(normalized)
        return tuple(result)

    document_ids = _tuple(filters.document_ids, int)
    languages = _tuple(filters.languages, lambda value: str(value).lower())
    chunk_types = _tuple(filters.chunk_types, lambda value: str(value).lower())
    return RetrievalFilters(
        document_ids=document_ids,
        languages=languages,
        chunk_types=chunk_types,
    )


def _allowed_chunk_ids(
    filters: RetrievalFilters,
    *,
    require_ready: bool,
) -> list[int]:
    queryset = DocumentChunk.objects.filter(is_parent=False)
    if require_ready:
        queryset = queryset.filter(document__status=Document.Status.READY)
    if filters.document_ids is not None:
        queryset = queryset.filter(document_id__in=filters.document_ids)
    if filters.languages:
        queryset = queryset.filter(language__in=filters.languages)
    if filters.chunk_types:
        queryset = queryset.filter(chunk_type__in=filters.chunk_types)
    return list(queryset.values_list("id", flat=True))


def _lexical_candidates(
    variants: Sequence[QueryVariant],
    *,
    top_k: int,
    document_ids: Sequence[int] | None,
    allowed_ids: set[int],
    rrf_k: int,
    warnings: list[str],
) -> list[_Candidate]:
    aggregate: dict[int, _Candidate] = {}
    try:
        for variant in variants:
            hits = fts.search(
                variant.text,
                top_k=max(top_k * 2, top_k + 5),
                document_ids=document_ids,
            )
            for rank, hit in enumerate(hits, start=1):
                if hit.chunk_id not in allowed_ids:
                    continue
                candidate = aggregate.setdefault(hit.chunk_id, _Candidate(hit.chunk_id))
                candidate.lexical_score = (candidate.lexical_score or 0.0) + (
                    variant.weight / (rrf_k + rank)
                )
                candidate.lexical_bm25 = max(
                    candidate.lexical_bm25 or float("-inf"), hit.score
                )
                candidate.lexical_rank = min(
                    candidate.lexical_rank or rank, rank
                )
    except Exception as exc:  # noqa: BLE001 - lexical damage degrades, not crashes
        logger.exception("Lexical retrieval failed")
        warnings.append(f"lexical_search_failed: {exc}")
        return []
    return sorted(
        aggregate.values(), key=lambda item: item.lexical_score or 0.0, reverse=True
    )[: max(1, top_k)]


def _dense_candidates(
    variants: Sequence[QueryVariant],
    *,
    embedding_backend: EmbeddingBackend | None,
    store: FaissChunkStore,
    top_k: int,
    allowed_ids: list[int],
    min_score: float,
    warnings: list[str],
) -> list[_Candidate]:
    if embedding_backend is None:
        return []
    try:
        if not store.exists():
            warnings.append("dense_index_missing: lexical retrieval only")
            return []
        query_vector = embedding_backend.embed_query(variants[0].text)
        results = store.search(query_vector, top_k, allowed_ids=allowed_ids)
    except (EmbeddingUnavailableError, FaissStoreError) as exc:
        logger.warning("Dense retrieval unavailable: %s", exc)
        warnings.append(f"dense_search_unavailable: {exc}")
        return []
    except Exception as exc:  # noqa: BLE001 - optional ML failures must not crash chat
        logger.exception("Unexpected dense retrieval failure")
        warnings.append(f"dense_search_failed: {exc}")
        return []
    candidates: list[_Candidate] = []
    for rank, (chunk_id, score) in enumerate(results, start=1):
        if score <= min_score:
            continue
        candidates.append(
            _Candidate(
                chunk_id=chunk_id,
                dense_score=score,
                dense_rank=rank,
            )
        )
    return candidates


def _fuse(
    dense: Sequence[_Candidate],
    lexical: Sequence[_Candidate],
    *,
    rrf_k: int,
    dense_weight: float,
    lexical_weight: float,
) -> list[_Candidate]:
    fused: dict[int, _Candidate] = {}
    for rank, candidate in enumerate(dense, start=1):
        item = fused.setdefault(candidate.chunk_id, _Candidate(candidate.chunk_id))
        item.dense_score = candidate.dense_score
        item.dense_rank = rank
        item.rrf_score += dense_weight / (rrf_k + rank)
    for rank, candidate in enumerate(lexical, start=1):
        item = fused.setdefault(candidate.chunk_id, _Candidate(candidate.chunk_id))
        item.lexical_score = candidate.lexical_score
        item.lexical_bm25 = candidate.lexical_bm25
        item.lexical_rank = rank
        item.rrf_score += lexical_weight / (rrf_k + rank)
    return sorted(fused.values(), key=lambda item: item.rrf_score, reverse=True)


def _query_features(
    variants: Sequence[QueryVariant],
) -> tuple[set[str], str]:
    features: set[str] = set()
    for variant in variants:
        tokens = tokenize_for_index(variant.text, include_ngrams=False)
        features.update(token for token in tokens.words if not is_stopword(token))
        features.update(token for token in tokens.stems if not is_stopword(token))
    return features, variants[0].text if variants else ""


def _coverage(
    chunk: DocumentChunk,
    query_features: set[str],
    primary_query: str,
) -> tuple[float, bool]:
    if not query_features:
        return 0.0, False
    tokens = tokenize_for_index(chunk.normalized_text or chunk.text, include_ngrams=False)
    document_features = set(tokens.words) | set(tokens.stems)
    coverage = len(query_features & document_features) / len(query_features)
    normalized = chunk.normalized_text or ""
    phrase = bool(primary_query and normalized and primary_query in normalized)
    return round(min(1.0, coverage), 6), phrase


def _count_tokens(text: str) -> int:
    if not text or not text.strip():
        return 0
    words = tokenize_words(text, normalize=False)
    return max(1, math.ceil(len(words) * 1.35), math.ceil(len(text) / 3.0))


def _neighbor_map(chunks: Sequence[DocumentChunk]) -> dict[tuple[int, int], DocumentChunk]:
    queries = [Q(document_id=chunk.document_id, ordinal=chunk.ordinal - 1) for chunk in chunks]
    queries.extend(Q(document_id=chunk.document_id, ordinal=chunk.ordinal + 1) for chunk in chunks)
    if not queries:
        return {}
    condition = queries[0]
    for query in queries[1:]:
        condition |= query
    neighbors = DocumentChunk.objects.filter(condition, is_parent=False).only(
        "id", "document_id", "ordinal", "text", "is_parent"
    )
    return {(row.document_id, row.ordinal): row for row in neighbors}


def _expand_context(
    hits: Sequence[tuple[_Candidate, DocumentChunk, float, bool]],
    *,
    total_budget: int,
) -> dict[int, tuple[str, tuple[int, ...], int, bool]]:
    if not hits:
        return {}
    chunks = [chunk for _candidate, chunk, _coverage, _phrase in hits]
    neighbors = _neighbor_map(chunks)
    per_hit = max(MIN_CONTEXT_PER_HIT, int(total_budget / max(1, len(hits))))
    result: dict[int, tuple[str, tuple[int, ...], int, bool]] = {}
    for _candidate, chunk, _coverage_value, _phrase in hits:
        parent = chunk.parent
        if parent is not None and parent.text:
            parent_tokens = _count_tokens(parent.text)
            if parent_tokens <= per_hit:
                result[chunk.pk] = (
                    parent.text,
                    (parent.pk, chunk.pk),
                    parent_tokens,
                    False,
                )
                continue
        selected: list[tuple[int, str]] = []
        used = 0
        truncated = False
        candidates: list[tuple[int, str]] = []
        previous = neighbors.get((chunk.document_id, chunk.ordinal - 1))
        following = neighbors.get((chunk.document_id, chunk.ordinal + 1))
        if previous is not None:
            candidates.append((previous.pk, previous.text))
        candidates.append((chunk.pk, chunk.text))
        if following is not None:
            candidates.append((following.pk, following.text))
        for identifier, text in candidates:
            tokens = _count_tokens(text)
            if selected and used + tokens > per_hit:
                truncated = True
                continue
            if not selected and tokens > per_hit:
                # Even the primary chunk is too large for this hit's share: return
                # it verbatim rather than cutting a citation in half.
                selected = [(identifier, text)]
                used = tokens
                truncated = tokens > per_hit
                continue
            selected.append((identifier, text))
            used += tokens
        text = "\n\n".join(item[1] for item in selected)
        result[chunk.pk] = (
            text,
            tuple(item[0] for item in selected),
            used,
            truncated,
        )
    return result


def _confidence_label(confidence: float) -> str:
    if confidence >= 0.70:
        return "high"
    if confidence >= 0.45:
        return "medium"
    return "low"


def _empty_response(
    query: str,
    *,
    filters: RetrievalFilters,
    reason: str,
    warnings: list[str] | None = None,
    mode: str = "none",
    variants: Sequence[str] = (),
    stats: dict | None = None,
) -> SearchResponse:
    return SearchResponse(
        query=query,
        normalized_query=query,
        hits=[],
        evidence_sufficient=False,
        confidence=0.0,
        confidence_label="low",
        refusal_reason=reason,
        mode=mode,
        warnings=list(warnings or []),
        stats=dict(stats or {}),
        filters=filters,
        variants=tuple(variants),
    )


def search_documents(
    query: str,
    *,
    filters: RetrievalFilters | None = None,
    top_k: int | None = None,
    candidate_k: int | None = None,
    embedding_backend: EmbeddingBackend | None = None,
    reranker: Reranker | None = None,
    faiss_store: FaissChunkStore | None = None,
    use_dense: bool = True,
    use_rerank: bool = True,
    require_ready: bool = True,
    max_query_variants: int | None = None,
) -> SearchResponse:
    """Run hybrid retrieval for one query."""

    started = time.perf_counter()
    filters = _normalized_filters(filters)
    raw_query = str(query or "").strip()
    warnings: list[str] = []
    if not raw_query:
        return _empty_response(
            raw_query, filters=filters, reason="empty_query", warnings=["empty query"]
        )
    variant_limit = max_query_variants or _setting_int("RETRIEVAL_MAX_QUERY_VARIANTS", 12)
    variants = generate_query_variants(raw_query, max_variants=max(1, variant_limit))
    if not variants:
        return _empty_response(
            raw_query, filters=filters, reason="empty_query", warnings=["empty query"]
        )
    normalized_query = variants[0].text
    if filters.document_ids is not None and len(filters.document_ids) == 0:
        return _empty_response(
            raw_query,
            filters=filters,
            reason="empty_document_scope",
            warnings=["document scope is empty"],
            variants=[variant.text for variant in variants],
        )

    allowed_ids = _allowed_chunk_ids(filters, require_ready=require_ready)
    if not allowed_ids:
        return _empty_response(
            raw_query,
            filters=filters,
            reason="no_indexed_chunks",
            warnings=[
                "no READY retrieval-eligible chunks match the requested scope"
                if require_ready
                else "no retrieval-eligible chunks match the requested scope"
            ],
            variants=[variant.text for variant in variants],
        )
    allowed_set = set(allowed_ids)

    result_k = max(1, int(top_k if top_k is not None else _setting_int("RETRIEVAL_RERANK_TOP_K", DEFAULT_TOP_K)))
    candidates_k = max(
        result_k,
        int(candidate_k if candidate_k is not None else _setting_int("RETRIEVAL_TOP_K", DEFAULT_CANDIDATE_K)),
    )
    rrf_k = max(1, _setting_int("RETRIEVAL_RRF_K", DEFAULT_RRF_K))
    dense_weight = max(0.0, _setting_float("RETRIEVAL_DENSE_WEIGHT", 1.0))
    lexical_weight = max(0.0, _setting_float("RETRIEVAL_LEXICAL_WEIGHT", 1.0))

    lexical = _lexical_candidates(
        variants,
        top_k=candidates_k,
        document_ids=filters.document_ids,
        allowed_ids=allowed_set,
        rrf_k=rrf_k,
        warnings=warnings,
    )

    backend = embedding_backend if use_dense else None
    if use_dense and backend is None:
        try:
            backend = resolve_embedding_backend()
        except EmbeddingUnavailableError as exc:
            warnings.append(f"embedding_unavailable: {exc}")
        except ValueError as exc:
            warnings.append(f"embedding_configuration_error: {exc}")
        if backend is None:
            warnings.append(
                "lexical_only: local dense embedding model is unavailable; "
                "results use FTS5/BM25 only"
            )
    if not use_dense:
        warnings.append("dense_disabled: dense retrieval was explicitly disabled")

    store = faiss_store or default_faiss_store()
    dense = _dense_candidates(
        variants,
        embedding_backend=backend,
        store=store,
        top_k=candidates_k,
        allowed_ids=allowed_ids,
        min_score=_setting_float("RETRIEVAL_MIN_SCORE", 0.0),
        warnings=warnings,
    )

    fused = _fuse(
        dense,
        lexical,
        rrf_k=rrf_k,
        dense_weight=dense_weight,
        lexical_weight=lexical_weight,
    )
    if not fused:
        stats = {
            "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
            "allowed_chunks": len(allowed_ids),
            "dense_candidates": len(dense),
            "lexical_candidates": len(lexical),
            "rrf_candidates": 0,
            "returned": 0,
            "rrf_k": rrf_k,
        }
        mode = "hybrid" if backend is not None and lexical else "lexical_only" if lexical else "none"
        return _empty_response(
            raw_query,
            filters=filters,
            reason="no_results",
            warnings=warnings,
            mode=mode,
            variants=[variant.text for variant in variants],
            stats=stats,
        )

    chunk_ids = [candidate.chunk_id for candidate in fused]
    chunk_map = {
        chunk.pk: chunk
        for chunk in DocumentChunk.objects.select_related("document", "parent")
        .filter(pk__in=chunk_ids)
        .only(
            "id",
            "document_id",
            "ordinal",
            "text",
            "normalized_text",
            "language",
            "chunk_type",
            "token_count",
            "page_start",
            "page_end",
            "section_path",
            "source_start",
            "source_end",
            "metadata",
            "is_parent",
            "parent_id",
        )
    }
    usable = [
        candidate
        for candidate in fused
        if candidate.chunk_id in chunk_map
        and candidate.chunk_id in allowed_set
        and not chunk_map[candidate.chunk_id].is_parent
        and (
            not require_ready
            or chunk_map[candidate.chunk_id].document.status == Document.Status.READY
        )
    ]
    if not usable:
        return _empty_response(
            raw_query,
            filters=filters,
            reason="no_results",
            warnings=warnings,
            variants=[variant.text for variant in variants],
            stats={
                "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
                "allowed_chunks": len(allowed_ids),
                "dense_candidates": len(dense),
                "lexical_candidates": len(lexical),
                "rrf_candidates": len(fused),
                "returned": 0,
                "rrf_k": rrf_k,
            },
        )

    query_features, primary_query = _query_features(variants)
    coverage_rows: dict[int, tuple[float, bool]] = {}
    for candidate in usable:
        coverage_rows[candidate.chunk_id] = _coverage(
            chunk_map[candidate.chunk_id], query_features, primary_query
        )

    reranker_obj = None
    rerank_scores: dict[int, float] = {}
    if use_rerank:
        reranker_obj = reranker
        if reranker_obj is None:
            try:
                reranker_obj = resolve_reranker()
            except RerankerUnavailableError as exc:
                warnings.append(f"reranker_unavailable: {exc}")
            except ValueError as exc:
                warnings.append(f"reranker_configuration_error: {exc}")
        if reranker_obj is None:
            warnings.append("rerank_disabled: results keep their RRF order")
        else:
            pool = usable[: max(result_k, _setting_int("RETRIEVAL_RERANK_CANDIDATES", 40))]
            try:
                scores = reranker_obj.score(
                    raw_query, [chunk_map[item.chunk_id].text for item in pool]
                )
                if len(scores) != len(pool):
                    raise RerankerUnavailableError(
                        f"reranker returned {len(scores)} scores for {len(pool)} documents"
                    )
                rerank_scores = {
                    item.chunk_id: float(score)
                    for item, score in zip(pool, scores, strict=True)
                }
            except Exception as exc:  # noqa: BLE001 - optional ML failure degrades
                logger.warning("Reranking failed; using RRF order: %s", exc)
                warnings.append(f"rerank_failed: {exc}")
                reranker_obj = None
                rerank_scores = {}

    dense_top = {candidate.chunk_id for candidate in dense[:3]}
    lexical_top = {candidate.chunk_id for candidate in lexical[:3]}
    if dense and lexical:
        agreement = 1.0 if dense_top & lexical_top & set(item.chunk_id for item in usable[:3]) else 0.35
    elif dense or lexical:
        agreement = 0.5
    else:
        agreement = 0.0
    max_rrf = 0.0
    if dense:
        max_rrf += dense_weight / (rrf_k + 1)
    if lexical:
        max_rrf += lexical_weight / (rrf_k + 1)

    def sort_score(candidate: _Candidate) -> float:
        if candidate.chunk_id in rerank_scores:
            return rerank_scores[candidate.chunk_id]
        return candidate.rrf_score

    usable.sort(
        key=lambda candidate: (
            sort_score(candidate),
            coverage_rows[candidate.chunk_id][0],
            -candidate.chunk_id,
        ),
        reverse=True,
    )
    selected = usable[:result_k]
    context_map = _expand_context(
        [
            (candidate, chunk_map[candidate.chunk_id], *coverage_rows[candidate.chunk_id])
            for candidate in selected
        ],
        total_budget=_setting_int("RETRIEVAL_CONTEXT_MAX_TOKENS", DEFAULT_CONTEXT_TOKENS),
    )
    top_coverage, top_phrase = coverage_rows[selected[0].chunk_id]
    top_rerank = rerank_scores.get(selected[0].chunk_id)
    score_norm = (
        top_rerank
        if top_rerank is not None
        else (min(1.0, selected[0].rrf_score / max_rrf) if max_rrf > 0 else 0.0)
    )
    confidence = max(
        0.0,
        min(
            1.0,
            0.50 * top_coverage
            + 0.30 * float(score_norm)
            + 0.10 * agreement
            + 0.10 * (1.0 if top_phrase else 0.0),
        ),
    )
    if top_coverage <= 0.0:
        # Dense similarity without a single query term/match in the chunk is not
        # evidence.  Collision or generic-vector scores must not create a refusal
        # bypass.
        confidence = 0.0
    min_coverage = _setting_float("RETRIEVAL_MIN_COVERAGE", DEFAULT_MIN_COVERAGE)
    threshold = _setting_float(
        "RETRIEVAL_CONFIDENCE_THRESHOLD", DEFAULT_CONFIDENCE_THRESHOLD
    )
    min_hits = _setting_int("RETRIEVAL_MIN_HITS", 1)
    evidence_sufficient = (
        len(selected) >= max(1, min_hits)
        and confidence >= threshold
        and top_coverage >= min_coverage
    )
    if evidence_sufficient:
        refusal_reason = ""
    elif top_coverage < min_coverage:
        refusal_reason = "query_terms_not_found"
    else:
        refusal_reason = "low_confidence"

    hits: list[SearchHit] = []
    for rank, candidate in enumerate(selected, start=1):
        chunk = chunk_map[candidate.chunk_id]
        document = chunk.document
        context_text, context_ids, context_tokens, context_truncated = context_map[
            candidate.chunk_id
        ]
        citation = Citation(
            document_id=document.pk,
            filename=document.filename,
            chunk_id=chunk.pk,
            ordinal=chunk.ordinal,
            page_start=chunk.page_start,
            page_end=chunk.page_end,
            section_path=chunk.section_path,
            quote=chunk.text,
            source_start=chunk.source_start,
            source_end=chunk.source_end,
        )
        coverage_value, phrase_match = coverage_rows[candidate.chunk_id]
        hits.append(
            SearchHit(
                chunk_id=chunk.pk,
                document_id=document.pk,
                document_title=document.filename,
                rank=rank,
                text=chunk.text,
                context=context_text,
                context_chunk_ids=context_ids,
                context_tokens=context_tokens,
                context_truncated=context_truncated,
                citation=citation,
                score=sort_score(candidate),
                rrf_score=candidate.rrf_score,
                dense_score=candidate.dense_score,
                lexical_score=candidate.lexical_score,
                lexical_bm25=candidate.lexical_bm25,
                rerank_score=rerank_scores.get(candidate.chunk_id),
                coverage=coverage_value,
                phrase_match=phrase_match,
                language=chunk.language,
                chunk_type=chunk.chunk_type,
                ordinal=chunk.ordinal,
                page_start=chunk.page_start,
                page_end=chunk.page_end,
                section_path=chunk.section_path,
                token_count=chunk.token_count,
                metadata=dict(chunk.metadata or {}),
            )
        )

    mode = "hybrid" if dense and lexical else "dense_only" if dense else "lexical_only"
    stats = {
        "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
        "allowed_chunks": len(allowed_ids),
        "dense_candidates": len(dense),
        "lexical_candidates": len(lexical),
        "rrf_candidates": len(fused),
        "returned": len(hits),
        "rrf_k": rrf_k,
        "embedding_model": backend.model_name if backend is not None else "",
        "reranker_model": reranker_obj.model_name if reranker_obj is not None else "",
        "top_coverage": round(top_coverage, 4),
        "top_score": round(float(sort_score(selected[0])), 6),
        "agreement": agreement,
    }
    return SearchResponse(
        query=raw_query,
        normalized_query=normalized_query,
        hits=hits,
        evidence_sufficient=evidence_sufficient,
        confidence=round(confidence, 4),
        confidence_label=_confidence_label(confidence),
        refusal_reason=refusal_reason,
        mode=mode,
        warnings=warnings,
        stats=stats,
        filters=filters,
        variants=tuple(variant.text for variant in variants),
    )


def lookup_chunks(chunk_ids: Sequence[int]) -> list[DocumentChunk]:
    """Deterministic helper for callers that already have retrieved ids."""

    return list(
        DocumentChunk.objects.select_related("document", "parent")
        .filter(pk__in=[int(value) for value in chunk_ids])
        .order_by("document_id", "ordinal")
    )


__all__ = [
    "Citation",
    "RetrievalFilters",
    "SearchHit",
    "SearchResponse",
    "lookup_chunks",
    "search_documents",
]
