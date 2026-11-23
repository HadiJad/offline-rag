"""Extraction pipeline, report, cache and document persistence tests (M4)."""

from __future__ import annotations

import json

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.documents.models import Document
from apps.documents.services import register_upload
from apps.ingestion.extractors import ExtractionOptions
from apps.ingestion.ocr import TesseractOCREngine
from apps.ingestion.pipeline import (
    EXTRACTION_PROGRESS_WITH_OCR,
    EXTRACTION_PROGRESS_WITHOUT_OCR,
    extract_document,
    run_extraction,
)
from apps.ingestion.store import ExtractionStore
from tests.unit.ingestion_helpers import write_pdf, write_scanned_pdf


def upload(name: str, content: bytes, content_type: str = "application/octet-stream"):
    return register_upload(SimpleUploadedFile(name, content, content_type=content_type))


@pytest.mark.django_db
def test_text_extraction_persists_report_language_offsets_and_cache(tmp_path):
    result = upload(
        "persian.txt",
        "این یک سند فارسی است.\n\nخط دوم برای آزمایش.".encode(),
        "text/plain",
    )
    document = result.document
    store = ExtractionStore(tmp_path / "store")
    outcome = run_extraction(document, store=store)
    assert outcome.ok, outcome.error
    assert outcome.cached is False
    document.refresh_from_db()
    assert document.status == Document.Status.EXTRACTING
    assert document.stage == "extracted"
    assert document.progress == EXTRACTION_PROGRESS_WITHOUT_OCR
    assert document.language == "fa"
    assert document.page_count == 1
    report = document.extraction_report
    assert report["format"] == "text"
    assert report["block_count"] == len(outcome.result.blocks)
    assert report["char_count"] == len(outcome.result.text)
    assert report["cached"] is False
    assert report["warnings"] == []

    full_text = outcome.result.text
    for block in outcome.result.blocks:
        assert block.source_start is not None
        assert block.source_end is not None
        assert full_text[block.source_start : block.source_end] == block.text

    second = run_extraction(document, store=store)
    assert second.cached is True
    document.refresh_from_db()
    assert document.extraction_report["cached"] is True


@pytest.mark.django_db
def test_option_change_invalidates_extraction_cache(tmp_path):
    result = upload("doc.txt", b"A plain English document for caching.", "text/plain")
    document = result.document
    store = ExtractionStore(tmp_path / "store")
    options_a = ExtractionOptions(ocr_enabled=False)
    options_b = ExtractionOptions(ocr_enabled=True)
    first = extract_document(document, options=options_a, store=store)
    assert first.cached is False
    assert store.load(document.content_hash, options_a) is not None
    assert store.load(document.content_hash, options_b) is None
    assert extract_document(document, options=options_a, store=store).cached is True


@pytest.mark.django_db
def test_scanned_pdf_reports_ocr_progress(tmp_path):
    engine = TesseractOCREngine(languages="eng", auto_rotate=False)
    if not engine.available() or "eng" not in engine.installed_languages():
        pytest.skip("Tesseract English data is not installed")
    path = write_scanned_pdf(tmp_path / "scan.pdf")
    result = upload("scan.pdf", path.read_bytes(), "application/pdf")
    document = result.document
    options = ExtractionOptions(ocr_page_psm=6, ocr_auto_rotate=False)
    outcome = run_extraction(
        document,
        options=options,
        ocr_engine=engine,
        store=ExtractionStore(tmp_path / "store"),
    )
    assert outcome.ok, outcome.error
    document.refresh_from_db()
    assert document.status == Document.Status.EXTRACTING
    assert document.progress == EXTRACTION_PROGRESS_WITH_OCR
    assert document.ocr_page_count == 1
    assert document.ocr_confidence and document.ocr_confidence > 0
    assert document.extraction_report["ocr"]["page_count"] == 1
    assert document.extraction_report["ocr"]["block_count"] >= 1
    assert any("ocr_page" in warning for warning in document.extraction_report["warnings"])


@pytest.mark.django_db
def test_extraction_failure_is_persisted(tmp_path):
    result = upload(
        "broken.pdf",
        b"%PDF-1.4\nthis is not a valid pdf at all",
        "application/pdf",
    )
    document = result.document
    outcome = run_extraction(document, store=ExtractionStore(tmp_path / "store"))
    assert outcome.ok is False
    assert outcome.error
    document.refresh_from_db()
    assert document.status == Document.Status.FAILED
    assert document.stage == "failed"
    assert document.last_error
    assert document.extraction_report["error"] == document.last_error


@pytest.mark.django_db
def test_report_page_details_can_be_truncated(tmp_path):
    path = write_pdf(tmp_path / "two.pdf")
    result = upload("two.pdf", path.read_bytes(), "application/pdf")
    document = result.document
    options = ExtractionOptions(ocr_enabled=False, max_pages_in_report=1)
    outcome = extract_document(document, options=options, store=ExtractionStore(tmp_path / "store"))
    assert outcome.result.page_count == 2
    report = outcome.result.report
    assert len(report["pages"]) == 1
    assert report["pages_truncated"] is True


def test_extraction_store_roundtrip_and_corruption(tmp_path):
    from apps.ingestion.extractors import extract_file
    from tests.unit.ingestion_helpers import write_text

    path = write_text(tmp_path / "doc.txt", "Persian: این یک متن است.")
    result = extract_file(path)
    result.language = "fa"
    options = ExtractionOptions()
    store = ExtractionStore(tmp_path / "store")
    saved = store.save("abc123", options, result)
    assert saved is not None and saved.is_file()
    loaded = store.load("abc123", options)
    assert loaded is not None
    assert loaded.text == result.text
    assert loaded.metadata["cached"] is True

    saved.write_text("{broken", encoding="utf-8")
    assert store.load("abc123", options) is None
    assert not saved.exists()

    saved.parent.mkdir(parents=True, exist_ok=True)
    saved.write_text(
        json.dumps({"version": "old", "result": {}}),
        encoding="utf-8",
    )
    assert store.load("abc123", options) is None
