"""Document, chunk and ingestion-status models.

Document identity is ``normalized_filename`` (Unicode NFKC + casefold + basename)
plus the SHA-256 ``content_hash``.  The service layer in ``services.py`` is the
only supported way to create/replace/delete documents so that files, chunks and
(later) FTS/FAISS rows stay consistent.
"""

from __future__ import annotations

import unicodedata
from pathlib import PurePosixPath

from django.db import models
from django.utils import timezone


def normalize_filename_for_identity(filename: str) -> str:
    """Stable filename identity: basename, NFKC, casefold, collapsed spaces."""

    raw = unicodedata.normalize("NFKC", str(filename or "")).replace("\\", "/")
    base = PurePosixPath(raw).name.strip()
    base = " ".join(base.split())
    return base.casefold()


class Document(models.Model):
    class Status(models.TextChoices):
        UPLOADED = "uploaded", "Uploaded"
        QUEUED = "queued", "Queued"
        EXTRACTING = "extracting", "Extracting"
        OCR = "ocr", "OCR"
        CHUNKING = "chunking", "Chunking"
        EMBEDDING = "embedding", "Embedding"
        INDEXING = "indexing", "Indexing"
        READY = "ready", "Ready"
        FAILED = "failed", "Failed"

    filename = models.CharField(max_length=512, help_text="Safe display filename")
    normalized_filename = models.CharField(max_length=512, unique=True, db_index=True)
    content_hash = models.CharField(max_length=64, db_index=True)
    file = models.FileField(upload_to="documents/", max_length=512)
    file_size = models.PositiveBigIntegerField(default=0)
    mime_type = models.CharField(max_length=255, blank=True)
    extension = models.CharField(max_length=32, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.UPLOADED)
    stage = models.CharField(max_length=64, default="upload")
    progress = models.PositiveSmallIntegerField(default=0)
    version = models.PositiveIntegerField(default=1)
    language = models.CharField(
        max_length=16,
        choices=[
            ("fa", "Persian"),
            ("ar", "Arabic"),
            ("en", "English"),
            ("mixed", "Mixed"),
            ("unknown", "Unknown"),
            ("", "Not detected"),
        ],
        default="",
        blank=True,
    )
    page_count = models.PositiveIntegerField(default=0)
    chunk_count = models.PositiveIntegerField(default=0)
    ocr_page_count = models.PositiveIntegerField(default=0)
    low_confidence_blocks = models.PositiveIntegerField(default=0)
    ocr_confidence = models.FloatField(null=True, blank=True)
    extraction_report = models.JSONField(default=dict, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    last_error = models.TextField(blank=True)
    job_id = models.CharField(max_length=128, blank=True, db_index=True)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)
    indexed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at", "-id")
        indexes = [
            models.Index(fields=["status", "-created_at"]),
            models.Index(fields=["content_hash"]),
        ]

    def __str__(self) -> str:
        return f"{self.filename} ({self.status})"

    def save(self, *args, **kwargs):
        if not self.normalized_filename:
            self.normalized_filename = normalize_filename_for_identity(self.filename)
        if not self.extension and self.filename:
            suffix = PurePosixPath(self.filename).suffix.lstrip(".")
            self.extension = suffix.lower()
        super().save(*args, **kwargs)

    @property
    def is_ready(self) -> bool:
        return self.status == self.Status.READY

    @property
    def display_language(self) -> str:
        return self.language or "unknown"


class DocumentChunk(models.Model):
    class ChunkType(models.TextChoices):
        TEXT = "text", "Text"
        HEADING = "heading", "Heading"
        TABLE = "table", "Table"
        QUESTION = "question", "Question"
        PARENT = "parent", "Parent section"

    document = models.ForeignKey(Document, on_delete=models.CASCADE, related_name="chunks")
    ordinal = models.PositiveIntegerField()
    text = models.TextField(help_text="Display text, faithful to the source")
    normalized_text = models.TextField(blank=True)
    strict_text = models.TextField(blank=True)
    language = models.CharField(
        max_length=16,
        choices=[
            ("fa", "Persian"),
            ("ar", "Arabic"),
            ("en", "English"),
            ("mixed", "Mixed"),
            ("unknown", "Unknown"),
        ],
        default="unknown",
    )
    chunk_type = models.CharField(
        max_length=16, choices=ChunkType.choices, default=ChunkType.TEXT
    )
    page_start = models.PositiveIntegerField(null=True, blank=True)
    page_end = models.PositiveIntegerField(null=True, blank=True)
    section_path = models.CharField(max_length=1024, blank=True)
    source_start = models.PositiveBigIntegerField(null=True, blank=True)
    source_end = models.PositiveBigIntegerField(null=True, blank=True)
    content_hash = models.CharField(max_length=64, db_index=True)
    token_count = models.PositiveIntegerField(default=0)
    ocr = models.BooleanField(default=False)
    ocr_confidence = models.FloatField(null=True, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    parent = models.ForeignKey(
        "self", on_delete=models.CASCADE, null=True, blank=True, related_name="children"
    )
    is_parent = models.BooleanField(default=False)
    embedding_id = models.BigIntegerField(null=True, blank=True, db_index=True)
    fts_rowid = models.BigIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ("document_id", "ordinal")
        constraints = [
            models.UniqueConstraint(
                fields=["document", "ordinal"], name="uniq_chunk_doc_ordinal"
            )
        ]
        indexes = [
            models.Index(fields=["document", "ordinal"]),
            models.Index(fields=["content_hash"]),
        ]

    def __str__(self) -> str:
        return f"chunk {self.ordinal} of {self.document_id}"
