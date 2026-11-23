"""Embedding backend resolution and deterministic hash backend (M7)."""

from __future__ import annotations

import numpy as np
import pytest
from django.test import override_settings

from apps.retrieval.embeddings import (
    EmbeddingUnavailableError,
    HashingEmbeddingBackend,
    cosine_similarity,
    resolve_embedding_backend,
)


def test_hash_backend_is_deterministic_normalized_and_multilingual():
    backend = HashingEmbeddingBackend(128)
    matrix = backend.embed_documents(["کتاب", "كتاب", "book", ""])
    assert matrix.shape == (4, 128)
    assert matrix.dtype == np.float32
    norms = np.linalg.norm(matrix, axis=1)
    assert norms[0] == pytest.approx(1.0, abs=1e-5)
    assert norms[1] == pytest.approx(1.0, abs=1e-5)
    assert norms[3] == pytest.approx(0.0, abs=1e-6)
    repeated = backend.embed_documents(["کتاب"])[0]
    assert np.allclose(matrix[0], repeated)
    # Arabic/Persian spelling variants must meet in the same normalized feature
    # space; an unrelated English word must be less similar.
    assert cosine_similarity(matrix[0], matrix[1]) > 0.99
    assert cosine_similarity(matrix[0], matrix[2]) < 0.5


def test_hash_query_uses_the_same_space():
    backend = HashingEmbeddingBackend(64)
    document = backend.embed_documents(["می\u200cخواهم کتاب بخوانم"])[0]
    query = backend.embed_query("می خواهم كتاب بخوانم")
    assert cosine_similarity(document, query) > 0.6


def test_resolve_auto_never_falls_back_to_hash(tmp_path):
    with override_settings(
        RETRIEVAL_EMBEDDING_BACKEND="auto",
        EMBEDDING_MODEL_PATH=str(tmp_path / "missing-model"),
    ):
        assert resolve_embedding_backend() is None


def test_resolve_hash_requires_explicit_configuration():
    with override_settings(RETRIEVAL_EMBEDDING_BACKEND="hash", RETRIEVAL_HASH_DIMENSION=32):
        backend = resolve_embedding_backend()
    assert isinstance(backend, HashingEmbeddingBackend)
    assert backend.dimension == 32
    assert backend.model_name == "hashing-32-v1"


def test_resolve_disabled_returns_none():
    with override_settings(RETRIEVAL_EMBEDDING_BACKEND="disabled"):
        assert resolve_embedding_backend() is None


def test_resolve_local_missing_model_is_an_explicit_error(tmp_path):
    with override_settings(EMBEDDING_MODEL_PATH=str(tmp_path / "missing-model")):
        with pytest.raises(EmbeddingUnavailableError, match="missing"):
            resolve_embedding_backend("local")


def test_resolve_rejects_unknown_mode():
    with pytest.raises(ValueError, match="Unknown embedding backend"):
        resolve_embedding_backend("nonsense")
