"""Weighted ingestion progress and ETA.

The UI must never show 100% before indexing is truly finished.  Stages have
fixed weights that sum to 100, and progress is monotonic per job.  A stage can
be marked complete immediately when it does not apply (for example a text file
that needs no OCR), which keeps the bar truthful without pretending work
happened.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass

from django.utils import timezone

from apps.documents.models import Document
from apps.ingestion.models import IngestionJob

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Stage:
    key: str
    weight: int
    label_en: str
    label_fa: str
    label_ar: str = ""


STAGES: tuple[Stage, ...] = (
    Stage("upload", 5, "Upload and validation", "بارگذاری و اعتبارسنجی", "الرفع والتحقق"),
    Stage("extract", 20, "Extracting text", "استخراج متن", "استخراج النص"),
    Stage("ocr", 30, "Running OCR", "اجرای OCR", "تشغیل OCR"),
    Stage(
        "normalize",
        5,
        "Cleaning and normalization",
        "پاک‌سازی و نرمال‌سازی",
        "التنظيف والتطبيع",
    ),
    Stage("chunk", 5, "Chunking", "قطعه‌بندی", "التقطيع"),
    Stage("embed", 25, "Creating embeddings", "ساخت امبدینگ", "إنشاء التضمينات"),
    Stage("index", 10, "Building indexes", "ساخت نمایه‌ها", "بناء الفهارس"),
)

STAGE_MAP = {stage.key: stage for stage in STAGES}
_STAGE_ORDER = {stage.key: index for index, stage in enumerate(STAGES)}


def _stage_before(key: str) -> int:
    index = _STAGE_ORDER.get(key)
    if index is None:
        raise KeyError(f"Unknown ingestion stage: {key!r}")
    return sum(stage.weight for stage in STAGES[:index])


def progress_for(stage: str, fraction: float = 1.0) -> int:
    """Progress after completing ``fraction`` of ``stage`` (0–1)."""

    stage_def = STAGE_MAP.get(stage)
    if stage_def is None:
        raise KeyError(f"Unknown ingestion stage: {stage!r}")
    fraction = max(0.0, min(1.0, float(fraction)))
    value = _stage_before(stage) + stage_def.weight * fraction
    return max(0, min(100, int(round(value))))


def stage_label(stage: str) -> dict[str, str]:
    stage_def = STAGE_MAP.get(stage)
    if stage_def is None:
        label = stage.replace("_", " ").title()
        return {"key": stage, "en": label, "fa": stage, "ar": label}
    return {
        "key": stage_def.key,
        "en": stage_def.label_en,
        "fa": stage_def.label_fa,
        "ar": stage_def.label_ar or stage_def.label_en,
    }


DOCUMENT_STATUS_BY_STAGE = {
    "upload": Document.Status.UPLOADED,
    "extract": Document.Status.EXTRACTING,
    "ocr": Document.Status.OCR,
    "normalize": Document.Status.CHUNKING,
    "chunk": Document.Status.CHUNKING,
    "embed": Document.Status.EMBEDDING,
    "index": Document.Status.INDEXING,
    "ready": Document.Status.READY,
}


def _document_status(stage: str, current: str) -> str:
    mapped = DOCUMENT_STATUS_BY_STAGE.get(stage)
    if mapped is None:
        return current
    # Never move a completed document backwards when a late update arrives.
    if current == Document.Status.READY and mapped != Document.Status.READY:
        return current
    return mapped


class ProgressTracker:
    """Monotonic progress + ETA writer for one job/document pair."""

    def __init__(
        self,
        job: IngestionJob,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.job = job
        self.document = job.document
        self.clock = clock
        self.started = clock()
        self.progress = max(int(job.progress or 0), int(self.document.progress or 0))
        self.stage = job.stage or "queued"

    def update(
        self,
        stage: str,
        fraction: float = 1.0,
        *,
        message: str = "",
        save: bool = True,
    ) -> int:
        value = max(self.progress, progress_for(stage, fraction))
        self.progress = value
        self.stage = stage
        eta = self._eta(value)
        if save:
            self.job.progress = value
            self.job.stage = stage
            self.job.eta_seconds = eta
            self.job.heartbeat_at = timezone.now()
            self.job.save(
                update_fields=[
                    "progress",
                    "stage",
                    "eta_seconds",
                    "heartbeat_at",
                    "updated_at",
                ]
            )
            self.document.progress = value
            self.document.stage = stage
            self.document.status = _document_status(stage, self.document.status)
            self.document.save(
                update_fields=["progress", "stage", "status", "updated_at"]
            )
        if message:
            logger.info("Document %s: %s (%s%%)", self.document.pk, message, value)
        return value

    def complete(self, stage: str, *, message: str = "") -> int:
        return self.update(stage, 1.0, message=message)

    def finish(self, progress: int = 100, stage: str = "ready") -> int:
        self.progress = max(self.progress, min(100, int(progress)))
        self.stage = stage
        self.job.progress = self.progress
        self.job.stage = stage
        self.job.eta_seconds = 0
        self.job.heartbeat_at = timezone.now()
        self.job.save(
            update_fields=[
                "progress",
                "stage",
                "eta_seconds",
                "heartbeat_at",
                "updated_at",
            ]
        )
        self.document.progress = self.progress
        self.document.stage = stage
        self.document.status = _document_status(stage, self.document.status)
        self.document.save(update_fields=["progress", "stage", "status", "updated_at"])
        return self.progress

    def _eta(self, value: int) -> int | None:
        if value <= 0 or value >= 100:
            return 0 if value >= 100 else None
        elapsed = max(0.0, self.clock() - self.started)
        if elapsed < 1.0 or value < 10:
            return None
        remaining = (100 - value) / value * elapsed
        return max(1, min(86_400, int(round(remaining))))


def job_payload(job: IngestionJob) -> dict[str, object]:
    """Stable JSON payload for polling/SSE endpoints (M10).

    ``retrieval_mode`` and ``indexing`` let the UI explain a degraded
    ``lexical_only`` run and show the local model/vector counts without reading
    document metadata directly.  All values are JSON-serialisable.
    """

    document = job.document
    metadata = job.metadata if isinstance(job.metadata, dict) else {}
    indexing = metadata.get("indexing")
    if not isinstance(indexing, dict):
        indexing = {}
    retrieval = (document.metadata or {}).get("retrieval")
    if not isinstance(retrieval, dict):
        retrieval = {}
    mode = indexing.get("mode") or retrieval.get("mode") or ""
    warnings = indexing.get("warnings") or retrieval.get("warnings") or []
    return {
        "id": job.pk,
        "document_id": job.document_id,
        "kind": job.kind,
        "status": job.status,
        "progress": job.progress,
        "stage": job.stage,
        "stage_label": stage_label(job.stage),
        "eta_seconds": job.eta_seconds,
        "attempts": job.attempts,
        "max_attempts": job.max_attempts,
        "error": job.last_error,
        "can_retry": job.can_retry,
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
        "retrieval_mode": mode,
        "indexing": indexing,
        "indexing_warnings": [str(item) for item in warnings],
        "document": {
            "filename": document.filename,
            "status": document.status,
            "progress": document.progress,
            "stage": document.stage,
            "page_count": document.page_count,
            "chunk_count": document.chunk_count,
            "language": document.language,
            "indexed_at": (
                document.indexed_at.isoformat() if document.indexed_at else None
            ),
        },
    }


__all__ = [
    "DOCUMENT_STATUS_BY_STAGE",
    "STAGES",
    "STAGE_MAP",
    "ProgressTracker",
    "Stage",
    "job_payload",
    "progress_for",
    "stage_label",
]
