"""Durable ingestion jobs: enqueue, claim, execute, retry, recover.

The queue is a normal Django model, so a job survives a process crash and can be
inspected from the UI.  Exactly one worker is recommended for SQLite; claiming is
still transactional so a second worker cannot pick the same queued row.

Execution runs extraction, chunking, embeddings and both indexes.  A document
becomes ``READY`` and progress 100 only after FTS5 and (when the local model is
available) FAISS writes have completed.
"""

from __future__ import annotations

import logging
import os
import socket
import time
from datetime import timedelta
from typing import Any

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.documents.models import Document
from apps.ingestion.chunking import ChunkingOptions, TokenCounter, chunk_document
from apps.ingestion.extractors import ExtractionOptions
from apps.ingestion.models import IngestionJob
from apps.ingestion.ocr import OCREngine
from apps.ingestion.pipeline import run_extraction
from apps.ingestion.progress import ProgressTracker, progress_for
from apps.retrieval.embeddings import EmbeddingBackend
from apps.retrieval.faiss_store import FaissChunkStore
from apps.retrieval.indexing import IndexingResult, index_document
from config.runtime_preferences import apply_runtime_preferences

logger = logging.getLogger(__name__)

PENDING_STAGES = ("embed", "index")


class JobExecutionError(Exception):
    """A job failed in a way the user should see."""


class JobCanceled(JobExecutionError):
    """Cooperative cancellation was requested."""


def default_worker_id() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"


def _settings_int(name: str, default: int) -> int:
    try:
        return int(getattr(settings, name, default))
    except (TypeError, ValueError):
        return default


def active_job_for(document: Document) -> IngestionJob | None:
    return (
        IngestionJob.objects.filter(
            document=document,
            status__in=(IngestionJob.Status.QUEUED, IngestionJob.Status.RUNNING),
        )
        .order_by("-created_at", "-id")
        .first()
    )


def enqueue_ingestion(
    document: Document,
    *,
    kind: str = IngestionJob.Kind.INGEST,
    priority: int = 0,
    payload: dict[str, Any] | None = None,
    replace_active: bool = False,
) -> IngestionJob:
    """Queue one document, returning an existing active job when present."""

    with transaction.atomic():
        active = active_job_for(document)
        if active is not None:
            if not replace_active:
                return active
            active.status = IngestionJob.Status.CANCELED
            active.finished_at = timezone.now()
            active.last_error = "Superseded by a newer request"
            active.save(
                update_fields=["status", "finished_at", "last_error", "updated_at"]
            )
        job = IngestionJob.objects.create(
            document=document,
            kind=kind,
            priority=int(priority or 0),
            payload=dict(payload or {}),
            max_attempts=_settings_int("JOB_MAX_ATTEMPTS", 3),
            progress=max(int(document.progress or 0), progress_for("upload")),
            stage="queued",
            metadata={"pending_stages": list(PENDING_STAGES)},
        )
        document.status = Document.Status.QUEUED
        document.stage = "queued"
        document.last_error = ""
        document.progress = job.progress
        document.save(
            update_fields=["status", "stage", "last_error", "progress", "updated_at"]
        )
    logger.info("Enqueued %s job %s for document %s", kind, job.pk, document.pk)
    return job


def enqueue_ingestion_by_id(
    document_id: int,
    *,
    kind: str = IngestionJob.Kind.INGEST,
    priority: int = 0,
) -> IngestionJob:
    document = Document.objects.get(pk=document_id)
    return enqueue_ingestion(document, kind=kind, priority=priority)


def claim_next_job(worker_id: str | None = None) -> IngestionJob | None:
    """Atomically claim the highest-priority runnable job."""

    worker = worker_id or default_worker_id()
    now = timezone.now()
    with transaction.atomic():
        job = (
            IngestionJob.objects.select_for_update()
            .filter(status=IngestionJob.Status.QUEUED)
            .filter(Q(next_retry_at__isnull=True) | Q(next_retry_at__lte=now))
            .order_by("-priority", "created_at", "id")
            .first()
        )
        if job is None:
            return None
        job.status = IngestionJob.Status.RUNNING
        job.worker_id = worker
        job.attempts += 1
        job.started_at = now
        job.heartbeat_at = now
        job.eta_seconds = None
        job.next_retry_at = None
        job.save(
            update_fields=[
                "status",
                "worker_id",
                "attempts",
                "started_at",
                "heartbeat_at",
                "eta_seconds",
                "next_retry_at",
                "updated_at",
            ]
        )
    logger.info(
        "Worker %s claimed job %s (attempt %s/%s)",
        worker,
        job.pk,
        job.attempts,
        job.max_attempts,
    )
    return job


