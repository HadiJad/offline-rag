"""Signals keeping stored files consistent with database rows."""

from __future__ import annotations

import logging

from django.db.models.signals import post_delete
from django.dispatch import receiver

from apps.documents.models import Document

logger = logging.getLogger(__name__)


@receiver(post_delete, sender=Document)
def delete_document_file(sender, instance: Document, **kwargs) -> None:
    """Remove the stored file when a Document row is deleted (including cascades)."""

    if not instance.file or not instance.file.name:
        return
    try:
        instance.file.delete(save=False)
    except Exception:  # pragma: no cover - filesystem failure is logged
        logger.exception("Could not delete document file %s", instance.file.name)
