"""Milestone 12 tests: gold set, metrics, evaluation harness and CLI."""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from apps.documents.models import Document, DocumentChunk
from apps.evaluation.datasets import (
    GoldSetError,
    build_corpus,
    load_gold_set,
)
from apps.evaluation.harness import EvaluationError, EvaluationOptions, run_evaluation
from apps.evaluation.metrics import (
    accuracy,
    ratio,
    recall_at,
    reciprocal_rank,
    select_exam_threshold,
    select_threshold,
)
from apps.retrieval.embeddings import HashingEmbeddingBackend

ROOT = Path(__file__).resolve().parents[2]
GOLD = ROOT / "tests" / "eval" / "gold_set.json"


# ---------------------------------------------------------------------------
# Pure metrics
# ---------------------------------------------------------------------------


def test_recall_at_and_mrr_use_the_first_relevant_rank():
    ranks = [1, 3, None, 2]

    assert recall_at(ranks, 1) == pytest.approx(0.25)
    assert recall_at(ranks, 2) == pytest.approx(0.5)
    assert recall_at(ranks, 3) == pytest.approx(0.75)
    assert recall_at(ranks, 10) == pytest.approx(0.75)
    assert reciprocal_rank(ranks) == pytest.approx((1 + 1 / 3 + 1 / 2) / 4)
    assert recall_at([], 5) == 0.0


def test_accuracy_and_ratio_guard_zero_denominators():
    assert accuracy([True, False, True]) == pytest.approx(2 / 3)
    assert accuracy([]) == 0.0
    assert ratio(1, 4) == pytest.approx(0.25)
    assert ratio(1, 0) == 0.0


def test_select_threshold_prefers_current_defaults_on_a_tie():
    rows = [(0.80, 0.80, True), (0.20, 0.20, False)]

    selected = select_threshold(rows, preferred=(0.35, 0.30))

    assert selected is not None
    assert selected.confidence_threshold == pytest.approx(0.35)
    assert selected.coverage_threshold == pytest.approx(0.30)
    assert selected.balanced_accuracy == pytest.approx(1.0)
    assert selected.answerable_count == 1
    assert selected.unanswerable_count == 1


def test_select_threshold_without_preference_stays_tolerant():
    rows = [(0.80, 0.80, True), (0.20, 0.20, False)]

    selected = select_threshold(rows)

    assert selected is not None
    assert selected.confidence_threshold == pytest.approx(0.05)
    assert selected.coverage_threshold == pytest.approx(0.25)
    assert selected.balanced_accuracy == pytest.approx(1.0)


def test_select_threshold_returns_none_for_no_rows():
    assert select_threshold([]) is None


def test_select_exam_threshold_separates_real_and_false_matches():
    matched = [1.0, 1.0, 0.91]
    unmatched = [0.87, 0.0]

    selected = select_exam_threshold(matched, unmatched, preferred=0.90)

    assert selected is not None
    assert selected.threshold == pytest.approx(0.90)
    assert selected.matched_accepted == pytest.approx(1.0)
    assert selected.unmatched_rejected == pytest.approx(1.0)
    assert selected.balanced_accuracy == pytest.approx(1.0)


def test_select_exam_threshold_returns_none_for_no_scores():
    assert select_exam_threshold([], []) is None


# ---------------------------------------------------------------------------
# Gold-set loading and validation
# ---------------------------------------------------------------------------


def _base_gold() -> dict:
    return json.loads(GOLD.read_text(encoding="utf-8"))


def _write_gold(tmp_path: Path, data: dict) -> Path:
    path = tmp_path / "gold.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def test_gold_set_loads_with_expected_counts():
    gold = load_gold_set(GOLD)

    assert gold.version == 1
    assert gold.license == "CC0-1.0"
    assert len(gold.documents) == 4
    assert gold.block_count == 19
    assert len(gold.retrieval) == 16
    assert len(gold.unanswerable) == 6
    assert len(gold.exam) == 9
    assert any(item.requires_dense for item in gold.retrieval)
    assert any(not item.expect_match for item in gold.exam)