def _sync_tracker_progress(tracker: ProgressTracker, document: Document) -> None:
    document.refresh_from_db(fields=["progress", "status", "stage"])
    tracker.progress = max(tracker.progress, int(document.progress or 0))


def _mark_succeeded(
    job: IngestionJob,
    document: Document,
    chunking_stats: dict[str, Any],
    indexing: IndexingResult,
) -> None:
    now = timezone.now()
    job.status = IngestionJob.Status.SUCCEEDED
    job.progress = progress_for("index")
    job.stage = "index"
    job.eta_seconds = 0
    job.heartbeat_at = now
    job.finished_at = now
    job.last_error = ""
    metadata = dict(job.metadata or {})
    metadata["pending_stages"] = []
    metadata["chunking"] = chunking_stats
    metadata["indexing"] = indexing.as_dict()
    metadata["retrieval_mode"] = indexing.mode
    job.metadata = metadata
    job.save(
        update_fields=[
            "status",
            "progress",
            "stage",
            "eta_seconds",
            "heartbeat_at",
            "finished_at",
            "last_error",
            "metadata",
            "updated_at",
        ]
    )
    document.status = Document.Status.READY
    document.stage = "ready"
    document.progress = 100
    document.last_error = ""
    document.save(
        update_fields=[
            "status",
            "stage",
            "progress",
            "last_error",
            "indexed_at",
            "updated_at",
        ]
    )


def _backoff_seconds(attempts: int) -> int:
    base = _settings_int("JOB_RETRY_BACKOFF_SECONDS", 30)
    cap = _settings_int("JOB_RETRY_BACKOFF_MAX_SECONDS", 600)
    return max(1, min(cap, base * (2 ** max(0, attempts - 1))))


def _handle_failure(job: IngestionJob, exc: BaseException) -> IngestionJob:
    now = timezone.now()
    message = f"{type(exc).__name__}: {exc}"
    document = job.document
    job.last_error = message[:4000]
    job.finished_at = now
    job.heartbeat_at = now
    can_retry = job.attempts < job.max_attempts
    if can_retry:
        delay = _backoff_seconds(job.attempts)
        job.status = IngestionJob.Status.QUEUED
        job.stage = "retry"
        job.next_retry_at = now + timedelta(seconds=delay)
        job.eta_seconds = None
        job.finished_at = None
        document.status = Document.Status.QUEUED
        document.stage = "retry"
        document.last_error = job.last_error
        document.save(
            update_fields=["status", "stage", "last_error", "updated_at"]
        )
        logger.warning(
            "Job %s failed (attempt %s/%s); retrying in %ss: %s",
            job.pk,
            job.attempts,
            job.max_attempts,
            delay,
            message,
        )
    else:
        job.status = IngestionJob.Status.FAILED
        job.stage = "failed"
        job.eta_seconds = 0
        document.status = Document.Status.FAILED
        document.stage = "failed"
        document.last_error = job.last_error
        document.save(
            update_fields=["status", "stage", "last_error", "updated_at"]
        )
        logger.error(
            "Job %s permanently failed after %s attempts: %s",
            job.pk,
            job.attempts,
            message,
        )
    job.save(
        update_fields=[
            "status",
            "stage",
            "next_retry_at",
            "eta_seconds",
            "last_error",
            "heartbeat_at",
            "finished_at",
            "updated_at",
        ]
    )
    return job


