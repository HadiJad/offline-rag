"""Offline embedding backends for dense retrieval.

The production backend is a locally installed BAAI/bge-m3 directory loaded with
``sentence-transformers``.  Importing that package is optional and lazy: an
air-gapped deployment without model files still boots, ingests documents and
serves lexical-only retrieval.  Tests inject :class:`HashingEmbeddingBackend`,
which is deterministic and needs no model download.

``resolve_embedding_backend("auto")`` deliberately never falls back to the hash
backend.  A silent hash index would look healthy while producing meaningless
semantic similarity.  Callers that want the test/development backend must ask for
``hash`` explicitly.
"""

from __future__ import annotations

import hashlib
import importlib.util
import logging
import math
from abc import ABC, abstractmethod
from collections.abc import Sequence
from pathlib import Path

import numpy as np
from django.conf import settings

from apps.nlp.tokenize import tokenize_for_index

logger = logging.getLogger(__name__)

DEFAULT_HASH_DIMENSION = 384
EMBEDDING_MODES = {"auto", "local", "hash", "disabled"}


class EmbeddingUnavailableError(RuntimeError):
    """The requested embedding backend cannot be used on this installation."""


class EmbeddingBackend(ABC):
    """Small, synchronous contract shared by all embedding implementations."""

    @property
    @abstractmethod
    def model_name(self) -> str:
        """Stable identifier stored in the FAISS sidecar."""

    @property
    @abstractmethod
    def dimension(self) -> int:
        """Vector width."""

    @abstractmethod
    def embed_documents(self, texts: Sequence[str]) -> np.ndarray:
        """Return one L2-normalized row per input text."""

    def embed_query(self, text: str) -> np.ndarray:
        matrix = self.embed_documents([text])
        if matrix.shape[0] != 1:
            raise EmbeddingUnavailableError("Embedding backend returned no query vector")
        return matrix[0]


def _normalize_rows(matrix: np.ndarray) -> np.ndarray:
    matrix = np.asarray(matrix, dtype=np.float32)
    if matrix.ndim == 1:
        matrix = matrix.reshape(1, -1)
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0.0] = 1.0
    return np.ascontiguousarray(matrix / norms, dtype=np.float32)


def _stable_hash(feature: str, dimension: int) -> int:
    digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(digest, "big") % dimension


class HashingEmbeddingBackend(EmbeddingBackend):
    """Deterministic feature hashing used by tests and explicit dev configs.

    Features are normalized words, conservative stems and character n-grams.
    This is not a semantic model; it exists so the full dense-index path can be
    tested offline and so developers can exercise the UI without model files.
    """

    def __init__(self, dimension: int = DEFAULT_HASH_DIMENSION) -> None:
        if dimension < 8:
            raise ValueError("dimension must be at least 8")
        self._dimension = int(dimension)

    @property
    def model_name(self) -> str:
        return f"hashing-{self._dimension}-v1"

    @property
    def dimension(self) -> int:
        return self._dimension

    def _features(self, text: str) -> list[tuple[str, float]]:
        tokens = tokenize_for_index(text, include_ngrams=False)
        features: list[tuple[str, float]] = []
        features.extend((f"w:{word}", 1.0) for word in tokens.words)
        features.extend((f"s:{stem}", 0.65) for stem in tokens.stems)
        return features

    def embed_documents(self, texts: Sequence[str]) -> np.ndarray:
        result = np.zeros((len(texts), self._dimension), dtype=np.float32)
        for row, text in enumerate(texts):
            accumulator: dict[int, float] = {}
            for feature, weight in self._features(str(text or "")):
                index = _stable_hash(feature, self._dimension)
                accumulator[index] = accumulator.get(index, 0.0) + weight
            for index, value in accumulator.items():
                result[row, index] = value
        return _normalize_rows(result)


