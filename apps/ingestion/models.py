"""Database-backed ingestion jobs.

SQLite is the only infrastructure available in an offline single-user install,
so the queue is a small ORM table claimed inside a transaction instead of Redis
or an external broker.  Jobs are durable: a worker restart re-queues jobs whose
heartbeat went stale, and transient failures retry with backoff.
"""

from __future__ import annotations

from django.db import models
from django.utils import timezone


class IngestionJob(models.Model):
    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
        SUCCEEDED = "succeeded", "Succeeded"
        FAILED = "failed", "Failed"
        CANCELED = "canceled", "Canceled"

    class Kind(models.TextChoices):
        INGEST = "ingest", "Ingest"
        REINDEX = "reindex", "Re-index"

    document = models.ForeignKey(
        "documents.Document",
        on_delete=models.CASCADE,
        related_name="ingestion_jobs",
    )
    kind = models.CharField(max_length=16, choices=Kind.choices, default=Kind.INGEST)
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.QUEUED, db_index=True
    )
    priority = models.IntegerField(default=0, db_index=True)
    progress = models.PositiveSmallIntegerField(default=0)
    stage = models.CharField(max_length=32, default="queued")
    eta_seconds = models.PositiveIntegerField(null=True, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    max_attempts = models.PositiveSmallIntegerField(default=3)
    worker_id = models.CharField(max_length=128, blank=True)
    last_error = models.TextField(blank=True)
    payload = models.JSONField(default=dict, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    next_retry_at = models.DateTimeField(null=True, blank=True, db_index=True)
    heartbeat_at = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-priority", "created_at", "id")
        indexes = [
            models.Index(fields=["status", "next_retry_at", "-priority", "created_at"]),
            models.Index(fields=["document", "status"]),
        ]

    def __str__(self) -> str:
        return f"job {self.pk} ({self.kind}, {self.status}) for document {self.document_id}"

    @property
    def is_active(self) -> bool:
        return self.status in {self.Status.QUEUED, self.Status.RUNNING}

    @property
    def can_retry(self) -> bool:
        return self.status in {self.Status.FAILED, self.Status.CANCELED}
