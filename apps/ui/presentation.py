"""JSON payloads shared by the document list, progress and report views."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from apps.documents.models import Document
from apps.ingestion.models import IngestionJob
from apps.ingestion.progress import job_payload, stage_label
from apps.ui.i18n import normalize_ui_language

DOCUMENT_STATUS_LABELS: dict[str, dict[str, str]] = {
    "uploaded": {"en": "Uploaded", "fa": "بارگذاری شد"},
    "queued": {"en": "Queued", "fa": "در صف"},
    "extracting": {"en": "Extracting", "fa": "استخراج متن"},
    "ocr": {"en": "Running OCR", "fa": "اجرای OCR"},
    "chunking": {"en": "Chunking", "fa": "قطعه‌بندی"},
    "embedding": {"en": "Embedding", "fa": "ساخت امبدینگ"},
    "indexing": {"en": "Indexing", "fa": "ساخت نمایه"},
    "ready": {"en": "Ready", "fa": "آماده"},
    "failed": {"en": "Failed", "fa": "ناموفق"},
}

LANGUAGE_LABELS: dict[str, dict[str, str]] = {
    "fa": {"en": "Persian", "fa": "فارسی"},
    "ar": {"en": "Arabic", "fa": "عربی"},
    "en": {"en": "English", "fa": "انگلیسی"},
    "mixed": {"en": "Mixed", "fa": "ترکیبی"},
    "unknown": {"en": "Unknown", "fa": "نامشخص"},
    "": {"en": "Not detected", "fa": "تشخیص داده نشده"},
}

JOB_STATUS_LABELS: dict[str, dict[str, str]] = {
    "queued": {"en": "Queued", "fa": "در صف"},
    "running": {"en": "Running", "fa": "در حال اجرا"},
    "succeeded": {"en": "Succeeded", "fa": "موفق"},
    "failed": {"en": "Failed", "fa": "ناموفق"},
    "canceled": {"en": "Canceled", "fa": "لغو شد"},
}

REPORT_SUMMARY_KEYS = (
    "format",
    "block_count",
    "char_count",
    "page_count",
    "cached",
    "warnings",
    "error",
    "ocr",
    "text_quality",
    "title",
    "headers_footers_skipped",
    "footnotes_count",
    "endnotes_count",
    "pages_truncated",
)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def human_size(size: int | float | None) -> str:
    value = float(size or 0)
    if value <= 0:
        return "0 B"
    units = ("B", "KiB", "MiB", "GiB", "TiB")
    index = 0
    while value >= 1024 and index < len(units) - 1:
        value /= 1024
        index += 1
    if index == 0:
        return f"{int(value)} {units[index]}"
    return f"{value:.1f} {units[index]}"


def _label(table: dict[str, dict[str, str]], key: str, language: str) -> dict[str, str]:
    entry = table.get(str(key)) or {
        "en": str(key or "unknown").replace("_", " ").title(),
        "fa": str(key or "unknown"),
    }
    return {"en": entry["en"], "fa": entry["fa"], "current": entry[language]}


def _report_summary(report: Any) -> dict:
    if not isinstance(report, dict):
        return {}
    summary = {}
    for key in REPORT_SUMMARY_KEYS:
        if key in report:
            summary[key] = report[key]
    return summary


def document_payload(
    document: Document,
    *,
    job: IngestionJob | None = None,
    language: str = "en",
) -> dict:
    """One stable document representation for HTML JSON, polling and uploads."""

    language = normalize_ui_language(language)
    latest_job = job
    if latest_job is None:
        latest_job = (
            document.ingestion_jobs.order_by("-created_at", "-id").first()
            if document.pk
            else None
        )
    report = document.extraction_report if isinstance(document.extraction_report, dict) else {}
    metadata = document.metadata if isinstance(document.metadata, dict) else {}
    retrieval = metadata.get("retrieval") if isinstance(metadata.get("retrieval"), dict) else {}
    job_data = job_payload(latest_job) if latest_job is not None else None
    doc_status = _label(DOCUMENT_STATUS_LABELS, document.status, language)
    language_label = _label(LANGUAGE_LABELS, document.language or "", language)
    return {
        "id": document.pk,
        "filename": document.filename,
        "status": document.status,
        "status_label": doc_status,
        "stage": document.stage,
        "stage_label": stage_label(document.stage),
        "progress": int(document.progress or 0),
        "file_size": int(document.file_size or 0),
        "file_size_human": human_size(document.file_size),
        "mime_type": document.mime_type,
        "extension": document.extension,
        "language": document.language,
        "language_label": language_label,
        "page_count": int(document.page_count or 0),
        "chunk_count": int(document.chunk_count or 0),
        "ocr_page_count": int(document.ocr_page_count or 0),
        "low_confidence_blocks": int(document.low_confidence_blocks or 0),
        "ocr_confidence": (
            round(float(document.ocr_confidence), 2)
            if document.ocr_confidence is not None
            else None
        ),
        "created_at": _iso(document.created_at),
        "updated_at": _iso(document.updated_at),
        "indexed_at": _iso(document.indexed_at),
        "version": document.version,
        "last_error": document.last_error,
        "ready": document.status == Document.Status.READY,
        "processing": document.status
        in {
            Document.Status.QUEUED,
            Document.Status.EXTRACTING,
            Document.Status.OCR,
            Document.Status.CHUNKING,
            Document.Status.EMBEDDING,
            Document.Status.INDEXING,
        },
        "can_retry": bool(latest_job.can_retry) if latest_job is not None else False,
        "retrieval_mode": retrieval.get("mode") or (job_data or {}).get("retrieval_mode", ""),
        "report_available": bool(report),
        "report_summary": _report_summary(report),
        "job": job_data,
        "job_status_label": (
            _label(JOB_STATUS_LABELS, latest_job.status, language)
            if latest_job is not None
            else None
        ),
    }


def conversation_payload(conversation) -> dict:
    return {
        "id": conversation.pk,
        "title": conversation.title,
        "language": conversation.language,
        "turn_count": conversation.turn_count,
        "created_at": _iso(conversation.created_at),
        "updated_at": _iso(conversation.updated_at),
    }


__all__ = [
    "DOCUMENT_STATUS_LABELS",
    "JOB_STATUS_LABELS",
    "LANGUAGE_LABELS",
    "conversation_payload",
    "document_payload",
    "human_size",
]