class LocalEmbeddingBackend(EmbeddingBackend):
    """Lazy local ``sentence-transformers`` backend (BAAI/bge-m3 by default)."""

    def __init__(
        self,
        model_path: str | Path,
        *,
        device: str = "cpu",
        batch_size: int = 16,
    ) -> None:
        self.model_path = Path(model_path).expanduser()
        self.device = device or "cpu"
        self.batch_size = max(1, int(batch_size))
        self._model = None
        self._dimension: int | None = None

    @property
    def model_name(self) -> str:
        return self.model_path.name or "local-embedding"

    @property
    def dimension(self) -> int:
        self._ensure_model()
        assert self._dimension is not None
        return self._dimension

    def _ensure_model(self):
        if self._model is not None:
            return self._model
        if not self.model_path.is_dir():
            raise EmbeddingUnavailableError(
                f"Embedding model directory is missing: {self.model_path}"
            )
        try:  # pragma: no cover - requires the optional ML runtime and model
            from sentence_transformers import SentenceTransformer
        except Exception as exc:  # noqa: BLE001 - optional dependency
            raise EmbeddingUnavailableError(
                "sentence-transformers is not installed; install the offline ML extras "
                "to use the local embedding model"
            ) from exc
        try:  # pragma: no cover - requires the optional ML runtime and model
            self._model = SentenceTransformer(
                str(self.model_path),
                device=self.device,
                local_files_only=True,
                trust_remote_code=False,
            )
            self._dimension = int(self._model.get_sentence_embedding_dimension())
        except Exception as exc:  # noqa: BLE001 - model/config corruption
            raise EmbeddingUnavailableError(
                f"Could not load local embedding model {self.model_path}: {exc}"
            ) from exc
        logger.info(
            "Loaded local embedding model %s (%s dimensions) on %s",
            self.model_path,
            self._dimension,
            self.device,
        )
        return self._model

    def embed_documents(self, texts: Sequence[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dimension), dtype=np.float32)
        model = self._ensure_model()
        try:  # pragma: no cover - requires the optional ML runtime and model
            vectors = model.encode(
                [str(text or "") for text in texts],
                batch_size=self.batch_size,
                normalize_embeddings=True,
                convert_to_numpy=True,
                show_progress_bar=False,
            )
        except Exception as exc:  # noqa: BLE001 - inference failure is actionable
            raise EmbeddingUnavailableError(f"Embedding inference failed: {exc}") from exc
        return _normalize_rows(np.asarray(vectors, dtype=np.float32))


def _setting(name: str, default):
    return getattr(settings, name, default)


def resolve_embedding_backend(
    mode: str | None = None,
    *,
    model_path: str | Path | None = None,
    dimension: int | None = None,
    device: str | None = None,
    batch_size: int | None = None,
) -> EmbeddingBackend | None:
    """Resolve the configured backend.

    ``auto`` returns a local backend only when both the model directory and the
    optional package are present; otherwise it returns ``None`` so retrieval can
    run lexically.  Explicit ``local`` raises a clear error instead.
    """

    selected = str(
        mode if mode is not None else _setting("RETRIEVAL_EMBEDDING_BACKEND", "auto")
    ).strip().lower()
    if selected not in EMBEDDING_MODES:
        raise ValueError(
            f"Unknown embedding backend {selected!r}; expected one of {sorted(EMBEDDING_MODES)}"
        )
    if selected == "disabled":
        return None
    if selected == "hash":
        return HashingEmbeddingBackend(
            int(
                dimension
                if dimension is not None
                else _setting("RETRIEVAL_HASH_DIMENSION", DEFAULT_HASH_DIMENSION)
            )
        )

    path = Path(
        model_path
        if model_path is not None
        else _setting("EMBEDDING_MODEL_PATH", "")
    ).expanduser()
    available = path.is_dir() and importlib.util.find_spec("sentence_transformers") is not None
    if selected == "local":
        if not path.is_dir():
            raise EmbeddingUnavailableError(f"Embedding model directory is missing: {path}")
        if importlib.util.find_spec("sentence_transformers") is None:
            raise EmbeddingUnavailableError(
                "sentence-transformers is not installed; cannot use the local embedding model"
            )
        return LocalEmbeddingBackend(
            path,
            device=device or str(_setting("RETRIEVAL_DEVICE", "cpu")),
            batch_size=int(
                batch_size
                if batch_size is not None
                else _setting("RETRIEVAL_EMBEDDING_BATCH_SIZE", 16)
            ),
        )
    if not available:
        logger.info(
            "Local embedding model unavailable at %s (package=%s); dense retrieval disabled",
            path,
            importlib.util.find_spec("sentence_transformers") is not None,
        )
        return None
    return LocalEmbeddingBackend(
        path,
        device=device or str(_setting("RETRIEVAL_DEVICE", "cpu")),
        batch_size=int(
            batch_size
            if batch_size is not None
            else _setting("RETRIEVAL_EMBEDDING_BATCH_SIZE", 16)
        ),
    )


def cosine_similarity(left: np.ndarray, right: np.ndarray) -> float:
    """Convenience for tests/diagnostics; vectors are assumed normalized."""

    left = np.asarray(left, dtype=np.float32).reshape(-1)
    right = np.asarray(right, dtype=np.float32).reshape(-1)
    denominator = float(np.linalg.norm(left) * np.linalg.norm(right))
    if denominator == 0.0 or math.isnan(denominator):
        return 0.0
    return float(np.dot(left, right) / denominator)


__all__ = [
    "DEFAULT_HASH_DIMENSION",
    "EMBEDDING_MODES",
    "EmbeddingBackend",
    "EmbeddingUnavailableError",
    "HashingEmbeddingBackend",
    "LocalEmbeddingBackend",
    "cosine_similarity",
    "resolve_embedding_backend",
]
