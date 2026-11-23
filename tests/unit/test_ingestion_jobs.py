"""Durable ingestion jobs, retries, recovery and progress (Milestone 6)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.utils import timezone

from apps.documents.models import Document, DocumentChunk
from apps.documents.services import register_upload
from apps.ingestion.extractors import ExtractionOptions
from apps.ingestion.jobs import (
    active_job_for,
    claim_next_job,
    enqueue_ingestion,
    execute_job,
    process_next_job,
    recover_stale_jobs,
    retry_job,
    worker_loop,
)
from apps.ingestion.models import IngestionJob
from apps.ingestion.progress import (
    ProgressTracker,
    job_payload,
    progress_for,
    stage_label,
)
from apps.retrieval import fts
from apps.retrieval.embeddings import EmbeddingUnavailableError, HashingEmbeddingBackend


def upload(name: str, content: bytes, content_type: str = "text/plain"):
    return register_upload(SimpleUploadedFile(name, content, content_type=content_type))


def text_document() -> Document:
    return upload(
        "jobs-test.txt",
        b"This is a short English document used for the ingestion job tests.\n\n"
        b"It has a second paragraph with enough words for chunking.",
    ).document


def broken_document() -> Document:
    return upload(
        "broken-jobs.pdf",
        b"%PDF-1.4\nthis is not a valid pdf at all",
        "application/pdf",
    ).document


def test_progress_weights_are_complete_and_monotonic():
    assert progress_for("upload") == 5
    assert progress_for("extract") == 25
    assert progress_for("ocr") == 55
    assert progress_for("normalize") == 60
    assert progress_for("chunk") == 65
    assert progress_for("embed") == 90
    assert progress_for("index") == 100
    stages = ["upload", "extract", "ocr", "normalize", "chunk", "embed", "index"]
    values = [progress_for(stage) for stage in stages]
    assert values == sorted(values)
    assert progress_for("extract", 0.5) == 15
    with pytest.raises(KeyError):
        progress_for("nope")
    assert stage_label("ocr")["en"] == "Running OCR"
    assert stage_label("ocr")["fa"] == "اجرای OCR"
    assert stage_label("custom")["key"] == "custom"


@pytest.mark.django_db
def test_enqueue_is_idempotent_for_active_jobs():
    document = text_document()
    first = enqueue_ingestion(document)
    second = enqueue_ingestion(document)
    document.refresh_from_db()
    assert first.pk == second.pk
    assert first.status == IngestionJob.Status.QUEUED
    assert first.progress == 5
    assert document.status == Document.Status.QUEUED
    assert document.stage == "queued"
    assert active_job_for(document).pk == first.pk
    assert IngestionJob.objects.count() == 1


@pytest.mark.django_db
def test_claim_is_atomic_and_increments_attempts():
    document = text_document()
    enqueue_ingestion(document)
    job = claim_next_job("worker-a")
    assert job is not None
    assert job.status == IngestionJob.Status.RUNNING
    assert job.worker_id == "worker-a"
    assert job.attempts == 1
    assert job.started_at is not None
    assert job.heartbeat_at is not None
    assert claim_next_job("worker-b") is None


@pytest.mark.django_db
def test_execute_text_document_indexes_and_becomes_ready():
    document = text_document()
    job = enqueue_ingestion(document)
    claimed = claim_next_job("worker-a")
    assert claimed.pk == job.pk
    execute_job(claimed, extraction_options=ExtractionOptions(ocr_enabled=False))

    claimed.refresh_from_db()
    document.refresh_from_db()
    assert claimed.status == IngestionJob.Status.SUCCEEDED
    assert claimed.progress == 100
    assert claimed.stage == "index"
    assert claimed.finished_at is not None
    assert claimed.last_error == ""
    assert claimed.metadata["pending_stages"] == []
    assert claimed.metadata["retrieval_mode"] == "lexical_only"
    assert document.status == Document.Status.READY
    assert document.stage == "ready"
    assert document.progress == 100
    assert document.indexed_at is not None
    assert document.chunk_count > 0
    assert DocumentChunk.objects.filter(document=document).count() >= document.chunk_count
    assert document.metadata["chunking"]["child_chunks"] == document.chunk_count
    assert document.metadata["retrieval"]["mode"] == "lexical_only"
    assert fts.count_rows() == document.chunk_count

    payload = job_payload(claimed)
    assert payload["status"] == "succeeded"
    assert payload["progress"] == 100
    assert payload["stage_label"]["en"] == "Building indexes"
    assert payload["document"]["filename"] == document.filename
    assert payload["document"]["status"] == "ready"
    assert payload["can_retry"] is False


@pytest.mark.django_db
def test_execute_text_document_with_injected_dense_backend_is_hybrid():
    document = text_document()
    enqueue_ingestion(document)
    claimed = claim_next_job("worker-a")
    backend = HashingEmbeddingBackend(64)
    execute_job(
        claimed,
        extraction_options=ExtractionOptions(ocr_enabled=False),
        embedding_backend=backend,
    )

    claimed.refresh_from_db()
    document.refresh_from_db()
    assert claimed.status == IngestionJob.Status.SUCCEEDED
    assert claimed.progress == 100
    assert claimed.metadata["retrieval_mode"] == "hybrid"
    assert claimed.metadata["indexing"]["dense_count"] == document.chunk_count
    assert document.metadata["retrieval"]["dense"]["model"] == backend.model_name
    for chunk in DocumentChunk.objects.filter(document=document, is_parent=False):
        assert chunk.embedding_id == chunk.pk
        assert chunk.fts_rowid == chunk.pk


@pytest.mark.django_db
def test_indexing_failure_does_not_mark_document_ready():
    class FailingBackend(HashingEmbeddingBackend):
        def embed_documents(self, texts):
            raise EmbeddingUnavailableError("simulated model failure")

    document = text_document()
    enqueue_ingestion(document)
    claimed = claim_next_job("worker-a")
    execute_job(
        claimed,
        extraction_options=ExtractionOptions(ocr_enabled=False),
        embedding_backend=FailingBackend(32),
    )

    claimed.refresh_from_db()
    document.refresh_from_db()
    assert claimed.status == IngestionJob.Status.QUEUED  # automatic retry
    assert claimed.stage == "retry"
    assert "simulated model failure" in claimed.last_error
    assert document.status == Document.Status.QUEUED
    assert document.indexed_at is None
    assert document.progress < 100
    assert document.metadata.get("retrieval") is None


@pytest.mark.django_db
def test_failure_retries_then_fails_permanently():
    document = broken_document()
    enqueue_ingestion(document)
    claimed = claim_next_job("worker-a")
    execute_job(claimed)
    claimed.refresh_from_db()
    document.refresh_from_db()
    assert claimed.status == IngestionJob.Status.QUEUED
    assert claimed.stage == "retry"
    assert claimed.attempts == 1
    assert claimed.next_retry_at is not None
    assert claimed.last_error
    assert document.status == Document.Status.QUEUED
    assert document.last_error == claimed.last_error

    for _attempt in (2, 3):
        IngestionJob.objects.filter(pk=claimed.pk).update(next_retry_at=timezone.now())
        claimed = claim_next_job("worker-a")
        assert claimed is not None
        execute_job(claimed)
        claimed.refresh_from_db()

    document.refresh_from_db()
    assert claimed.attempts == 3
    assert claimed.status == IngestionJob.Status.FAILED
    assert claimed.stage == "failed"
    assert document.status == Document.Status.FAILED
    assert document.stage == "failed"


@pytest.mark.django_db
def test_retry_job_resets_attempts_and_requeues():
    document = broken_document()
    enqueue_ingestion(document)
    claimed = claim_next_job("worker-a")
    execute_job(claimed)
    claimed.refresh_from_db()
    assert claimed.status == IngestionJob.Status.QUEUED  # first retry is automatic
    claimed.status = IngestionJob.Status.FAILED
    claimed.save(update_fields=["status"])

    retried = retry_job(claimed)
    document.refresh_from_db()
    assert retried.status == IngestionJob.Status.QUEUED
    assert retried.attempts == 0
    assert retried.progress == 5
    assert retried.last_error == ""
    assert retried.metadata["user_retries"] == 1
    assert document.status == Document.Status.QUEUED
    assert document.last_error == ""


@pytest.mark.django_db
def test_stale_running_job_is_recovered_or_failed():
    document = text_document()
    enqueue_ingestion(document)
    claimed = claim_next_job("worker-a")
    old = timezone.now() - timedelta(hours=2)
    IngestionJob.objects.filter(pk=claimed.pk).update(heartbeat_at=old)
    recovered = recover_stale_jobs(stale_seconds=60)
    assert [item.pk for item in recovered] == [claimed.pk]
    claimed.refresh_from_db()
    assert claimed.status == IngestionJob.Status.QUEUED
    assert claimed.stage == "retry"
    assert claimed.worker_id == ""

    # A job that already used all attempts cannot be requeued.
    claimed = claim_next_job("worker-a")
    IngestionJob.objects.filter(pk=claimed.pk).update(
        heartbeat_at=old, attempts=claimed.max_attempts
    )
    recovered = recover_stale_jobs(stale_seconds=60)
    claimed.refresh_from_db()
    assert claimed.status == IngestionJob.Status.FAILED
    assert "heartbeat" in claimed.last_error.lower()
    assert document.ingestion_jobs.filter(pk=claimed.pk).exists()


@pytest.mark.django_db
def test_worker_loop_once_processes_one_job():
    document = text_document()
    enqueue_ingestion(document)
    processed = worker_loop(
        worker_id="test-worker",
        once=True,
        extraction_options=ExtractionOptions(ocr_enabled=False),
    )
    assert processed == 1
    document.refresh_from_db()
    assert document.stage == "ready"
    assert document.status == Document.Status.READY
    assert IngestionJob.objects.get(document=document).status == IngestionJob.Status.SUCCEEDED


@pytest.mark.django_db
def test_run_worker_command_once():
    document = text_document()
    enqueue_ingestion(document)
    call_command("run_worker", "--once", "--worker-id", "command-worker", verbosity=0)
    job = IngestionJob.objects.get(document=document)
    assert job.status == IngestionJob.Status.SUCCEEDED
    assert job.worker_id == "command-worker"


@pytest.mark.django_db
def test_progress_tracker_is_monotonic_and_computes_eta():
    document = text_document()
    enqueue_ingestion(document)
    claimed = claim_next_job("worker-a")
    now = [0.0]
    tracker = ProgressTracker(claimed, clock=lambda: now[0])
    tracker.update("upload", 1.0)
    assert claimed.progress == 5
    assert claimed.eta_seconds is None

    now[0] = 100.0
    tracker.update("extract", 1.0)
    assert claimed.progress == 25
    assert claimed.eta_seconds == 300  # (100 - 25) / 25 * 100 seconds

    now[0] = 200.0
    tracker.update("ocr", 0.5)
    assert claimed.progress == 40
    tracker.update("normalize", 1.0)  # late lower stage must not regress
    assert claimed.progress == 60
    tracker.update("ocr", 1.0)
    assert claimed.progress == 60
    tracker.finish(progress=100, stage="ready")
    assert claimed.progress == 100
    assert claimed.eta_seconds == 0


@pytest.mark.django_db
def test_process_next_job_returns_none_when_queue_empty():
    assert process_next_job("worker-x") is None