def test_gold_set_reports_missing_file(tmp_path: Path):
    with pytest.raises(GoldSetError, match="not found"):
        load_gold_set(tmp_path / "missing.json")


def test_gold_set_reports_invalid_json(tmp_path: Path):
    path = tmp_path / "broken.json"
    path.write_text("{not json", encoding="utf-8")

    with pytest.raises(GoldSetError, match="not valid JSON"):
        load_gold_set(path)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda data: data.__setitem__("version", 0), "version must be a positive integer"),
        (lambda data: data.__setitem__("documents", []), "documents must be a non-empty list"),
        (
            lambda data: data["documents"][0].__setitem__("language", "fr"),
            "language must be one of",
        ),
        (
            lambda data: data["documents"][0]["blocks"][0].__setitem__("kind", "image"),
            "kind must be one of",
        ),
        (
            lambda data: data["documents"][0]["blocks"][3]["metadata"].pop("answer"),
            "answer must be a non-empty string",
        ),
        (
            lambda data: data["documents"][0]["blocks"][3]["metadata"].__setitem__(
                "options", [{"label": "الف", "text": "تهران"}]
            ),
            "needs at least two options",
        ),
        (
            lambda data: data["retrieval"][0].__setitem__("document", "missing"),
            "does not exist",
        ),
        (
            lambda data: data["retrieval"][0].__setitem__("evidence", "کوتاه"),
            "too short",
        ),
        (
            lambda data: data["retrieval"][0].__setitem__("answer_terms", "not-a-list"),
            "answer_terms must be a list",
        ),
        (
            lambda data: data["unanswerable"][0].__setitem__(
                "id", data["retrieval"][0]["id"]
            ),
            "unique across all sections",
        ),
        (
            lambda data: data["exam"][0].__setitem__("format", "essay"),
            "must be one of",
        ),
        (
            lambda data: (
                data["retrieval"].clear(),
                data["unanswerable"].clear(),
                data["exam"].clear(),
            ),
            "no questions to evaluate",
        ),
    ],
)
def test_gold_set_rejects_inconsistent_data(tmp_path: Path, mutate, message: str):
    data = _base_gold()
    mutate(data)
    path = _write_gold(tmp_path, data)

    with pytest.raises(GoldSetError, match=message):
        load_gold_set(path)


def test_gold_set_rejects_duplicate_document_ids(tmp_path: Path):
    data = _base_gold()
    data["documents"].append(copy.deepcopy(data["documents"][0]))
    path = _write_gold(tmp_path, data)

    with pytest.raises(GoldSetError, match="is duplicated"):
        load_gold_set(path)


# ---------------------------------------------------------------------------
# Corpus construction and end-to-end harness
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_build_corpus_indexes_every_gold_block():
    gold = load_gold_set(GOLD)

    corpus = build_corpus(gold, embedding_backend=HashingEmbeddingBackend(64))

    assert len(corpus.documents) == 4
    assert corpus.chunk_count == 19
    assert len(corpus.document_ids) == 4
    assert Document.objects.filter(status=Document.Status.READY).count() == 4
    assert DocumentChunk.objects.filter(is_parent=False).count() == 19
    question_chunks = list(
        DocumentChunk.objects.filter(chunk_type=DocumentChunk.ChunkType.QUESTION)
    )
    assert len(question_chunks) == 7
    multiple_choice = next(
        chunk
        for chunk in question_chunks
        if chunk.metadata.get("question_format") == "multiple_choice"
    )
    assert multiple_choice.metadata["answer"]
    assert len(multiple_choice.metadata["options"]) >= 2


