"""Conversation storage for grounded question answering.

Conversations are local and single-user, but the schema is explicit so the UI
(M10) can list, reopen and delete history without reaching into JSON blobs.
Citations, verification details and exam results are stored as structured JSON
alongside the plain answer so old turns keep rendering even if prompts change.

Only turns that reached a terminal state are persisted by the pipeline; a
cancelled generation is stored with ``status=cancelled`` but no partial answer.
"""

from __future__ import annotations

from django.db import models
from django.utils import timezone


class Conversation(models.Model):
    title = models.CharField(max_length=300, blank=True)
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
    session_key = models.CharField(max_length=64, blank=True, db_index=True)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-updated_at", "-id")
        indexes = [models.Index(fields=["-updated_at"])]

    def __str__(self) -> str:
        return self.title or f"Conversation {self.pk}"

    @property
    def turn_count(self) -> int:
        return self.turns.count()


class QATurn(models.Model):
    class Mode(models.TextChoices):
        GROUNDED = "grounded", "Grounded in documents"
        DIRECT = "direct_model", "Direct model answer"
        EXAM = "exam", "Exam question bank"

    class Status(models.TextChoices):
        ANSWERED = "answered", "Answered"
        REFUSED = "refused", "Refused"
        CONFIRMATION_REQUIRED = "confirmation_required", "Confirmation required"
        ERROR = "error", "Error"
        CANCELLED = "cancelled", "Cancelled"

    conversation = models.ForeignKey(
        Conversation, on_delete=models.CASCADE, related_name="turns"
    )
    sequence = models.PositiveIntegerField()
    question = models.TextField()
    standalone_question = models.TextField(blank=True)
    answer = models.TextField(blank=True)
    mode = models.CharField(max_length=20, choices=Mode.choices, default=Mode.GROUNDED)
    status = models.CharField(
        max_length=32, choices=Status.choices, default=Status.REFUSED
    )
    grounded = models.BooleanField(default=False)
    verified = models.BooleanField(default=False)
    refusal_reason = models.CharField(max_length=64, blank=True)
    citations = models.JSONField(default=list, blank=True)
    sources = models.JSONField(default=list, blank=True)
    verification = models.JSONField(default=dict, blank=True)
    exam = models.JSONField(default=dict, blank=True)
    warnings = models.JSONField(default=list, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    model_name = models.CharField(max_length=255, blank=True)
    latency_ms = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ("conversation_id", "sequence")
        constraints = [
            models.UniqueConstraint(
                fields=["conversation", "sequence"], name="uniq_qa_turn_sequence"
            )
        ]
        indexes = [
            models.Index(fields=["conversation", "sequence"]),
            models.Index(fields=["-created_at"]),
        ]

    def __str__(self) -> str:
        return f"turn {self.sequence} of conversation {self.conversation_id}"

    def as_dict(self) -> dict:
        return {
            "id": self.pk,
            "sequence": self.sequence,
            "question": self.question,
            "standalone_question": self.standalone_question,
            "answer": self.answer,
            "mode": self.mode,
            "status": self.status,
            "grounded": self.grounded,
            "verified": self.verified,
            "refusal_reason": self.refusal_reason,
            "citations": self.citations,
            "sources": self.sources,
            "verification": self.verification,
            "exam": self.exam,
            "warnings": self.warnings,
            "metadata": self.metadata,
            "model_name": self.model_name,
            "latency_ms": self.latency_ms,
            "created_at": self.created_at.isoformat(),
        }