def execute_job(
    job: IngestionJob,
    *,
    extraction_options: ExtractionOptions | None = None,
    ocr_engine: OCREngine | None = None,
    chunking_options: ChunkingOptions | None = None,
    counter: TokenCounter | None = None,
    embedding_backend: EmbeddingBackend | None = None,
    faiss_store: FaissChunkStore | None = None,
    use_dense: bool = True,
    use_cache: bool = True,
) -> IngestionJob:
    """Run extraction, chunking, embedding and indexing for a claimed job."""

    # The worker is a separate process from the web UI; read the validated
    # settings-page overlay at job start so OCR/chunking/retrieval changes apply
    # without a restart.
    apply_runtime_preferences()
    document = job.document
    tracker = ProgressTracker(job)
    try:
        tracker.update("upload", 1.0, message="starting")
        tracker.update("extract", 0.0)
        outcome = run_extraction(
            document,
            options=extraction_options,
            ocr_engine=ocr_engine,
            use_cache=use_cache,
        )
        _sync_tracker_progress(tracker, document)
        if not outcome.ok:
            raise JobExecutionError(outcome.error or "Extraction produced no text")
        tracker.complete("extract", message="text extracted")
        # OCR either ran during extraction or was unnecessary; either way this
        # stage is complete and its weight is not skipped.
        tracker.complete("ocr", message="OCR stage complete")
        tracker.complete("normalize", message="normalization complete")
        chunking = chunk_document(
            document,
            outcome.result,
            options=chunking_options,
            counter=counter,
            progress=progress_for("chunk"),
        )
        tracker.complete("chunk", message="chunking complete")

        def indexing_progress(stage: str, fraction: float) -> None:
            if stage in {"embed", "index"}:
                tracker.update(stage, fraction)

        indexing = index_document(
            document,
            embedding_backend=embedding_backend,
            faiss_store=faiss_store,
            use_dense=use_dense,
            progress_callback=indexing_progress,
        )
        _mark_succeeded(job, document, chunking.stats, indexing)
        logger.info(
            "Job %s succeeded: %s chunks, %s mode, progress %s%%",
            job.pk,
            len(chunking.children),
            indexing.mode,
            job.progress,
        )
    except JobCanceled:
        raise
    except Exception as exc:  # noqa: BLE001 - job failures are data, not crashes
        logger.exception("Job %s failed", job.pk)
        _handle_failure(job, exc)
    return job


def process_next_job(
    worker_id: str | None = None,
    *,
    extraction_options: ExtractionOptions | None = None,
    ocr_engine: OCREngine | None = None,
    chunking_options: ChunkingOptions | None = None,
    counter: TokenCounter | None = None,
    embedding_backend: EmbeddingBackend | None = None,
    faiss_store: FaissChunkStore | None = None,
    use_dense: bool = True,
    use_cache: bool = True,
) -> IngestionJob | None:
    job = claim_next_job(worker_id)
    if job is None:
        return None
    return execute_job(
        job,
        extraction_options=extraction_options,
        ocr_engine=ocr_engine,
        chunking_options=chunking_options,
        counter=counter,
        embedding_backend=embedding_backend,
        faiss_store=faiss_store,
        use_dense=use_dense,
        use_cache=use_cache,
    )


def recover_stale_jobs(stale_seconds: int | None = None) -> list[IngestionJob]:
    """Requeue or fail jobs whose worker stopped sending heartbeats.

    Called by the worker at startup.  A single-worker deployment also benefits:
    a job interrupted by a crash is resumed instead of staying ``running``
    forever.
    """

    threshold = stale_seconds if stale_seconds is not None else _settings_int(
        "JOB_STALE_SECONDS", 1800
    )
    cutoff = timezone.now() - timedelta(seconds=max(1, threshold))
    recovered: list[IngestionJob] = []
    stale = IngestionJob.objects.filter(status=IngestionJob.Status.RUNNING).filter(
        Q(heartbeat_at__lt=cutoff) | Q(heartbeat_at__isnull=True, started_at__lt=cutoff)
    )
    for job in stale:
        recovered.append(job)
        message = "Worker heartbeat lost; job recovered after restart"
        job.worker_id = ""
        job.heartbeat_at = None
        if job.attempts < job.max_attempts:
            job.status = IngestionJob.Status.QUEUED
            job.stage = "retry"
            job.next_retry_at = timezone.now()
            job.finished_at = None
            job.last_error = message
            job.save(
                update_fields=[
                    "status",
                    "stage",
                    "next_retry_at",
                    "finished_at",
                    "last_error",
                    "worker_id",
                    "heartbeat_at",
                    "updated_at",
                ]
            )
            job.document.status = Document.Status.QUEUED
            job.document.stage = "retry"
            job.document.last_error = message
            job.document.save(
                update_fields=["status", "stage", "last_error", "updated_at"]
            )
            logger.warning("Recovered stale job %s into the queue", job.pk)
        else:
            job.status = IngestionJob.Status.FAILED
            job.stage = "failed"
            job.finished_at = timezone.now()
            job.last_error = message
            job.save(
                update_fields=[
                    "status",
                    "stage",
                    "finished_at",
                    "last_error",
                    "worker_id",
                    "heartbeat_at",
                    "updated_at",
                ]
            )
            job.document.status = Document.Status.FAILED
            job.document.stage = "failed"
            job.document.last_error = message
            job.document.save(
                update_fields=["status", "stage", "last_error", "updated_at"]
            )
            logger.error("Stale job %s exceeded retries; marked failed", job.pk)
    return recovered