@pytest.mark.django_db
def test_run_evaluation_meets_the_baseline_with_deterministic_backends():
    report = run_evaluation(GOLD, options=EvaluationOptions())
    metrics = report.metrics()

    retrieval = metrics["retrieval"]
    assert retrieval["count"] == 14
    assert retrieval["skipped"] == 2
    assert retrieval["recall@3"] == pytest.approx(1.0)
    assert retrieval["recall@10"] == pytest.approx(1.0)
    assert retrieval["mrr"] >= 0.95
    assert retrieval["sufficient_rate"] == pytest.approx(1.0)
    assert retrieval["false_refusals"] == []

    assert metrics["unanswerable"]["refusal_rate"] == pytest.approx(1.0)
    assert metrics["unanswerable"]["false_accepts"] == []

    assert metrics["exam"]["accuracy"] == pytest.approx(1.0)
    assert metrics["exam"]["unmatched_accuracy"] == pytest.approx(1.0)
    assert metrics["exam"]["failures"] == []

    pipeline = metrics["pipeline"]
    assert pipeline["expected_count"] == 14
    assert pipeline["missing_count"] == 6
    assert pipeline["answered_rate"] == pytest.approx(1.0)
    assert pipeline["answer_terms_accuracy"] == pytest.approx(1.0)
    assert pipeline["citation_rate"] == pytest.approx(1.0)
    assert pipeline["quote_rate"] == pytest.approx(1.0)
    assert pipeline["missing_refusal_rate"] == pytest.approx(1.0)
    assert pipeline["false_accepts"] == []

    assert report.threshold is not None
    assert report.threshold.confidence_threshold == pytest.approx(0.35)
    assert report.threshold.coverage_threshold == pytest.approx(0.30)
    assert report.exam_threshold is not None
    assert report.exam_threshold.threshold == pytest.approx(0.90)


@pytest.mark.django_db
def test_report_is_json_serialisable_and_renders_sections():
    report = run_evaluation(GOLD, options=EvaluationOptions(tune=True))

    payload = report.as_dict()
    encoded = json.dumps(payload, ensure_ascii=False)
    decoded = json.loads(encoded)
    assert decoded["gold_set"]["documents"] == 4
    assert decoded["details"]["exam"]
    assert decoded["details"]["pipeline"]
    assert decoded["exam_threshold"]["balanced_accuracy"] == pytest.approx(1.0)

    markdown = report.render()
    assert "# Offline RAG evaluation" in markdown
    assert "## Retrieval" in markdown
    assert "## Refusal" in markdown
    assert "## Exam question bank" in markdown
    assert "## Threshold sweep" in markdown
    assert "keep the current defaults" in markdown


def test_evaluation_options_reject_unknown_backends():
    with pytest.raises(EvaluationError, match="unsupported embedding backend"):
        EvaluationOptions(embedding="cloud")
    with pytest.raises(EvaluationError, match="unsupported llm backend"):
        EvaluationOptions(llm="api")
    with pytest.raises(EvaluationError, match="top_k"):
        EvaluationOptions(top_k=0)


# ---------------------------------------------------------------------------
# CLI contract
# ---------------------------------------------------------------------------


def _cli_env() -> dict[str, str]:
    env = os.environ.copy()
    env["DJANGO_SETTINGS_MODULE"] = "config.settings.eval"
    env["PYTHONPATH"] = str(ROOT)
    return env


def test_eval_cli_emits_json_and_passes_quality_gates():
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "eval.py"),
            "--quiet",
            "--json",
            "-",
            "--check",
        ],
        cwd=ROOT,
        env=_cli_env(),
        capture_output=True,
        text=True,
        timeout=180,
    )

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["metrics"]["retrieval"]["count"] == 14
    assert payload["metrics"]["exam"]["unmatched_accuracy"] == pytest.approx(1.0)
    assert "[PASS] Missing-evidence refusal >= 0.90" in result.stderr


def test_eval_cli_fails_on_a_missing_gold_set(tmp_path: Path):
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "eval.py"),
            "--gold",
            str(tmp_path / "missing.json"),
            "--quiet",
        ],
        cwd=ROOT,
        env=_cli_env(),
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert result.returncode == 2
    assert "evaluation failed" in result.stderr
