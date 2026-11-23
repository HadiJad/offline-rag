"""Persistent FAISS index and SQLite FTS5 behavior (M7)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from django.db import connection

from apps.retrieval import fts
from apps.retrieval.faiss_store import (
    FaissChunkStore,
    FaissIndexIntegrityError,
    FaissModelMismatchError,
)
from tests.unit.retrieval_helpers import build_document


def _vectors() -> np.ndarray:
    return np.asarray(
        [
            [1.0, 0.0, 0.0, 0.0],
            [0.0, 1.0, 0.0, 0.0],
            [0.8, 0.2, 0.0, 0.0],
        ],
        dtype=np.float32,
    )


def test_faiss_upsert_search_scope_remove_and_reload(tmp_path):
    path = tmp_path / "index.faiss"
    store = FaissChunkStore(path)
    assert store.search(np.asarray([1.0, 0.0, 0.0, 0.0]), 3) == []
    stored = store.upsert(
        [10, 20, 30], _vectors(), model_name="test-model", dimension=4
    )
    assert stored == 3
    assert store.count() == 3

    results = store.search(np.asarray([1.0, 0.0, 0.0, 0.0]), 2)
    assert [chunk_id for chunk_id, _score in results] == [10, 30]
    assert all(score > 0 for _chunk_id, score in results)

    scoped = store.search(
        np.asarray([0.0, 1.0, 0.0, 0.0]), 2, allowed_ids=[20, 999]
    )
    assert [chunk_id for chunk_id, _score in scoped] == [20]
    assert store.search(np.asarray([1.0, 0.0, 0.0, 0.0]), 2, allowed_ids=[]) == []

    reloaded = FaissChunkStore(path)
    assert reloaded.count() == 3
    assert reloaded.metadata["model"] == "test-model"
    assert reloaded.metadata["dimension"] == 4
    assert reloaded.metadata["count"] == 3

    assert reloaded.remove([10, 999]) == 1
    assert reloaded.count() == 2
    assert all(chunk_id != 10 for chunk_id, _score in reloaded.search(_vectors()[0], 3))
    assert not list(Path(tmp_path).glob("*.tmp"))


def test_faiss_model_and_dimension_mismatch_are_explicit(tmp_path):
    store = FaissChunkStore(tmp_path / "index.faiss")
    store.upsert([1], _vectors()[:1], model_name="model-a", dimension=4)
    with pytest.raises(FaissModelMismatchError, match="Rebuild"):
        store.upsert([2], _vectors()[1:2], model_name="model-b", dimension=4)
    with pytest.raises(ValueError, match="dimension"):
        store.upsert([3], np.zeros((1, 8), dtype=np.float32), model_name="model-a", dimension=4)


def test_faiss_integrity_check_detects_missing_metadata(tmp_path):
    path = tmp_path / "index.faiss"
    store = FaissChunkStore(path)
    store.upsert([1], _vectors()[:1], model_name="model-a", dimension=4)
    Path(str(path) + ".meta.json").unlink()
    with pytest.raises(FaissIndexIntegrityError, match="metadata"):
        FaissChunkStore(path).search(_vectors()[0], 1)


def test_faiss_metadata_is_valid_json(tmp_path):
    path = tmp_path / "index.faiss"
    store = FaissChunkStore(path)
    store.upsert([1, 2], _vectors()[:2], model_name="model-a", dimension=4)
    metadata = json.loads(Path(str(path) + ".meta.json").read_text())
    assert metadata["metric"] == "ip"
    assert metadata["count"] == 2
    assert metadata["index_size"] == path.stat().st_size


@pytest.mark.django_db
def test_fts_upsert_search_variants_scope_and_delete():
    first = build_document(
        "persian.txt",
        [
            "می\u200cخواهم دربارهٔ کتاب‌های تاریخی بدانم و سال ۱۲۳۴ مهم است.",
            "العِلْمُ نُورٌ وَالجَهْلُ ظَلَامٌ.",
        ],
        language="mixed",
    )
    second = build_document("english.txt", ["Physics is the study of matter."], language="en")
    rows = fts.upsert_chunks([*first.chunks, *second.chunks])
    assert rows == 3
    assert fts.count_rows() == 3

    for query in ("کتاب", "كتاب", "کِتَاب", "می خواهم", "می\u200cخواهم", "1234", "۱۲۳۴"):
        hits = fts.search(query, top_k=5)
        assert hits, f"no lexical hit for {query!r}"
        assert hits[0].chunk_id in {chunk.pk for chunk in first.chunks}
        assert hits[0].score > 0

    science = fts.search("العلم", top_k=5)
    assert science and science[0].chunk_id == first.chunks[1].pk
    assert fts.search("کتاب", document_ids=[second.document.pk]) == []
    assert [hit.chunk_id for hit in fts.search("physics", document_ids=[second.document.pk])] == [
        second.chunks[0].pk
    ]

    assert fts.delete_chunks([first.chunks[0].pk]) == 1
    assert fts.count_rows() == 2
    assert fts.delete_document(first.document.pk) == 1
    assert fts.count_rows() == 1
    fts.clear()
    assert fts.count_rows() == 0


@pytest.mark.django_db
def test_fts_rowid_is_chunk_id_and_ngram_fallback_recovers_typos():
    built = build_document("ocr.txt", ["دریافت گزارش سالانه سازمان"], language="fa")
    fts.upsert_chunks(built.chunks)
    with connection.cursor() as cursor:
        cursor.execute("SELECT rowid, document_id FROM retrieval_fts")
        rowid, document_id = cursor.fetchone()
    assert rowid == built.chunks[0].pk
    assert document_id == built.document.pk

    # A damaged spelling that normalization cannot repair still shares n-grams.
    hits = fts.search("دریافط گزارش", top_k=5)
    assert hits and hits[0].chunk_id == built.chunks[0].pk
