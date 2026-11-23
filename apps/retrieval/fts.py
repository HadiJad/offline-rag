"""SQLite FTS5 lexical index over normalized words, stems and n-grams.

The virtual table is created by migration ``retrieval.0001_initial``.  Its
``rowid`` is the ``DocumentChunk`` primary key, so deleting a chunk is a direct
rowid delete.  Only retrieval-eligible child chunks are inserted; parent chunks
are context containers and are never searched.

BM25 weights favour normalized words, then conservative stems, then character
n-grams.  The n-gram view is used as a bounded fallback for spelling damage that
survives normalization (OCR errors, unusual transliterations); it is deliberately
down-weighted so it cannot outrank an exact word match.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from django.db import connection, transaction

from apps.documents.models import DocumentChunk
from apps.nlp.tokenize import char_ngrams, is_stopword, tokenize_for_index

logger = logging.getLogger(__name__)

FTS_TABLE = "retrieval_fts"
FTS_CREATE_SQL = f"""
CREATE VIRTUAL TABLE IF NOT EXISTS {FTS_TABLE} USING fts5(
    document_id UNINDEXED,
    words,
    stems,
    ngrams,
    tokenize = 'unicode61 remove_diacritics 2'
)
"""
BM25_WEIGHTS = (0.0, 4.0, 2.0, 1.0)
NGRAM_FALLBACK_WEIGHT = 0.35
MAX_QUERY_TERMS = 64
MAX_NGRAM_QUERY_TERMS = 192
DELETE_BATCH = 400
DOCUMENT_FILTER_BATCH = 800


@dataclass(frozen=True)
class FtsHit:
    chunk_id: int
    document_id: int
    score: float
    view: str = "words"


def _is_sqlite() -> bool:
    return connection.vendor == "sqlite"


def table_exists() -> bool:
    if not _is_sqlite():
        return False
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = %s",
            [FTS_TABLE],
        )
        return cursor.fetchone() is not None


def ensure_table() -> bool:
    """Create the FTS table if an installation skipped migrations.

    Returns ``True`` when the table is available.  On a non-SQLite database the
    lexical index is unavailable; callers should degrade to no lexical results.
    """

    if not _is_sqlite():
        return False
    with connection.cursor() as cursor:
        cursor.execute(FTS_CREATE_SQL)
    return True


def _dedupe(items: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            result.append(item)
    return result


def _quote_term(term: str) -> str:
    return '"' + term.replace('"', '""') + '"'


def _match_expression(terms: Sequence[str]) -> str:
    return " OR ".join(_quote_term(term) for term in terms)


def _chunk_tokens(text: str, language: str = "") -> tuple[str, str, str]:
    normalized = str(text or "")
    tokens = tokenize_for_index(normalized, language=language, include_ngrams=False)
    words = _dedupe(token for token in tokens.words if not is_stopword(token))
    if not words:
        words = _dedupe(tokens.words)
    stems = _dedupe(token for token in tokens.stems if not is_stopword(token))
    if not stems:
        stems = _dedupe(tokens.stems)
    ngrams = _dedupe(char_ngrams(normalized, min_n=3, max_n=5, boundary=False))
    return " ".join(words), " ".join(stems), " ".join(ngrams)


def upsert_chunks(chunks: Sequence[DocumentChunk]) -> int:
    """Insert or replace FTS rows for child chunks. Returns the row count."""

    if not chunks:
        return 0
    if not ensure_table():
        return 0
    with transaction.atomic(), connection.cursor() as cursor:
        for chunk in chunks:
            words, stems, ngrams = _chunk_tokens(
                chunk.normalized_text or chunk.text, chunk.language
            )
            cursor.execute(f"DELETE FROM {FTS_TABLE} WHERE rowid = %s", [chunk.pk])
            cursor.execute(
                f"INSERT INTO {FTS_TABLE}"
                " (rowid, document_id, words, stems, ngrams) VALUES (%s, %s, %s, %s, %s)",
                [chunk.pk, chunk.document_id, words, stems, ngrams],
            )
    return len(chunks)


def delete_chunks(chunk_ids: Iterable[int]) -> int:
    """Delete FTS rows by chunk id in bounded batches."""

    ids = [int(value) for value in chunk_ids]
    if not ids:
        return 0
    if not table_exists():
        return 0
    removed = 0
    with transaction.atomic(), connection.cursor() as cursor:
        for start in range(0, len(ids), DELETE_BATCH):
            batch = ids[start : start + DELETE_BATCH]
            placeholders = ",".join(["%s"] * len(batch))
            cursor.execute(
                f"DELETE FROM {FTS_TABLE} WHERE rowid IN ({placeholders})", batch
            )
            removed += int(cursor.rowcount or 0)
    return removed


def delete_document(document_id: int) -> int:
    """Delete every FTS row belonging to one document."""

    if not table_exists():
        return 0
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(f"DELETE FROM {FTS_TABLE} WHERE document_id = %s", [int(document_id)])
        return int(cursor.rowcount or 0)


def clear() -> None:
    """Remove every lexical row (used by explicit full rebuilds)."""

    if not table_exists():
        return
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(f"DELETE FROM {FTS_TABLE}")


def count_rows() -> int:
    if not table_exists():
        return 0
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT COUNT(*) FROM {FTS_TABLE}")
        return int(cursor.fetchone()[0])


def _document_batches(
    document_ids: Sequence[int] | None,
) -> list[list[int] | None]:
    if document_ids is None:
        return [None]
    ids = sorted({int(value) for value in document_ids})
    if not ids:
        return []
    return [
        ids[start : start + DOCUMENT_FILTER_BATCH]
        for start in range(0, len(ids), DOCUMENT_FILTER_BATCH)
    ]


def _run_match(
    terms: Sequence[str],
    *,
    top_k: int,
    document_ids: Sequence[int] | None,
) -> list[tuple[int, int, float]]:
    if not terms or top_k <= 0:
        return []
    expression = _match_expression(terms)
    rows: list[tuple[int, int, float]] = []
    with connection.cursor() as cursor:
        for batch in _document_batches(document_ids):
            if batch is None:
                cursor.execute(
                    f"SELECT rowid, document_id, "
                    f"bm25({FTS_TABLE}, {', '.join(str(weight) for weight in BM25_WEIGHTS)}) "
                    f"FROM {FTS_TABLE} WHERE {FTS_TABLE} MATCH %s "
                    "ORDER BY 3 LIMIT %s",
                    [expression, int(top_k)],
                )
            else:
                placeholders = ",".join(["%s"] * len(batch))
                cursor.execute(
                    f"SELECT rowid, document_id, "
                    f"bm25({FTS_TABLE}, {', '.join(str(weight) for weight in BM25_WEIGHTS)}) "
                    f"FROM {FTS_TABLE} WHERE {FTS_TABLE} MATCH %s "
                    f"AND document_id IN ({placeholders}) ORDER BY 3 LIMIT %s",
                    [expression, *batch, int(top_k)],
                )
            rows.extend(
                (int(row[0]), int(row[1]), -float(row[2]))
                for row in cursor.fetchall()
            )
    # Multiple document batches are merged; keep the best score per chunk.
    best: dict[int, tuple[int, int, float]] = {}
    for row in rows:
        existing = best.get(row[0])
        if existing is None or row[2] > existing[2]:
            best[row[0]] = row
    return sorted(best.values(), key=lambda item: item[2], reverse=True)[:top_k]


def _query_terms(text: str, *, language: str = "") -> tuple[list[str], list[str]]:
    tokens = tokenize_for_index(text, language=language or None, include_ngrams=False)
    words = _dedupe(token for token in tokens.words if not is_stopword(token))
    if not words:
        words = _dedupe(tokens.words)
    stems = _dedupe(token for token in tokens.stems if not is_stopword(token))
    if not stems:
        stems = _dedupe(tokens.stems)
    primary = _dedupe([*words, *stems])[:MAX_QUERY_TERMS]
    ngrams = _dedupe(char_ngrams(text, min_n=3, max_n=5, boundary=False))[
        :MAX_NGRAM_QUERY_TERMS
    ]
    return primary, ngrams


def search(
    text: str,
    *,
    top_k: int = 20,
    document_ids: Sequence[int] | None = None,
    language: str = "",
) -> list[FtsHit]:
    """BM25 search for one normalized query variant.

    The word/stem query runs first.  If it returns fewer than three hits, a
    bounded character n-gram query is added with a lower score, which recovers
    OCR/spelling damage without dominating normal searches.
    """

    if not str(text or "").strip() or top_k <= 0:
        return []
    if not ensure_table():
        return []
    primary_terms, ngram_terms = _query_terms(text, language=language)
    results: dict[int, FtsHit] = {}
    for chunk_id, document_id, score in _run_match(
        primary_terms, top_k=top_k, document_ids=document_ids
    ):
        results[chunk_id] = FtsHit(chunk_id, document_id, score, "words")
    if len(results) < 3 and ngram_terms:
        for chunk_id, document_id, score in _run_match(
            ngram_terms, top_k=top_k, document_ids=document_ids
        ):
            candidate = FtsHit(
                chunk_id,
                document_id,
                score * NGRAM_FALLBACK_WEIGHT,
                "ngrams",
            )
            existing = results.get(chunk_id)
            if existing is None or candidate.score > existing.score:
                results[chunk_id] = candidate
    return sorted(results.values(), key=lambda hit: hit.score, reverse=True)[:top_k]


__all__ = [
    "FTS_CREATE_SQL",
    "FTS_TABLE",
    "FtsHit",
    "clear",
    "count_rows",
    "delete_chunks",
    "delete_document",
    "ensure_table",
    "search",
    "table_exists",
    "upsert_chunks",
]
