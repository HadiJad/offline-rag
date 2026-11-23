"""Connect chunk persistence to the dense and lexical retrieval indexes.

A document becomes ``READY`` only after both indexes have been written (or after
an explicitly recorded lexical-only run when no local embedding model is
available).  All cleanup paths accept chunk ids, not positions, so replacing or
deleting a document cannot leave FTS rows or FAISS vectors behind.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field

import numpy as np
from django.conf import settings
from django.utils import timezone

from apps.documents.models import Document, DocumentChunk
from apps.retrieval import fts
from apps.retrieval.embeddings import (
    EmbeddingBackend,
    EmbeddingUnavailableError,
    resolve_embedding_backend,
)
from apps.retrieval.faiss_store import FaissChunkStore, FaissStoreError

logger = logging.getLogger(__name__)

INDEX_VERSION = "2026-11-23.1"
ProgressCallback = Callable[[str, float], None]


class IndexingError(RuntimeError):
    """Indexing could not complete and the document must not become ready."""


@dataclass
class IndexingResult:
    document_id: int
    lexical_count: int
    dense_count: int
    mode: str
    model_name: str = ""
    dimension: int = 0
    warnings: list[str] = field(default_factory=list)
    duration_seconds: float = 0.0

    def as_dict(self) -> dict:
        return {
            "version": INDEX_VERSION,
            "mode": self.mode,
            "lexical_count": self.lexical_count,
            "dense_count": self.dense_count,
            "model": self.model_name,
            "dimension": self.dimension,
            "warnings": list(self.warnings),
            "duration_seconds": round(self.duration_seconds, 3),
        }


def default_faiss_store() -> FaissChunkStore:
    return FaissChunkStore()


def _batch_size(value: int | None = None) -> int:
    if value is not None:
        return max(1, int(value))
    try:
        return max(1, int(getattr(settings, "RETRIEVAL_EMBEDDING_BATCH_SIZE", 16)))
    except (TypeError, ValueError):
        return 16


def _remove_index_rows(
    chunk_ids: Sequence[int],
    *,
    document_id: int | None = None,
    store: FaissChunkStore | None = None,
    strict: bool,
) -> tuple[int, int]:
    removed_fts = 0
    removed_vectors = 0
    try:
        removed_fts = fts.delete_chunks(chunk_ids)
        if document_id is not None:
            removed_fts = max(removed_fts, fts.delete_document(document_id))
    except Exception as exc:  # noqa: BLE001 - deletion must not be blocked by index damage
        logger.exception("Could not remove FTS rows for chunks %s", list(chunk_ids)[:20])
        if strict:
            raise IndexingError(f"Could not remove FTS rows: {exc}") from exc
    try:
        active_store = store or default_faiss_store()
        removed_vectors = active_store.remove(chunk_ids)
    except FaissStoreError as exc:
        logger.exception("Could not remove FAISS vectors for chunks %s", list(chunk_ids)[:20])
        if strict:
            raise IndexingError(f"Could not remove FAISS vectors: {exc}") from exc
    except Exception as exc:  # noqa: BLE001
        logger.exception("Unexpected FAISS cleanup failure")
        if strict:
            raise IndexingError(f"Unexpected FAISS cleanup failure: {exc}") from exc
    return removed_fts, removed_vectors


def remove_chunks_from_indexes(
    chunk_ids: Iterable[int],
    *,
    store: FaissChunkStore | None = None,
    strict: bool = False,
) -> tuple[int, int]:
    """Remove rows/vectors by chunk id (idempotent)."""

    ids = [int(value) for value in chunk_ids]
    if not ids:
        return 0, 0
    return _remove_index_rows(ids, store=store, strict=strict)


def remove_document_from_indexes(
    document: Document,
    *,
    store: FaissChunkStore | None = None,
    strict: bool = False,
) -> tuple[int, int]:
    """Remove all retrieval rows/vectors for a document.

    ``DocumentChunk`` ids are collected before a cascade/replacement deletes the
    rows.  The FTS document id is also deleted to catch a crash-window row whose
    chunk row no longer exists.
    """

    ids = list(document.chunks.values_list("id", flat=True))
    return _remove_index_rows(
        ids, document_id=int(document.pk), store=store, strict=strict
    )


def _document_children(document: Document) -> list[DocumentChunk]:
    return list(
        DocumentChunk.objects.filter(document=document, is_parent=False)
        .only(
            "id",
            "document_id",
            "ordinal",
            "text",
            "normalized_text",
            "language",
            "chunk_type",
            "token_count",
            "is_parent",
        )
        .order_by("ordinal")
    )


def _emit(callback: ProgressCallback | None, stage: str, fraction: float) -> None:
    if callback is not None:
        callback(stage, max(0.0, min(1.0, float(fraction))))


def index_document(
    document: Document,
    *,
    embedding_backend: EmbeddingBackend | None = None,
    faiss_store: FaissChunkStore | None = None,
    use_dense: bool = True,
    batch_size: int | None = None,
    progress_callback: ProgressCallback | None = None,
) -> IndexingResult:
    """Build FTS and (when available) FAISS indexes for one document.

    A missing local embedding model is a supported degraded mode: the lexical
    index is written, the document metadata records ``lexical_only`` and the
    worker surfaces a warning.  A model that exists but fails during inference is
    an error and must not be reported as a successful index.
    """

    started = timezone.now()
    children = _document_children(document)
    if not children:
        raise IndexingError("Document has no retrieval-eligible child chunks")

    warnings: list[str] = []
    backend = None
    if use_dense:
        if embedding_backend is not None:
            backend = embedding_backend
        else:
            try:
                backend = resolve_embedding_backend()
            except EmbeddingUnavailableError as exc:
                warnings.append(f"embedding_unavailable: {exc}")
                logger.warning("Dense indexing disabled for document %s: %s", document.pk, exc)
            except ValueError as exc:
                warnings.append(f"embedding_configuration_error: {exc}")
                logger.warning("Invalid embedding configuration: %s", exc)
        if backend is None:
            warnings.append(
                "lexical_only: local dense embedding model is not available; "
                "dense retrieval is disabled for this document"
            )

    mode = "hybrid" if backend is not None else "lexical_only"
    _emit(progress_callback, "embed", 0.0 if backend is not None else 1.0)
    document.status = Document.Status.EMBEDDING if backend is not None else Document.Status.INDEXING
    document.stage = "embedding" if backend is not None else "indexing"
    document.indexed_at = None
    document.last_error = ""
    document.save(
        update_fields=["status", "stage", "indexed_at", "last_error", "updated_at"]
    )

    store = faiss_store or default_faiss_store()
    _remove_index_rows(
        [chunk.pk for chunk in children],
        document_id=int(document.pk),
        store=store,
        strict=True,
    )

    lexical_count = fts.upsert_chunks(children)
    for chunk in children:
        chunk.fts_rowid = chunk.pk
        chunk.embedding_id = None
    _emit(progress_callback, "index", 0.35)

    dense_count = 0
    dimension = 0
    model_name = ""
    if backend is not None:
        try:
            dimension = int(backend.dimension)
            model_name = str(backend.model_name)
        except EmbeddingUnavailableError as exc:
            raise IndexingError(f"Embedding backend failed to load: {exc}") from exc
        if dimension <= 0:
            raise IndexingError("Embedding backend reported an invalid dimension")
        ids: list[int] = []
        vectors: list[np.ndarray] = []
        size = _batch_size(batch_size)
        total = len(children)
        processed = 0
        try:
            for start in range(0, total, size):
                batch = children[start : start + size]
                matrix = backend.embed_documents(
                    [chunk.normalized_text or chunk.text for chunk in batch]
                )
                if matrix.shape[0] != len(batch) or matrix.shape[1] != dimension:
                    raise IndexingError(
                        "Embedding backend returned an unexpected matrix shape "
                        f"{matrix.shape} for {len(batch)} chunks"
                    )
                vectors.append(np.asarray(matrix, dtype=np.float32))
                ids.extend(chunk.pk for chunk in batch)
                processed += len(batch)
                _emit(progress_callback, "embed", processed / max(1, total))
        except EmbeddingUnavailableError as exc:
            raise IndexingError(f"Embedding inference failed: {exc}") from exc
        if ids:
            try:
                dense_count = store.upsert(
                    ids,
                    np.vstack(vectors),
                    model_name=model_name,
                    dimension=dimension,
                )
            except FaissStoreError as exc:
                raise IndexingError(f"FAISS indexing failed: {exc}") from exc
            for chunk in children:
                if chunk.pk in set(ids):
                    chunk.embedding_id = chunk.pk
    _emit(progress_callback, "embed", 1.0)
    _emit(progress_callback, "index", 0.8)

    DocumentChunk.objects.bulk_update(children, ["fts_rowid", "embedding_id"], batch_size=500)
    _emit(progress_callback, "index", 1.0)

    now = timezone.now()
    retrieval_metadata = {
        "version": INDEX_VERSION,
        "mode": mode,
        "indexed_at": now.isoformat(),
        "lexical": {
            "engine": "sqlite-fts5",
            "rows": lexical_count,
            "views": ["words", "stems", "ngrams"],
        },
        "dense": (
            {
                "engine": "faiss",
                "model": model_name,
                "dimension": dimension,
                "vectors": dense_count,
                "index": str(store.path),
            }
            if backend is not None
            else None
        ),
        "warnings": warnings,
    }
    metadata = dict(document.metadata or {})
    metadata["retrieval"] = retrieval_metadata
    document.metadata = metadata
    document.status = Document.Status.READY
    document.stage = "ready"
    document.progress = 100
    document.indexed_at = now
    document.last_error = ""
    document.save(
        update_fields=[
            "status",
            "stage",
            "progress",
            "metadata",
            "indexed_at",
            "last_error",
            "updated_at",
        ]
    )
    duration = (now - started).total_seconds()
    logger.info(
        "Indexed document %s (%s): %s lexical rows, %s dense vectors",
        document.pk,
        mode,
        lexical_count,
        dense_count,
    )
    return IndexingResult(
        document_id=int(document.pk),
        lexical_count=lexical_count,
        dense_count=dense_count,
        mode=mode,
        model_name=model_name,
        dimension=dimension,
        warnings=warnings,
        duration_seconds=duration,
    )


__all__ = [
    "INDEX_VERSION",
    "IndexingError",
    "IndexingResult",
    "ProgressCallback",
    "default_faiss_store",
    "index_document",
    "remove_chunks_from_indexes",
    "remove_document_from_indexes",
]
