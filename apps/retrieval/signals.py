"""Signals that keep retrieval indexes consistent with document deletion."""

from __future__ import annotations

import logging

from django.db.models.signals import pre_delete
from django.dispatch import receiver

from apps.documents.models import Document

logger = logging.getLogger(__name__)


@receiver(
    pre_delete,
    sender=Document,
    dispatch_uid="retrieval.remove_document_indexes",
)
def remove_document_indexes(sender, instance: Document, **kwargs) -> None:
    """Remove FTS/FAISS rows before DOCUMENT chunks cascade-delete."""

    try:
        from apps.retrieval.indexing import remove_document_from_indexes

        remove_document_from_indexes(instance, strict=False)
    except Exception:  # pragma: no cover - deletion must never be blocked
        logger.exception("Could not clean retrieval indexes for document %s", instance.pk)
