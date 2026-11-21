"""Document model and filename identity tests (Milestone 3)."""

from __future__ import annotations

import pytest
from django.db import IntegrityError

from apps.documents.models import (
    Document,
    DocumentChunk,
    normalize_filename_for_identity,
)


def make_document(**overrides) -> Document:
    values = {
        "filename": "sample.txt",
        "normalized_filename": "sample.txt",
        "content_hash": "a" * 64,
        "file": "documents/aa/sample.txt",
        "file_size": 10,
        "mime_type": "text/plain",
        "extension": "txt",
    }
    values.update(overrides)
    return Document.objects.create(**values)


@pytest.mark.django_db
def test_document_str_and_defaults():
    document = make_document()
    assert str(document) == "sample.txt (uploaded)"
    assert document.status == Document.Status.UPLOADED
    assert document.progress == 0
    assert document.version == 1
    assert document.display_language == "unknown"
    assert document.is_ready is False


@pytest.mark.django_db
def test_normalized_filename_is_unique():
    make_document(filename="a.txt", normalized_filename="a.txt")
    with pytest.raises(IntegrityError):
        make_document(filename="a.txt", normalized_filename="a.txt", content_hash="b" * 64)


@pytest.mark.django_db
def test_document_save_computes_identity_and_extension():
    document = Document.objects.create(
        filename="  Report  ",
        content_hash="c" * 64,
        file="documents/cc/report.pdf",
        file_size=1,
        mime_type="application/pdf",
        extension="pdf",
    )
    assert document.normalized_filename == "report"
    assert document.extension == "pdf"


@pytest.mark.django_db
def test_chunks_cascade_with_document():
    document = make_document()
    DocumentChunk.objects.create(
        document=document,
        ordinal=0,
        text="متن",
        content_hash="d" * 64,
    )
    DocumentChunk.objects.create(
        document=document,
        ordinal=1,
        text="more",
        content_hash="e" * 64,
    )
    assert document.chunks.count() == 2
    document.delete()
    assert DocumentChunk.objects.count() == 0


@pytest.mark.django_db
def test_chunk_ordinal_unique_per_document():
    document = make_document()
    DocumentChunk.objects.create(document=document, ordinal=0, text="a", content_hash="d" * 64)
    with pytest.raises(IntegrityError):
        DocumentChunk.objects.create(
            document=document, ordinal=0, text="b", content_hash="e" * 64
        )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Report.PDF", "report.pdf"),
        ("  spaced   name.txt ", "spaced name.txt"),
        ("../../etc/passwd.pdf", "passwd.pdf"),
        ("folder\\file.docx", "file.docx"),
        ("گزارش‌نهایی.PDF", "گزارش‌نهایی.pdf"),
    ],
)
def test_filename_identity_normalization(raw: str, expected: str):
    assert normalize_filename_for_identity(raw) == expected
