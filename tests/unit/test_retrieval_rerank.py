"""Reranker resolution and deterministic fallback behavior (M7)."""

from __future__ import annotations

from django.test import override_settings

from apps.retrieval.rerank import (
    HeuristicReranker,
    RerankerUnavailableError,
    resolve_reranker,
)


def test_heuristic_reranker_prefers_query_coverage_and_exact_phrase():
    reranker = HeuristicReranker()
    scores = reranker.score(
        "كتاب تاريخي",
        [
            "این کتاب تاریخی است.",
            "این متن دربارهٔ جغرافیا است.",
            "كتاب تاريخي",
        ],
    )
    assert scores[0] > scores[1]
    assert scores[2] >= scores[0]
    assert all(0.0 <= score <= 1.0 for score in scores)
    assert reranker.score("", ["anything"]) == [0.0]


def test_resolve_auto_does_not_substitute_heuristic(tmp_path):
    with override_settings(
        RETRIEVAL_RERANKER_BACKEND="auto",
        RERANKER_MODEL_PATH=str(tmp_path / "missing"),
    ):
        assert resolve_reranker() is None


def test_resolve_heuristic_and_disabled_are_explicit():
    with override_settings(RETRIEVAL_RERANKER_BACKEND="heuristic"):
        assert isinstance(resolve_reranker(), HeuristicReranker)
    with override_settings(RETRIEVAL_RERANKER_BACKEND="disabled"):
        assert resolve_reranker() is None


def test_resolve_local_missing_model_is_explicit(tmp_path):
    with override_settings(RERANKER_MODEL_PATH=str(tmp_path / "missing")):
        try:
            resolve_reranker("local")
        except RerankerUnavailableError as exc:
            assert "missing" in str(exc)
        else:  # pragma: no cover - defensive
            raise AssertionError("expected RerankerUnavailableError")
