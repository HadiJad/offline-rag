"""Local cross-encoder reranking with a deterministic test fallback.

Production expects ``BAAI/bge-reranker-v2-m3`` in a local directory.  Loading is
lazy and never reaches the network.  If the model is absent, retrieval keeps the
RRF order; it does not silently swap in a heuristic reranker (the heuristic is
available only through explicit ``heuristic`` configuration or injection in
tests).
"""

from __future__ import annotations

import importlib.util
import logging
import math
from abc import ABC, abstractmethod
from collections.abc import Sequence
from pathlib import Path

import numpy as np
from django.conf import settings

from apps.nlp.normalize import normalize_search_text
from apps.nlp.tokenize import tokenize_for_index
from apps.nlp.variants import generate_query_variants

logger = logging.getLogger(__name__)

RERANKER_MODES = {"auto", "local", "heuristic", "disabled"}


class RerankerUnavailableError(RuntimeError):
    """The requested reranker cannot be loaded."""


class Reranker(ABC):
    @property
    @abstractmethod
    def model_name(self) -> str: ...

    @abstractmethod
    def score(self, query: str, documents: Sequence[str]) -> list[float]:
        """Return one 0–1 relevance score per document."""


class HeuristicReranker(Reranker):
    """Deterministic lexical coverage scorer for tests/offline development."""

    model_name = "heuristic-coverage-v1"

    def _query_features(self, query: str) -> tuple[set[str], str]:
        features: set[str] = set()
        phrases: list[str] = []
        for variant in generate_query_variants(query, max_variants=12):
            tokens = tokenize_for_index(variant.text, include_ngrams=False)
            features.update(tokens.words)
            features.update(tokens.stems)
            phrases.append(variant.text)
        primary = phrases[0] if phrases else normalize_search_text(query)
        return {feature for feature in features if feature}, primary

    def score(self, query: str, documents: Sequence[str]) -> list[float]:
        query_features, primary = self._query_features(query)
        if not query_features:
            return [0.0 for _ in documents]
        primary_normalized = normalize_search_text(primary)
        scores: list[float] = []
        for document in documents:
            tokens = tokenize_for_index(str(document or ""), include_ngrams=False)
            document_features = set(tokens.words) | set(tokens.stems)
            overlap = len(query_features & document_features)
            coverage = overlap / len(query_features)
            phrase = 0.0
            if primary_normalized and primary_normalized in normalize_search_text(
                str(document or "")
            ):
                phrase = 1.0
            scores.append(round(min(1.0, 0.82 * coverage + 0.18 * phrase), 6))
        return scores


class LocalCrossEncoderReranker(Reranker):
    """Lazy local sentence-transformers CrossEncoder reranker."""

    def __init__(
        self,
        model_path: str | Path,
        *,
        device: str = "cpu",
        batch_size: int = 16,
        max_length: int | None = None,
    ) -> None:
        self.model_path = Path(model_path).expanduser()
        self.device = device or "cpu"
        self.batch_size = max(1, int(batch_size))
        self.max_length = max_length
        self._model = None

    @property
    def model_name(self) -> str:
        return self.model_path.name or "local-reranker"

    def _ensure_model(self):
        if self._model is not None:
            return self._model
        if not self.model_path.is_dir():
            raise RerankerUnavailableError(
                f"Reranker model directory is missing: {self.model_path}"
            )
        try:  # pragma: no cover - requires the optional ML runtime and model
            from sentence_transformers import CrossEncoder
        except Exception as exc:  # noqa: BLE001 - optional dependency
            raise RerankerUnavailableError(
                "sentence-transformers is not installed; cannot use the local reranker"
            ) from exc
        try:  # pragma: no cover - requires the optional ML runtime and model
            kwargs = {
                "device": self.device,
                "local_files_only": True,
                "trust_remote_code": False,
            }
            if self.max_length is not None:
                kwargs["max_length"] = int(self.max_length)
            self._model = CrossEncoder(str(self.model_path), **kwargs)
        except Exception as exc:  # noqa: BLE001 - model/config corruption
            raise RerankerUnavailableError(
                f"Could not load local reranker {self.model_path}: {exc}"
            ) from exc
        logger.info("Loaded local reranker %s on %s", self.model_path, self.device)
        return self._model

    def score(self, query: str, documents: Sequence[str]) -> list[float]:
        if not documents:
            return []
        model = self._ensure_model()
        pairs = [(str(query), str(document or "")) for document in documents]
        try:  # pragma: no cover - requires the optional ML runtime and model
            raw = model.predict(
                pairs,
                batch_size=self.batch_size,
                show_progress_bar=False,
                convert_to_numpy=True,
            )
        except Exception as exc:  # noqa: BLE001 - inference failure is actionable
            raise RerankerUnavailableError(f"Reranker inference failed: {exc}") from exc
        values = np.asarray(raw, dtype=np.float32).reshape(-1).tolist()
        scores: list[float] = []
        for value in values:
            numeric = float(value)
            if math.isnan(numeric):
                numeric = 0.0
            if numeric < 0.0 or numeric > 1.0:
                numeric = 1.0 / (1.0 + math.exp(-max(-60.0, min(60.0, numeric))))
            scores.append(round(max(0.0, min(1.0, numeric)), 6))
        return scores


def _setting(name: str, default):
    return getattr(settings, name, default)


def resolve_reranker(mode: str | None = None) -> Reranker | None:
    selected = str(
        mode if mode is not None else _setting("RETRIEVAL_RERANKER_BACKEND", "auto")
    ).strip().lower()
    if selected not in RERANKER_MODES:
        raise ValueError(
            f"Unknown reranker backend {selected!r}; expected one of {sorted(RERANKER_MODES)}"
        )
    if selected == "disabled":
        return None
    if selected == "heuristic":
        return HeuristicReranker()

    path = Path(str(_setting("RERANKER_MODEL_PATH", ""))).expanduser()
    available = path.is_dir() and importlib.util.find_spec("sentence_transformers") is not None
    if selected == "local":
        if not path.is_dir():
            raise RerankerUnavailableError(f"Reranker model directory is missing: {path}")
        if importlib.util.find_spec("sentence_transformers") is None:
            raise RerankerUnavailableError(
                "sentence-transformers is not installed; cannot use the local reranker"
            )
    elif not available:
        logger.info("Local reranker unavailable at %s; RRF order will be used", path)
        return None
    return LocalCrossEncoderReranker(
        path,
        device=str(_setting("RETRIEVAL_DEVICE", "cpu")),
        batch_size=int(_setting("RETRIEVAL_RERANKER_BATCH_SIZE", 16)),
        max_length=int(_setting("RETRIEVAL_RERANKER_MAX_LENGTH", 1024)) or None,
    )


__all__ = [
    "HeuristicReranker",
    "LocalCrossEncoderReranker",
    "RERANKER_MODES",
    "Reranker",
    "RerankerUnavailableError",
    "resolve_reranker",
]
