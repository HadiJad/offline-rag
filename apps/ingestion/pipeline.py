"""Extraction pipeline: cache, post-processing, report and persistence.

The extractors produce format-specific blocks.  This module is the single place
that:

* resolves the real file family and calls the right extractor;
* assigns document-global source offsets used later by citations;
* detects the document/block language;
* builds the per-document extraction report shown in the UI;
* caches the full result by content hash and option fingerprint;
* persists extraction metadata on the ``Document`` row.

Chunking deliberately happens in Milestone 5; an extracted document is left in
``Document.Status.EXTRACTING`` with stage ``extracted`` until chunks and indexes
exist, so the UI never claims a document is ready prematurely.
"""

from __future__ import annotations

import logging
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from apps.documents.models import Document
from apps.ingestion.extractors import (
    EXTRACTION_VERSION,
    ExtractionOptions,
    extract_file,
)
from apps.ingestion.ocr import OCREngine
from apps.ingestion.store import ExtractionStore
from apps.ingestion.types import BlockType, ExtractionResult, TextBlock
from apps.nlp.language import detect_language

logger = logging.getLogger(__name__)

EXTRACTION_PROGRESS_WITH_OCR = 50
EXTRACTION_PROGRESS_WITHOUT_OCR = 25


@dataclass
class ExtractionOutcome:
    document: Document
    result: ExtractionResult | None = None
    cached: bool = False
    error: str = ""
    duration_seconds: float = 0.0

    @property
    def ok(self) -> bool:
        return not self.error and self.result is not None


def _document_language(result: ExtractionResult, options: ExtractionOptions) -> str:
    full_text = result.text
    if not full_text.strip():
        return "unknown"
    overall = detect_language(full_text).code
    if overall not in {"unknown", ""}:
        return overall
    counts = Counter(
        block.language
        for block in result.blocks
        if block.language and block.language != "unknown"
    )
    if not counts:
        return "unknown"
    if len(counts) == 1:
        return next(iter(counts))
    return "mixed"


def postprocess(
    result: ExtractionResult,
    *,
    options: ExtractionOptions,
    family: str,
    filename: str = "",
    duration_seconds: float = 0.0,
    cached: bool = False,
) -> ExtractionResult:
    """Assign offsets/languages and build the serialisable report."""

    result.metadata.setdefault("format", family)
    result.metadata["cached"] = cached
    result.metadata["extraction_version"] = EXTRACTION_VERSION
    result.metadata["source_filename"] = filename

    cursor = 0
    text_parts: list[str] = []
    for block in result.blocks:
        if not block.text:
            continue
        block.source_start = cursor
        block.source_end = cursor + len(block.text)
        text_parts.append(block.text)
        cursor += len(block.text) + 2
        if not block.language:
            block.language = (
                detect_language(block.text).code
                if len(block.text) >= options.language_min_chars
                else ""
            )

    language = _document_language(result, options)
    result.language = language
    if language not in {"unknown", "mixed"}:
        for block in result.blocks:
            if not block.language or block.language == "unknown":
                block.language = language

    # Page-level warnings (missing language data, low OCR confidence, empty
    # pages, ...) are part of the document report, not just the page details.
    for page in result.pages:
        for warning in page.warnings:
            if warning not in result.warnings:
                result.warnings.append(warning)

    result.metadata["text_length"] = cursor
    result.metadata["block_count"] = len(result.blocks)
    result.report = build_report(
        result,
        options=options,
        family=family,
        filename=filename,
        duration_seconds=duration_seconds,
        cached=cached,
    )
    return result


def build_report(
    result: ExtractionResult,
    *,
    options: ExtractionOptions,
    family: str,
    filename: str = "",
    duration_seconds: float = 0.0,
    cached: bool = False,
) -> dict[str, Any]:
    block_types = Counter(block.block_type.value for block in result.blocks)
    ocr_blocks = [block for block in result.blocks if block.ocr]
    page_dicts = [page.to_dict() for page in result.pages[: options.max_pages_in_report]]
    warnings = list(dict.fromkeys(result.warnings))
    skipped = [
        warning
        for warning in warnings
        if any(
            token in warning
            for token in ("skipped", "unavailable", "failed", "empty", "missing", "too_large")
        )
    ]
    ocr_languages: set[str] = set()
    for page in result.pages:
        for language in page.metadata.get("ocr_languages", []) or []:
            ocr_languages.add(str(language))
    for block in ocr_blocks:
        for language in block.metadata.get("ocr_languages", []) or []:
            ocr_languages.add(str(language))
    report: dict[str, Any] = {
        "version": EXTRACTION_VERSION,
        "format": family,
        "extractor": result.metadata.get("extractor", ""),
        "source_filename": filename,
        "cached": cached,
        "duration_seconds": round(duration_seconds, 3),
        "page_count": result.page_count,
        "block_count": len(result.blocks),
        "char_count": len(result.text),
        "language": result.language,
        "block_types": dict(block_types),
        "ocr": {
            "enabled": options.ocr_enabled,
            "page_count": result.ocr_page_count,
            "block_count": len(ocr_blocks),
            "average_confidence": result.average_ocr_confidence,
            "low_confidence_blocks": result.low_confidence_blocks,
            "languages": sorted(ocr_languages),
        },
        "warnings": warnings,
        "skipped": skipped,
        "pages": page_dicts,
        "pages_truncated": len(result.pages) > len(page_dicts),
    }
    if result.metadata.get("title"):
        report["title"] = result.metadata["title"]
    if result.metadata.get("headers_footers_skipped"):
        report["headers_footers_skipped"] = result.metadata["headers_footers_skipped"]
    if result.metadata.get("footnotes_count"):
        report["footnotes_count"] = result.metadata["footnotes_count"]
    if result.metadata.get("endnotes_count"):
        report["endnotes_count"] = result.metadata["endnotes_count"]
    return report


