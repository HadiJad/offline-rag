"""Small, dependency-free metrics used by the evaluation harness.

Keeping these functions pure makes the scoring rules reviewable and lets the
test-suite check them independently of Django, retrieval or a model runtime.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass


def mean(values: Sequence[float]) -> float:
    """Arithmetic mean, or ``0.0`` for an empty sequence."""

    return sum(float(value) for value in values) / len(values) if values else 0.0


def ratio(numerator: int | float, denominator: int | float) -> float:
    """Guard against zero denominators in rate calculations."""

    return float(numerator) / float(denominator) if denominator else 0.0


def recall_at(ranks: Sequence[int | None], k: int) -> float:
    """Fraction of items whose first relevant hit is within the first ``k``."""

    if not ranks:
        return 0.0
    limit = max(1, int(k))
    return ratio(sum(1 for rank in ranks if rank is not None and rank <= limit), len(ranks))


def reciprocal_rank(ranks: Sequence[int | None]) -> float:
    """Mean reciprocal rank of the first relevant hit (``0`` when absent)."""

    return mean([1.0 / rank if rank else 0.0 for rank in ranks])


def accuracy(flags: Sequence[bool]) -> float:
    """Simple proportion of true flags."""

    return ratio(sum(1 for flag in flags if flag), len(flags))


@dataclass(frozen=True)
class ThresholdCandidate:
    """Measured behaviour of one ``(confidence, coverage)`` refusal threshold."""

    confidence_threshold: float
    coverage_threshold: float
    answerable_answered: float
    unanswerable_refused: float
    balanced_accuracy: float
    answerable_count: int
    unanswerable_count: int

    def as_dict(self) -> dict:
        return {
            "confidence_threshold": round(self.confidence_threshold, 4),
            "coverage_threshold": round(self.coverage_threshold, 4),
            "answerable_answered": round(self.answerable_answered, 4),
            "unanswerable_refused": round(self.unanswerable_refused, 4),
            "balanced_accuracy": round(self.balanced_accuracy, 4),
            "answerable_count": self.answerable_count,
            "unanswerable_count": self.unanswerable_count,
        }


def select_threshold(
    rows: Sequence[tuple[float, float, bool]],
    *,
    confidence_values: Sequence[float] | None = None,
    coverage_values: Sequence[float] | None = None,
    preferred: tuple[float, float] | None = None,
) -> ThresholdCandidate | None:
    """Pick the threshold pair with the best balanced refusal accuracy.

    ``rows`` contains ``(confidence, top_coverage, is_answerable)`` for every
    retrieval probe.  A probe is considered answered when both its confidence
    and its top-chunk coverage reach the candidate thresholds.  Answerable
    probes should be answered and unanswerable probes should be refused, so the
    score is the mean of those two rates.

    On a tie, the preferred threshold pair (normally the current defaults) wins
    so a small gold set does not justify gratuitous strictness.  Without a
    preference the lower-confidence candidate wins, which keeps paraphrase
    tolerance.
    """

    if not rows:
        return None
    confidences = list(confidence_values) if confidence_values is not None else [
        round(index * 0.05, 2) for index in range(1, 20)
    ]
    coverages = list(coverage_values) if coverage_values is not None else [
        round(index * 0.05, 2) for index in range(0, 19)
    ]
    total_answerable = sum(1 for _, _, answerable in rows if answerable)
    total_unanswerable = len(rows) - total_answerable
    best: ThresholdCandidate | None = None
    for confidence_threshold in confidences:
        for coverage_threshold in coverages:
            answered_answerable = 0
            refused_unanswerable = 0
            for confidence, coverage, answerable in rows:
                sufficient = (
                    float(confidence) >= confidence_threshold
                    and float(coverage) >= coverage_threshold
                )
                if answerable and sufficient:
                    answered_answerable += 1
                elif not answerable and not sufficient:
                    refused_unanswerable += 1
            answerable_rate = ratio(answered_answerable, total_answerable)
            unanswerable_rate = ratio(refused_unanswerable, total_unanswerable)
            if total_answerable and total_unanswerable:
                balanced = (answerable_rate + unanswerable_rate) / 2.0
            elif total_unanswerable:
                balanced = unanswerable_rate
            else:
                balanced = answerable_rate
            candidate = ThresholdCandidate(
                confidence_threshold=float(confidence_threshold),
                coverage_threshold=float(coverage_threshold),
                answerable_answered=answerable_rate,
                unanswerable_refused=unanswerable_rate,
                balanced_accuracy=balanced,
                answerable_count=total_answerable,
                unanswerable_count=total_unanswerable,
            )
            def tie_break(value: ThresholdCandidate) -> tuple:
                if preferred is None:
                    return (
                        value.balanced_accuracy,
                        value.answerable_answered,
                        -value.confidence_threshold,
                        -value.coverage_threshold,
                    )
                distance = abs(value.confidence_threshold - preferred[0]) + abs(
                    value.coverage_threshold - preferred[1]
                )
                return (
                    value.balanced_accuracy,
                    value.answerable_answered,
                    -distance,
                )

            if best is None or tie_break(candidate) > tie_break(best):
                best = candidate
    return best


@dataclass(frozen=True)
class ExamThresholdCandidate:
    """Measured behaviour of one exam question-match threshold."""

    threshold: float
    matched_accepted: float
    unmatched_rejected: float
    balanced_accuracy: float
    matched_count: int
    unmatched_count: int

    def as_dict(self) -> dict:
        return {
            "threshold": round(self.threshold, 4),
            "matched_accepted": round(self.matched_accepted, 4),
            "unmatched_rejected": round(self.unmatched_rejected, 4),
            "balanced_accuracy": round(self.balanced_accuracy, 4),
            "matched_count": self.matched_count,
            "unmatched_count": self.unmatched_count,
        }


def select_exam_threshold(
    matched_scores: Sequence[float],
    unmatched_scores: Sequence[float],
    *,
    preferred: float | None = None,
    step: float = 0.01,
    minimum: float = 0.50,
    maximum: float = 1.00,
) -> ExamThresholdCandidate | None:
    """Pick the fuzzy-match threshold that separates real from false matches.

    ``matched_scores`` are the similarity scores of expected matches that were
    found (exact normalized matches should be excluded by the caller because
    they bypass the threshold).  ``unmatched_scores`` are the scores of probes
    that must *not* match.  A threshold accepts a probe when ``score >=
    threshold``.  The score is the mean of the accepted-matched and
    rejected-unmatched rates; on a tie the preferred (current) threshold wins,
    then the lower threshold, which is more tolerant of paraphrases.
    """

    if not matched_scores and not unmatched_scores:
        return None
    step = max(0.001, float(step))
    low = max(0.0, float(minimum))
    high = min(1.0, float(maximum))
    if high < low:
        low, high = high, low
    candidates: list[float] = []
    value = low
    while value <= high + 1e-9:
        candidates.append(round(value, 4))
        value += step
    if not candidates:
        candidates = [round(low, 4)]
    matched_total = len(matched_scores)
    unmatched_total = len(unmatched_scores)
    best: ExamThresholdCandidate | None = None
    for threshold in candidates:
        accepted = sum(1 for score in matched_scores if float(score) >= threshold)
        rejected = sum(1 for score in unmatched_scores if float(score) < threshold)
        matched_rate = ratio(accepted, matched_total)
        unmatched_rate = ratio(rejected, unmatched_total)
        if matched_total and unmatched_total:
            balanced = (matched_rate + unmatched_rate) / 2.0
        elif unmatched_total:
            balanced = unmatched_rate
        else:
            balanced = matched_rate
        candidate = ExamThresholdCandidate(
            threshold=threshold,
            matched_accepted=matched_rate,
            unmatched_rejected=unmatched_rate,
            balanced_accuracy=balanced,
            matched_count=matched_total,
            unmatched_count=unmatched_total,
        )

        def tie_break(item: ExamThresholdCandidate) -> tuple:
            distance = (
                abs(item.threshold - preferred) if preferred is not None else 0.0
            )
            return (
                item.balanced_accuracy,
                item.matched_accepted,
                -distance,
                -item.threshold,
            )

        if best is None or tie_break(candidate) > tie_break(best):
            best = candidate
    return best


__all__ = [
    "ExamThresholdCandidate",
    "ThresholdCandidate",
    "accuracy",
    "mean",
    "ratio",
    "recall_at",
    "reciprocal_rank",
    "select_exam_threshold",
    "select_threshold",
]
