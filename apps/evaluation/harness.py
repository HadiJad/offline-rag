"""Retrieval, refusal, exam and grounded-pipeline evaluation.

No model weights are required for the default run: the harness uses the
deterministic hashing embedding and heuristic reranker, and an oracle LLM that
only repeats the gold evidence it finds in the supplied context.  That measures
the pipeline, citation and verification machinery rather than the quality of a
specific GGUF.  Pass ``--embedding auto --reranker auto --llm auto`` on a host
with the real models to measure model-dependent quality.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from django.conf import settings

from apps.evaluation.datasets import (
    EvaluationCorpus,
    GoldSet,
    RetrievalItem,
    UnanswerableItem,
    build_corpus,
    load_gold_set,
)
from apps.evaluation.metrics import (
    ExamThresholdCandidate,
    ThresholdCandidate,
    accuracy,
    ratio,
    recall_at,
    reciprocal_rank,
    select_exam_threshold,
    select_threshold,
)
from apps.llm.base import (
    CancellationToken,
    ChatMessage,
    GenerationOptions,
    LLMBackend,
)
from apps.llm.registry import get_llm_backend
from apps.nlp.normalize import normalize_search_text
from apps.qa.exams import STATUS_NO_MATCH, answer_exam_question
from apps.qa.pipeline import QAPipeline
from apps.retrieval.embeddings import (
    EmbeddingBackend,
    EmbeddingUnavailableError,
    HashingEmbeddingBackend,
    resolve_embedding_backend,
)
from apps.retrieval.rerank import (
    HeuristicReranker,
    Reranker,
    RerankerUnavailableError,
    resolve_reranker,
)
from apps.retrieval.search import RetrievalFilters, SearchResponse, search_documents

RECALL_DEPTHS = (1, 3, 5, 10)
DEFAULT_RESULT_LIMIT = 10
_SOURCE_HEADER_RE = re.compile(r"^\[S(\d+)\][^\n]*$", re.MULTILINE)


class EvaluationError(RuntimeError):
    """The harness could not produce a meaningful report."""


@dataclass(frozen=True)
class EvaluationOptions:
    embedding: str = "hash"
    reranker: str = "heuristic"
    llm: str = "fake"
    top_k: int = 8
    hash_dimension: int = 384
    tune: bool = False

    def __post_init__(self) -> None:
        for name in ("embedding", "reranker", "llm"):
            value = getattr(self, name)
            if value not in {"hash", "heuristic", "fake", "auto", "none"}:
                raise EvaluationError(f"unsupported {name} backend: {value}")
        if self.embedding not in {"hash", "auto", "none"}:
            raise EvaluationError(f"unsupported embedding backend: {self.embedding}")
        if self.reranker not in {"heuristic", "auto", "none"}:
            raise EvaluationError(f"unsupported reranker backend: {self.reranker}")
        if self.llm not in {"fake", "auto", "none"}:
            raise EvaluationError(f"unsupported llm backend: {self.llm}")
        if int(self.top_k) < 1:
            raise EvaluationError("top_k must be at least 1")


class OracleGroundedBackend(LLMBackend):
    """Emit a grounded answer from the first context block containing the gold evidence.

    This is deliberately not a language model.  It makes citation/quote
    verification and end-to-end pipeline failures measurable without weights.
    If the evidence is absent from the supplied context it returns ``NOT_FOUND``.
    """

    def __init__(self, evidence: str, *, context_size: int = 8192) -> None:
        self.evidence = str(evidence or "").strip()
        self._context_size = max(512, int(context_size))

    @property
    def model_name(self) -> str:
        return "evaluation-oracle"

    @property
    def context_size(self) -> int:
        return self._context_size

    def count_tokens(self, text: str) -> int:
        return max(1, len(str(text or "")) // 3)

    def _source_for(self, prompt: str) -> int | None:
        if not self.evidence:
            return None
        normalized_evidence = normalize_search_text(self.evidence, strict=False)
        matches = list(_SOURCE_HEADER_RE.finditer(prompt))
        for index, match in enumerate(matches):
            start = match.end()
            end = matches[index + 1].start() if index + 1 < len(matches) else len(prompt)
            block = prompt[start:end]
            if normalized_evidence and normalized_evidence in normalize_search_text(
                block, strict=False
            ):
                return int(match.group(1))
        return None

    def generate(
        self,
        messages: Sequence[ChatMessage | dict[str, Any]],
        *,
        options: GenerationOptions | None = None,
        cancellation: CancellationToken | None = None,
    ) -> Iterator[str]:
        if cancellation is not None and cancellation.is_cancelled:
            return
        prompt = "\n".join(_message_content(message) for message in messages)
        source = self._source_for(prompt)
        if source is None:
            yield "NOT_FOUND"
            return
        quote = self.evidence.replace('"', "'")
        yield (
            "ANSWER:\n"
            f"{quote} [S{source}]\n"
            "SOURCES: "
            f"[S{source}]\n"
            "QUOTES:\n"
            f'[S{source}] "{quote}"'
        )


def _message_content(message: ChatMessage | dict[str, Any]) -> str:
    if isinstance(message, dict):
        return str(message.get("content", ""))
    return str(getattr(message, "content", ""))


class _ProbeBackend(LLMBackend):
    """Never answer; used only to prove the pipeline refuses before generation."""

    def __init__(self) -> None:
        self.calls = 0

    @property
    def model_name(self) -> str:
        return "evaluation-probe"

    @property
    def context_size(self) -> int:
        return 8192

    def generate(
        self,
        messages: Sequence[ChatMessage | dict[str, Any]],
        *,
        options: GenerationOptions | None = None,
        cancellation: CancellationToken | None = None,
    ) -> Iterator[str]:
        self.calls += 1
        yield "NOT_FOUND"


@dataclass
class ResolvedBackends:
    embedding: EmbeddingBackend | None = None
    reranker: Reranker | None = None
    llm: LLMBackend | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def semantic_dense(self) -> bool:
        return bool(
            self.embedding is not None
            and not self.embedding.model_name.startswith("hashing")
        )


def resolve_backends(options: EvaluationOptions) -> ResolvedBackends:
    resolved = ResolvedBackends()
    if options.embedding == "hash":
        resolved.embedding = HashingEmbeddingBackend(options.hash_dimension)
    elif options.embedding == "auto":
        try:
            resolved.embedding = resolve_embedding_backend()
        except (EmbeddingUnavailableError, ValueError) as exc:
            resolved.warnings.append(f"embedding_unavailable: {exc}")
        except Exception as exc:  # noqa: BLE001 - optional ML boundary
            resolved.warnings.append(f"embedding_failed: {exc}")

    if options.reranker == "heuristic":
        resolved.reranker = HeuristicReranker()
    elif options.reranker == "auto":
        try:
            resolved.reranker = resolve_reranker()
        except (RerankerUnavailableError, ValueError) as exc:
            resolved.warnings.append(f"reranker_unavailable: {exc}")
        except Exception as exc:  # noqa: BLE001 - optional ML boundary
            resolved.warnings.append(f"reranker_failed: {exc}")

    if options.llm == "fake":
        resolved.llm = OracleGroundedBackend("")
    elif options.llm == "auto":
        try:
            resolved.llm = get_llm_backend()
        except Exception as exc:  # noqa: BLE001 - optional model boundary
            resolved.warnings.append(f"llm_unavailable: {exc}")
    return resolved


def _retriever(
    backends: ResolvedBackends,
    *,
    default_top_k: int,
):
    use_dense = backends.embedding is not None
    use_rerank = backends.reranker is not None

    def retrieve(
        query: str,
        *,
        filters: RetrievalFilters | None = None,
        top_k: int | None = None,
        **_: Any,
    ) -> SearchResponse:
        return search_documents(
            query,
            filters=filters,
            top_k=top_k or default_top_k,
            embedding_backend=backends.embedding,
            reranker=backends.reranker,
            use_dense=use_dense,
            use_rerank=use_rerank,
        )

    return retrieve


@contextmanager
def _temporary_setting(name: str, value: Any):
    previous = getattr(settings, name, None)
    setattr(settings, name, value)
    try:
        yield
    finally:
        setattr(settings, name, previous)


def _normalized(value: str) -> str:
    return normalize_search_text(str(value or ""), strict=False)


def _evidence_rank(item: RetrievalItem, document_id: int, response: SearchResponse) -> int | None:
    evidence = _normalized(item.evidence)
    for hit in response.hits:
        if int(hit.document_id) != int(document_id):
            continue
        if evidence and evidence in _normalized(hit.text):
            return int(hit.rank)
    return None


def _coverage(response: SearchResponse) -> float:
    try:
        return float(response.stats.get("top_coverage", 0.0) or 0.0)
    except (TypeError, ValueError):
        return 0.0


@dataclass(frozen=True)
class RetrievalResult:
    id: str
    language: str
    question: str
    expected_document: str
    rank: int | None
    confidence: float
    coverage: float
    sufficient: bool
    refusal_reason: str
    mode: str
    requires_dense: bool
    skipped: bool = False
    skip_reason: str = ""

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "language": self.language,
            "question": self.question,
            "expected_document": self.expected_document,
            "rank": self.rank,
            "confidence": round(self.confidence, 4),
            "coverage": round(self.coverage, 4),
            "sufficient": self.sufficient,
            "refusal_reason": self.refusal_reason,
            "mode": self.mode,
            "requires_dense": self.requires_dense,
            "skipped": self.skipped,
            "skip_reason": self.skip_reason,
        }


@dataclass(frozen=True)
class UnanswerableResult:
    id: str
    language: str
    question: str
    refused: bool
    sufficient: bool
    confidence: float
    coverage: float
    refusal_reason: str

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "language": self.language,
            "question": self.question,
            "refused": self.refused,
            "sufficient": self.sufficient,
            "confidence": round(self.confidence, 4),
            "coverage": round(self.coverage, 4),
            "refusal_reason": self.refusal_reason,
        }


@dataclass(frozen=True)
class ExamResult:
    id: str
    language: str
    format: str
    question: str
    expect_match: bool
    status: str
    expected: str
    answer: str
    correct: bool
    match_kind: str = ""
    match_score: float = 0.0

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "language": self.language,
            "format": self.format,
            "question": self.question,
            "expect_match": self.expect_match,
            "status": self.status,
            "expected": self.expected,
            "answer": self.answer,
            "correct": self.correct,
            "match_kind": self.match_kind,
            "match_score": round(self.match_score, 4),
        }


@dataclass(frozen=True)
class PipelineResult:
    id: str
    language: str
    question: str
    status: str
    answered: bool
    answer_terms_ok: bool
    citations_ok: bool
    quotes_ok: bool
    refused: bool
    false_accept: bool
    expected_answer: bool = True
    skipped: bool = False
    skip_reason: str = ""
    warnings: tuple[str, ...] = ()

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "language": self.language,
            "question": self.question,
            "status": self.status,
            "answered": self.answered,
            "answer_terms_ok": self.answer_terms_ok,
            "citations_ok": self.citations_ok,
            "quotes_ok": self.quotes_ok,
            "refused": self.refused,
            "false_accept": self.false_accept,
            "expected_answer": self.expected_answer,
            "skipped": self.skipped,
            "skip_reason": self.skip_reason,
            "warnings": list(self.warnings),
        }


@dataclass
class EvaluationReport:
    gold: GoldSet
    options: EvaluationOptions
    backends: ResolvedBackends
    corpus: EvaluationCorpus
    retrieval: list[RetrievalResult]
    unanswerable: list[UnanswerableResult]
    exam: list[ExamResult]
    pipeline: list[PipelineResult]
    threshold: ThresholdCandidate | None
    defaults: dict
    exam_threshold: ExamThresholdCandidate | None = None

    # ------------------------------------------------------------------
    # Aggregation
    # ------------------------------------------------------------------
    @property
    def active_retrieval(self) -> list[RetrievalResult]:
        return [item for item in self.retrieval if not item.skipped]

    @property
    def active_pipeline(self) -> list[PipelineResult]:
        return [item for item in self.pipeline if not item.skipped]

    def metrics(self) -> dict:
        retrieval = self.active_retrieval
        ranks = [item.rank for item in retrieval]
        by_language: dict[str, dict] = {}
        for language in sorted({item.language for item in retrieval}):
            rows = [item for item in retrieval if item.language == language]
            by_language[language] = _retrieval_metrics([item.rank for item in rows], rows)
        pipeline = self.active_pipeline
        expected_pipeline = [item for item in pipeline if item.expected_answer]
        refusal_pipeline = [item for item in pipeline if not item.expected_answer]
        answered = [item for item in expected_pipeline if item.answered]
        exam_matched = [item for item in self.exam if item.expect_match]
        exam_unmatched = [item for item in self.exam if not item.expect_match]
        by_format: dict[str, dict] = {}
        for question_format in sorted({item.format for item in exam_matched}):
            rows = [item for item in exam_matched if item.format == question_format]
            by_format[question_format] = {
                "count": len(rows),
                "accuracy": round(accuracy([item.correct for item in rows]), 4),
            }
        return {
            "retrieval": {
                **_retrieval_metrics(ranks, retrieval),
                "count": len(retrieval),
                "skipped": len(self.retrieval) - len(retrieval),
                "by_language": by_language,
                "false_refusals": [
                    item.id for item in retrieval if not item.sufficient
                ],
            },
            "unanswerable": {
                "count": len(self.unanswerable),
                "refused": sum(1 for item in self.unanswerable if item.refused),
                "refusal_rate": round(
                    accuracy([item.refused for item in self.unanswerable]), 4
                ),
                "false_accepts": [
                    item.id for item in self.unanswerable if item.sufficient
                ],
            },
            "exam": {
                "count": len(exam_matched),
                "accuracy": round(accuracy([item.correct for item in exam_matched]), 4),
                "by_format": by_format,
                "unmatched_count": len(exam_unmatched),
                "unmatched_accuracy": round(
                    accuracy([item.correct for item in exam_unmatched]), 4
                ),
                "failures": [item.id for item in exam_matched if not item.correct],
            },
            "pipeline": {
                "count": len(pipeline),
                "expected_count": len(expected_pipeline),
                "missing_count": len(refusal_pipeline),
                "answered": len(answered),
                "answered_rate": round(ratio(len(answered), len(expected_pipeline)), 4),
                "answer_terms_accuracy": round(
                    accuracy([item.answer_terms_ok for item in answered]), 4
                ),
                "citation_rate": round(
                    accuracy([item.citations_ok for item in answered]), 4
                ),
                "quote_rate": round(accuracy([item.quotes_ok for item in answered]), 4),
                "missing_refusal_rate": round(
                    accuracy([item.refused for item in refusal_pipeline]), 4
                ),
                "false_accepts": [
                    item.id for item in refusal_pipeline if item.false_accept
                ],
                "skipped": len(self.pipeline) - len(pipeline),
            },
        }

    def as_dict(self) -> dict:
        return {
            "gold_set": {
                "path": str(self.gold.source_path or ""),
                "version": self.gold.version,
                "license": self.gold.license,
                "description": self.gold.description,
                "documents": len(self.gold.documents),
                "blocks": self.gold.block_count,
            },
            "options": {
                "embedding": self.options.embedding,
                "reranker": self.options.reranker,
                "llm": self.options.llm,
                "top_k": self.options.top_k,
                "hash_dimension": self.options.hash_dimension,
                "tune": self.options.tune,
            },
            "backends": {
                "embedding": (
                    self.backends.embedding.model_name
                    if self.backends.embedding is not None
                    else ""
                ),
                "reranker": (
                    self.backends.reranker.model_name
                    if self.backends.reranker is not None
                    else ""
                ),
                "llm": (
                    self.backends.llm.model_name
                    if self.backends.llm is not None
                    else ""
                ),
                "semantic_dense": self.backends.semantic_dense,
                "warnings": list(self.backends.warnings),
            },
            "corpus": {
                "documents": len(self.corpus.documents),
                "chunks": self.corpus.chunk_count,
            },
            "defaults": dict(self.defaults),
            "threshold": self.threshold.as_dict() if self.threshold else None,
            "exam_threshold": (
                self.exam_threshold.as_dict() if self.exam_threshold else None
            ),
            "metrics": self.metrics(),
            "details": {
                "retrieval": [item.as_dict() for item in self.retrieval],
                "unanswerable": [item.as_dict() for item in self.unanswerable],
                "exam": [item.as_dict() for item in self.exam],
                "pipeline": [item.as_dict() for item in self.pipeline],
            },
        }

    def render(self) -> str:
        metrics = self.metrics()
        retrieval = metrics["retrieval"]
        lines = [
            "# Offline RAG evaluation",
            "",
            f"- Gold set: `{self.gold.source_path or 'in-memory'}` "
            f"(version {self.gold.version}, {self.gold.license})",
            f"- Corpus: {len(self.corpus.documents)} documents, "
            f"{self.corpus.chunk_count} chunks",
            f"- Embedding: `{self.backends.embedding.model_name if self.backends.embedding else 'none'}`",
            f"- Reranker: `{self.backends.reranker.model_name if self.backends.reranker else 'none'}`",
            f"- LLM: `{self.backends.llm.model_name if self.backends.llm else 'none'}`",
            "",
            "## Retrieval",
            "",
            "| Metric | Value |",
            "|---|---|",
        ]
        for depth in RECALL_DEPTHS:
            lines.append(
                f"| Recall@{depth} | {retrieval[f'recall@{depth}']:.2%} |"
            )
        lines.extend(
            [
                f"| MRR | {retrieval['mrr']:.4f} |",
                f"| Answerable sufficient | {retrieval['sufficient_rate']:.2%} |",
                f"| Items (skipped) | {retrieval['count']} ({retrieval['skipped']}) |",
                "",
                "## Refusal",
                "",
                f"- Answerable refused: **{len(retrieval['false_refusals'])}** "
                f"({', '.join(retrieval['false_refusals']) or 'none'})",
                f"- Unanswerable refused: **{metrics['unanswerable']['refusal_rate']:.2%}** "
                f"({metrics['unanswerable']['refused']}/{metrics['unanswerable']['count']})",
                f"- Unanswerable false accepts: "
                f"{', '.join(metrics['unanswerable']['false_accepts']) or 'none'}",
                "",
                "## Exam question bank",
                "",
                f"- Accuracy: **{metrics['exam']['accuracy']:.2%}** "
                f"({metrics['exam']['count']} questions)",
                f"- Unmatched rejection accuracy: "
                f"**{metrics['exam']['unmatched_accuracy']:.2%}** "
                f"({metrics['exam']['unmatched_count']} probes)",
            ]
        )
        for question_format, row in metrics["exam"]["by_format"].items():
            lines.append(
                f"- `{question_format}`: {row['accuracy']:.2%} ({row['count']})"
            )
        if self.options.tune and self.exam_threshold is not None:
            exam_threshold = self.exam_threshold
            current = self.defaults.get("exam_match_threshold")
            keeps_current = (
                current is not None
                and abs(exam_threshold.threshold - float(current)) < 1e-9
            )
            lines.extend(
                [
                    f"- Current match threshold: {current}",
                    f"- Best on this set: {exam_threshold.threshold:.2f} "
                    f"(balanced accuracy {exam_threshold.balanced_accuracy:.2%}; "
                    f"matched accepted {exam_threshold.matched_accepted:.2%}, "
                    f"unmatched rejected "
                    f"{exam_threshold.unmatched_rejected:.2%})",
                    "- Recommendation: "
                    + (
                        "keep the current match threshold."
                        if keeps_current
                        else "consider the best threshold above, but confirm it on "
                        "a larger question bank before changing the default."
                    ),
                ]
            )
        lines.extend(
            [
                "",
                "## Grounded pipeline (fake oracle unless `--llm auto`)",
                "",
                f"- Answered: **{metrics['pipeline']['answered_rate']:.2%}** "
                f"({metrics['pipeline']['answered']}/"
                f"{metrics['pipeline']['expected_count']}; "
                f"{metrics['pipeline']['skipped']} skipped)",
                f"- Answer-term accuracy: {metrics['pipeline']['answer_terms_accuracy']:.2%}",
                f"- Citation validity: {metrics['pipeline']['citation_rate']:.2%}",
                f"- Quote-in-source validity: {metrics['pipeline']['quote_rate']:.2%}",
                f"- Missing-evidence refusal rate: "
                f"{metrics['pipeline']['missing_refusal_rate']:.2%} "
                f"({metrics['pipeline']['missing_count']} probes)",
                f"- Retrieval false accepts in missing cases: "
                f"{', '.join(metrics['pipeline']['false_accepts']) or 'none'}",
            ]
        )
        if self.options.tune and self.threshold is not None:
            threshold = self.threshold
            default_confidence = self.defaults["confidence_threshold"]
            default_coverage = self.defaults["min_coverage"]
            keeps_defaults = (
                abs(threshold.confidence_threshold - default_confidence) < 1e-9
                and abs(threshold.coverage_threshold - default_coverage) < 1e-9
            )
            lines.extend(
                [
                    "",
                    "## Threshold sweep",
                    "",
                    f"- Current defaults: confidence "
                    f"{default_confidence}, min coverage {default_coverage}",
                    f"- Best on this set: confidence "
                    f"{threshold.confidence_threshold:.2f}, min coverage "
                    f"{threshold.coverage_threshold:.2f}",
                    f"- Balanced accuracy {threshold.balanced_accuracy:.2%} "
                    f"(answerable {threshold.answerable_answered:.2%}, "
                    f"unanswerable {threshold.unanswerable_refused:.2%})",
                    "- Recommendation: "
                    + (
                        "keep the current defaults; they already reach the best "
                        "score on this gold set."
                        if keeps_defaults
                        else "consider the best pair above, but confirm it on a "
                        "larger set before changing the defaults."
                    ),
                ]
            )
        if self.backends.warnings:
            lines.extend(["", "## Warnings", ""])
            lines.extend(f"- {warning}" for warning in self.backends.warnings)
        skipped = [item for item in self.retrieval if item.skipped]
        if skipped:
            lines.extend(["", "## Skipped probes", ""])
            lines.extend(
                f"- `{item.id}`: {item.skip_reason or 'backend unavailable'}"
                for item in skipped
            )
        return "\n".join(lines) + "\n"


def _retrieval_metrics(ranks: Sequence[int | None], rows: Sequence[RetrievalResult]) -> dict:
    result = {f"recall@{depth}": round(recall_at(ranks, depth), 4) for depth in RECALL_DEPTHS}
    result["mrr"] = round(reciprocal_rank(ranks), 4)
    result["sufficient_rate"] = round(
        accuracy([item.sufficient for item in rows]), 4
    ) if rows else 0.0
    return result


def _selected_labels(exam_answer) -> list[str]:
    labels = [str(option.label) for option in exam_answer.options if option.selected]
    return [_normalized(label) for label in labels]


def _expected_labels(value: str) -> list[str]:
    parts = re.split(r"[,،;؛+]+", str(value or ""))
    normalized = [_normalized(part) for part in parts if part.strip()]
    return normalized or [_normalized(value)]


def _exam_correct(item, exam_answer, *, expect_match: bool) -> bool:
    if not expect_match:
        return exam_answer.status == STATUS_NO_MATCH
    if not exam_answer.answered:
        return False
    if item.format == "multiple_choice":
        return _selected_labels(exam_answer) == _expected_labels(item.expected)
    if item.format == "true_false":
        return _normalized(exam_answer.verdict or "") == _normalized(item.expected)
    return _normalized(item.expected) in _normalized(exam_answer.answer)


def _exam_answer_text(exam_answer) -> str:
    if exam_answer.options:
        return ", ".join(
            option.label for option in exam_answer.options if option.selected
        ) or exam_answer.answer
    return exam_answer.verdict or exam_answer.answer


def _pipeline_checks(item, result) -> tuple[bool, bool, bool, bool]:
    answered = result.status == "answered"
    terms = tuple(getattr(item, "answer_terms", ()) or ())
    answer_ok = (
        bool(terms)
        and all(_normalized(term) in _normalized(result.answer) for term in terms)
    ) if answered else False
    citations_ok = False
    quotes_ok = False
    if answered:
        citations = [citation for citation in result.citations if citation.get("quote")]
        citations_ok = bool(citations)
        sources = {
            int(source.get("source_index", 0)): str(source.get("text", ""))
            for source in result.sources
        }
        quotes_ok = citations_ok
        for citation in citations:
            try:
                index = int(citation.get("source_index", 0))
            except (TypeError, ValueError):
                quotes_ok = False
                break
            quote = _normalized(citation.get("quote", ""))
            source = _normalized(sources.get(index, ""))
            if not quote or quote not in source:
                quotes_ok = False
                break
    return answered, answer_ok, citations_ok, quotes_ok


def _retrieval_item(
    item: RetrievalItem,
    corpus: EvaluationCorpus,
    retrieve,
    *,
    semantic_dense: bool,
    top_k: int,
) -> RetrievalResult:
    document = corpus.documents[item.document]
    if item.requires_dense and not semantic_dense:
        return RetrievalResult(
            id=item.id,
            language=item.language,
            question=item.question,
            expected_document=item.document,
            rank=None,
            confidence=0.0,
            coverage=0.0,
            sufficient=False,
            refusal_reason="",
            mode="skipped",
            requires_dense=True,
            skipped=True,
            skip_reason="requires a semantic dense embedding model",
        )
    response = retrieve(
        item.question,
        filters=RetrievalFilters(document_ids=corpus.document_ids),
        top_k=max(DEFAULT_RESULT_LIMIT, top_k),
    )
    rank = _evidence_rank(item, document.pk, response)
    return RetrievalResult(
        id=item.id,
        language=item.language,
        question=item.question,
        expected_document=item.document,
        rank=rank,
        confidence=float(response.confidence),
        coverage=_coverage(response),
        sufficient=bool(response.evidence_sufficient),
        refusal_reason=response.refusal_reason,
        mode=response.mode,
        requires_dense=item.requires_dense,
    )


def _unanswerable_item(item: UnanswerableItem, corpus: EvaluationCorpus, retrieve) -> UnanswerableResult:
    response = retrieve(
        item.question,
        filters=RetrievalFilters(document_ids=corpus.document_ids),
        top_k=DEFAULT_RESULT_LIMIT,
    )
    return UnanswerableResult(
        id=item.id,
        language=item.language,
        question=item.question,
        refused=not response.evidence_sufficient,
        sufficient=bool(response.evidence_sufficient),
        confidence=float(response.confidence),
        coverage=_coverage(response),
        refusal_reason=response.refusal_reason,
    )


def _exam_item(item, corpus: EvaluationCorpus, retrieve) -> ExamResult:
    answer = answer_exam_question(
        item.question,
        filters=RetrievalFilters(document_ids=corpus.document_ids),
        retriever=retrieve,
    )
    return ExamResult(
        id=item.id,
        language=item.language,
        format=item.format,
        question=item.question,
        expect_match=item.expect_match,
        status=answer.status,
        expected=item.expected,
        answer=_exam_answer_text(answer),
        correct=_exam_correct(item, answer, expect_match=item.expect_match),
        match_kind=answer.match_kind,
        match_score=float(answer.match_score),
    )


def _pipeline_item(
    item,
    corpus: EvaluationCorpus,
    retrieve,
    backends: ResolvedBackends,
    *,
    options: EvaluationOptions,
    semantic_dense: bool,
    expected_answer: bool,
) -> PipelineResult:
    requires_dense = bool(getattr(item, "requires_dense", False))
    if requires_dense and not semantic_dense:
        return PipelineResult(
            id=item.id,
            language=item.language,
            question=item.question,
            status="skipped",
            answered=False,
            answer_terms_ok=False,
            citations_ok=False,
            quotes_ok=False,
            refused=False,
            false_accept=False,
            expected_answer=expected_answer,
            skipped=True,
            skip_reason="requires a semantic dense embedding model",
        )
    if backends.llm is None:
        return PipelineResult(
            id=item.id,
            language=item.language,
            question=item.question,
            status="skipped",
            answered=False,
            answer_terms_ok=False,
            citations_ok=False,
            quotes_ok=False,
            refused=False,
            false_accept=False,
            expected_answer=expected_answer,
            skipped=True,
            skip_reason="no LLM backend",
        )
    if options.llm == "fake" and expected_answer:
        backend: LLMBackend = OracleGroundedBackend(item.evidence)
    elif options.llm == "fake":
        backend = _ProbeBackend()
    else:
        backend = backends.llm
    pipeline = QAPipeline(
        backend=backend,
        retriever=retrieve,
        exam_retriever=retrieve,
        top_k=options.top_k,
    )
    with _temporary_setting("QA_EXAM_ENABLED", False):
        result = pipeline.answer(
            item.question,
            filters=RetrievalFilters(document_ids=corpus.document_ids),
            persist=False,
            use_history=False,
        )
    answered, answer_ok, citations_ok, quotes_ok = _pipeline_checks(item, result)
    retrieval_summary = result.retrieval if isinstance(result.retrieval, dict) else {}
    false_accept = bool(retrieval_summary.get("evidence_sufficient")) and not expected_answer
    return PipelineResult(
        id=item.id,
        language=item.language,
        question=item.question,
        status=result.status,
        answered=answered,
        answer_terms_ok=answer_ok,
        citations_ok=citations_ok,
        quotes_ok=quotes_ok,
        refused=result.status == "refused",
        false_accept=false_accept,
        expected_answer=expected_answer,
        warnings=tuple(result.warnings),
    )


def run_evaluation(
    gold_path: str | Path,
    *,
    options: EvaluationOptions | None = None,
) -> EvaluationReport:
    """Load the gold set, build an isolated corpus and measure everything."""

    options = options or EvaluationOptions()
    gold = load_gold_set(gold_path)
    backends = resolve_backends(options)
    corpus = build_corpus(gold, embedding_backend=backends.embedding)
    retrieve = _retriever(backends, default_top_k=options.top_k)
    semantic_dense = backends.semantic_dense

    retrieval = [
        _retrieval_item(
            item,
            corpus,
            retrieve,
            semantic_dense=semantic_dense,
            top_k=options.top_k,
        )
        for item in gold.retrieval
    ]
    unanswerable = [
        _unanswerable_item(item, corpus, retrieve) for item in gold.unanswerable
    ]
    exam = [_exam_item(item, corpus, retrieve) for item in gold.exam]
    pipeline = [
        _pipeline_item(
            item,
            corpus,
            retrieve,
            backends,
            options=options,
            semantic_dense=semantic_dense,
            expected_answer=True,
        )
        for item in gold.retrieval
    ]
    pipeline.extend(
        _pipeline_item(
            item,
            corpus,
            retrieve,
            backends,
            options=options,
            semantic_dense=semantic_dense,
            expected_answer=False,
        )
        for item in gold.unanswerable
    )

    rows = [
        (item.confidence, item.coverage, True)
        for item in retrieval
        if not item.skipped
    ] + [
        (item.confidence, item.coverage, False) for item in unanswerable
    ]
    defaults = {
        "confidence_threshold": float(
            getattr(settings, "RETRIEVAL_CONFIDENCE_THRESHOLD", 0.35)
        ),
        "min_coverage": float(getattr(settings, "RETRIEVAL_MIN_COVERAGE", 0.30)),
        "min_hits": int(getattr(settings, "RETRIEVAL_MIN_HITS", 1)),
        "exam_match_threshold": float(
            getattr(settings, "QA_EXAM_MATCH_THRESHOLD", 0.90)
        ),
    }
    threshold = select_threshold(
        rows,
        preferred=(
            defaults["confidence_threshold"],
            defaults["min_coverage"],
        ),
    )
    exam_threshold = select_exam_threshold(
        [item.match_score for item in exam if item.expect_match],
        [item.match_score for item in exam if not item.expect_match],
        preferred=defaults["exam_match_threshold"],
    )
    return EvaluationReport(
        gold=gold,
        options=options,
        backends=backends,
        corpus=corpus,
        retrieval=retrieval,
        unanswerable=unanswerable,
        exam=exam,
        pipeline=pipeline,
        threshold=threshold,
        defaults=defaults,
        exam_threshold=exam_threshold,
    )


__all__ = [
    "EvaluationError",
    "EvaluationOptions",
    "EvaluationReport",
    "ExamResult",
    "OracleGroundedBackend",
    "PipelineResult",
    "ResolvedBackends",
    "RetrievalResult",
    "UnanswerableResult",
    "resolve_backends",
    "run_evaluation",
]