def extract_document(
    document: Document,
    *,
    options: ExtractionOptions | None = None,
    ocr_engine: OCREngine | None = None,
    use_cache: bool = True,
    store: ExtractionStore | None = None,
) -> ExtractionOutcome:
    """Extract a stored document, using the content-addressed cache."""

    started = time.monotonic()
    options = options or ExtractionOptions.from_settings()
    store = store or ExtractionStore()
    path = Path(document.file.path)
    if not path.is_file():
        raise FileNotFoundError(f"Stored document file is missing: {path}")
    content_hash = document.content_hash or ""
    if use_cache:
        cached = store.load(content_hash, options)
        if cached is not None:
            cached.report = build_report(
                cached,
                options=options,
                family=cached.metadata.get("format", document.extension),
                filename=document.filename,
                duration_seconds=time.monotonic() - started,
                cached=True,
            )
            return ExtractionOutcome(
                document=document,
                result=cached,
                cached=True,
                duration_seconds=time.monotonic() - started,
            )

    from apps.documents.services import sniff_file

    detected = sniff_file(path)
    family = detected.family
    if document.extension and document.extension != detected.extension:
        logger.info(
            "Extension/family mismatch for %s: stored %s, detected %s",
            document.filename,
            document.extension,
            detected.extension,
        )
    result = extract_file(
        path,
        family=family,
        options=options,
        ocr_engine=ocr_engine,
        content_hash=content_hash,
        file_hash=content_hash,
    )
    duration = time.monotonic() - started
    result = postprocess(
        result,
        options=options,
        family=family,
        filename=document.filename,
        duration_seconds=duration,
        cached=False,
    )
    store.save(content_hash, options, result)
    return ExtractionOutcome(
        document=document,
        result=result,
        cached=False,
        duration_seconds=time.monotonic() - started,
    )


def persist_extraction(document: Document, outcome: ExtractionOutcome) -> Document:
    """Write extraction fields to the document row (no chunking yet)."""

    if outcome.error or outcome.result is None:
        document.status = Document.Status.FAILED
        document.stage = "failed"
        document.last_error = outcome.error or "Extraction produced no result"
        document.extraction_report = {
            "version": EXTRACTION_VERSION,
            "error": document.last_error,
            "warnings": [document.last_error],
        }
        document.save(
            update_fields=["status", "stage", "last_error", "extraction_report", "updated_at"]
        )
        return document

    result = outcome.result
    document.language = result.language if result.language in {"fa", "ar", "en", "mixed"} else "unknown"
    document.page_count = result.page_count
    document.ocr_page_count = result.ocr_page_count
    document.low_confidence_blocks = result.low_confidence_blocks
    document.ocr_confidence = result.average_ocr_confidence
    document.extraction_report = result.report
    document.status = Document.Status.EXTRACTING
    document.stage = "extracted"
    document.progress = (
        EXTRACTION_PROGRESS_WITH_OCR
        if result.ocr_page_count
        else EXTRACTION_PROGRESS_WITHOUT_OCR
    )
    document.last_error = ""
    document.save(
        update_fields=[
            "language",
            "page_count",
            "ocr_page_count",
            "low_confidence_blocks",
            "ocr_confidence",
            "extraction_report",
            "status",
            "stage",
            "progress",
            "last_error",
            "updated_at",
        ]
    )
    return document


def run_extraction(
    document: Document,
    *,
    options: ExtractionOptions | None = None,
    ocr_engine: OCREngine | None = None,
    use_cache: bool = True,
    store: ExtractionStore | None = None,
) -> ExtractionOutcome:
    """Job-friendly wrapper: failures are recorded on the document, not raised."""

    document.status = Document.Status.EXTRACTING
    document.stage = "extracting"
    document.progress = 5
    document.last_error = ""
    document.save(update_fields=["status", "stage", "progress", "last_error", "updated_at"])
    try:
        outcome = extract_document(
            document,
            options=options,
            ocr_engine=ocr_engine,
            use_cache=use_cache,
            store=store,
        )
    except Exception as exc:
        logger.exception("Extraction failed for document %s", document.pk)
        outcome = ExtractionOutcome(
            document=document,
            error=f"{type(exc).__name__}: {exc}",
        )
    persist_extraction(document, outcome)
    return outcome


def block_to_dict(block: TextBlock) -> dict[str, Any]:
    """Convenience for management commands and debugging."""

    return block.to_dict()


def block_type_counts(result: ExtractionResult) -> dict[str, int]:
    return dict(Counter(block.block_type.value for block in result.blocks))


__all__ = [
    "BlockType",
    "ExtractionOutcome",
    "build_report",
    "extract_document",
    "persist_extraction",
    "postprocess",
    "run_extraction",
]