def retry_job(job: IngestionJob, *, priority: int | None = None) -> IngestionJob:
    """User-triggered retry: reset attempts and put the job back in the queue."""

    if not job.can_retry:
        raise ValueError("Only failed or canceled jobs can be retried")
    with transaction.atomic():
        job.status = IngestionJob.Status.QUEUED
        job.attempts = 0
        job.stage = "queued"
        job.progress = progress_for("upload")
        job.eta_seconds = None
        job.next_retry_at = None
        job.last_error = ""
        job.finished_at = None
        job.worker_id = ""
        job.heartbeat_at = None
        if priority is not None:
            job.priority = int(priority)
        metadata = dict(job.metadata or {})
        metadata["user_retries"] = int(metadata.get("user_retries", 0)) + 1
        job.metadata = metadata
        job.save(
            update_fields=[
                "status",
                "attempts",
                "stage",
                "progress",
                "eta_seconds",
                "next_retry_at",
                "last_error",
                "finished_at",
                "worker_id",
                "heartbeat_at",
                "priority",
                "metadata",
                "updated_at",
            ]
        )
        job.document.status = Document.Status.QUEUED
        job.document.stage = "queued"
        job.document.progress = job.progress
        job.document.last_error = ""
        job.document.save(
            update_fields=["status", "stage", "progress", "last_error", "updated_at"]
        )
    logger.info("Job %s retried by user", job.pk)
    return job


def retry_document(document: Document) -> IngestionJob:
    """Retry the latest job for a document, or enqueue a new one."""

    latest = document.ingestion_jobs.order_by("-created_at", "-id").first()
    if latest is not None and latest.can_retry:
        return retry_job(latest)
    return enqueue_ingestion(document, kind=IngestionJob.Kind.INGEST, priority=1)


def cancel_queued_job(job: IngestionJob) -> IngestionJob:
    if job.status != IngestionJob.Status.QUEUED:
        raise ValueError("Only queued jobs can be canceled")
    job.status = IngestionJob.Status.CANCELED
    job.stage = "canceled"
    job.finished_at = timezone.now()
    job.save(update_fields=["status", "stage", "finished_at", "updated_at"])
    document = job.document
    document.status = Document.Status.UPLOADED
    document.stage = "upload"
    document.last_error = "Job canceled"
    document.save(update_fields=["status", "stage", "last_error", "updated_at"])
    return job


def worker_loop(
    *,
    worker_id: str | None = None,
    once: bool = False,
    max_jobs: int | None = None,
    poll_interval: float | None = None,
    stop_event: Any | None = None,
    extraction_options: ExtractionOptions | None = None,
    ocr_engine: OCREngine | None = None,
    chunking_options: ChunkingOptions | None = None,
    counter: TokenCounter | None = None,
    embedding_backend: EmbeddingBackend | None = None,
    faiss_store: FaissChunkStore | None = None,
    use_dense: bool = True,
    use_cache: bool = True,
) -> int:
    """Poll and execute jobs until stopped/empty. Returns jobs processed."""

    worker = worker_id or default_worker_id()
    interval = poll_interval
    if interval is None:
        try:
            interval = float(getattr(settings, "JOB_POLL_INTERVAL", 1.0))
        except (TypeError, ValueError):
            interval = 1.0
    for job in recover_stale_jobs():
        logger.info("Recovered job %s", job.pk)
    processed = 0
    while True:
        if stop_event is not None and stop_event.is_set():
            break
        job = process_next_job(
            worker,
            extraction_options=extraction_options,
            ocr_engine=ocr_engine,
            chunking_options=chunking_options,
            counter=counter,
            embedding_backend=embedding_backend,
            faiss_store=faiss_store,
            use_dense=use_dense,
            use_cache=use_cache,
        )
        if job is None:
            if once:
                break
            time.sleep(max(0.1, interval))
            continue
        processed += 1
        if once:
            break
        if max_jobs is not None and processed >= max_jobs:
            break
    logger.info("Worker %s stopped after %s job(s)", worker, processed)
    return processed


__all__ = [
    "JobCanceled",
    "JobExecutionError",
    "PENDING_STAGES",
    "active_job_for",
    "cancel_queued_job",
    "claim_next_job",
    "default_worker_id",
    "enqueue_ingestion",
    "enqueue_ingestion_by_id",
    "execute_job",
    "process_next_job",
    "recover_stale_jobs",
    "retry_document",
    "retry_job",
    "worker_loop",
]
