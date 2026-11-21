"""Upload, content sniffing, deduplication and cleanup tests (Milestone 3)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings

from apps.documents.models import Document, DocumentChunk
from apps.documents.services import (
    EmptyFileError,
    FilenameConflictError,
    UnsupportedFileTypeError,
    UploadTooLargeError,
    clear_temp_uploads,
    delete_document,
    register_upload,
    sanitize_filename,
    sniff_file,
)

PDF_A = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\nA\n"
PDF_B = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\nB\n"
PERSIAN_TEXT = "این یک سند آزمایشی فارسی است.\nخط دوم.\n".encode()


def upload(name: str, content: bytes, content_type: str = "application/octet-stream"):
    return SimpleUploadedFile(name, content, content_type=content_type)


def files_under_media() -> list[Path]:
    root = Path(settings.MEDIA_ROOT)
    return [
        path
        for path in root.rglob("*")
        if path.is_file() and "tmp" not in path.relative_to(root).parts
    ]


def docx_bytes() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", "<w:document/>")
    return buffer.getvalue()


@pytest.mark.django_db
def test_upload_creates_document_and_file():
    result = register_upload(upload("report.pdf", PDF_A, "application/pdf"))
    assert result.created is True
    assert result.document.status == Document.Status.UPLOADED
    assert result.document.mime_type == "application/pdf"
    assert result.document.extension == "pdf"
    assert result.document.content_hash == __import__("hashlib").sha256(PDF_A).hexdigest()
    assert result.document.file_size == len(PDF_A)
    assert Path(result.document.file.path).is_file()
    assert Path(result.document.file.path).is_relative_to(Path(settings.MEDIA_ROOT))
    assert len(files_under_media()) == 1


@pytest.mark.django_db
def test_filename_without_extension_gets_detected_extension():
    result = register_upload(upload("report", PDF_A))
    assert result.document.filename == "report.pdf"
    assert result.document.extension == "pdf"


@pytest.mark.django_db
def test_path_traversal_is_sanitized():
    result = register_upload(upload("../../etc/passwd.pdf", PDF_A))
    assert result.document.filename == "passwd.pdf"
    assert Path(result.document.file.path).is_relative_to(Path(settings.MEDIA_ROOT))
    assert ".." not in Path(result.document.file.path).parts


@pytest.mark.django_db
def test_unicode_filename_is_preserved_safely():
    result = register_upload(upload("گزارش‌نهایی.PDF", PERSIAN_TEXT))
    assert result.document.filename == "گزارش‌نهایی.PDF"
    assert result.document.normalized_filename == "گزارش‌نهایی.pdf"
    assert result.document.extension == "txt"
    assert Path(result.document.file.path).is_file()


@pytest.mark.django_db
def test_content_sniffing_beats_extension():
    result = register_upload(upload("fake.txt", PDF_A))
    assert result.detected.family == "pdf"
    assert result.document.mime_type == "application/pdf"
    assert result.document.extension == "pdf"

    text_result = register_upload(upload("fake.pdf", PERSIAN_TEXT))
    assert text_result.detected.family == "text"
    assert text_result.document.mime_type == "text/plain"


@pytest.mark.django_db
def test_docx_zip_is_detected_by_container_contents():
    result = register_upload(upload("document.bin", docx_bytes()))
    assert result.detected.family == "docx"
    assert result.document.mime_type.endswith("wordprocessingml.document")
    assert result.document.extension == "docx"


@pytest.mark.django_db
def test_html_and_csv_are_detected_by_content():
    html = b"<!doctype html><html><body><h1>Hello</h1></body></html>"
    result = register_upload(upload("page.bin", html))
    assert result.detected.family == "html"
    assert result.document.mime_type == "text/html"

    csv_content = b"name,age\nAli,30\nSara,25\n"
    result = register_upload(upload("data.bin", csv_content))
    assert result.detected.family == "csv"
    assert result.document.mime_type == "text/csv"


@pytest.mark.django_db
def test_unsupported_binary_is_rejected_without_orphans():
    with pytest.raises(UnsupportedFileTypeError):
        register_upload(upload("binary.dat", b"\x00\x01\x02\x03\x04\x05"))
    assert Document.objects.count() == 0
    assert files_under_media() == []


@pytest.mark.django_db
def test_empty_file_is_rejected():
    with pytest.raises(EmptyFileError):
        register_upload(upload("empty.txt", b""))
    assert Document.objects.count() == 0


@pytest.mark.django_db
@override_settings(MAX_UPLOAD_SIZE=10)
def test_oversized_file_is_rejected():
    with pytest.raises(UploadTooLargeError):
        register_upload(upload("large.txt", b"a" * 100))
    assert Document.objects.count() == 0
    assert files_under_media() == []


@pytest.mark.django_db
def test_identical_upload_changes_nothing():
    first = register_upload(upload("same.txt", PERSIAN_TEXT))
    second = register_upload(upload("same.txt", PERSIAN_TEXT))
    assert second.identical is True
    assert second.document.pk == first.document.pk
    assert Document.objects.count() == 1
    assert second.document.version == 1
    assert len(files_under_media()) == 1


@pytest.mark.django_db
def test_replace_same_filename_is_atomic_and_removes_old_file_and_chunks():
    first = register_upload(upload("replace.txt", PERSIAN_TEXT))
    document = first.document
    DocumentChunk.objects.create(
        document=document, ordinal=0, text="old chunk", content_hash="a" * 64
    )
    old_path = Path(document.file.path)
    old_hash = document.content_hash

    second = register_upload(upload("replace.txt", b"new content\n"))
    assert second.replaced is True
    assert second.document.pk == document.pk
    assert second.document.version == 2
    assert second.document.content_hash != old_hash
    assert second.document.chunks.count() == 0
    assert not old_path.exists()
    assert Path(second.document.file.path).is_file()
    assert len(files_under_media()) == 1


@pytest.mark.django_db
def test_duplicate_content_under_new_filename_is_not_indexed_twice():
    first = register_upload(upload("first.txt", PERSIAN_TEXT))
    second = register_upload(upload("second.txt", PERSIAN_TEXT))
    assert second.duplicate_content is True
    assert second.document.pk == first.document.pk
    assert Document.objects.count() == 1
    assert Document.objects.get().filename == "first.txt"
    assert len(files_under_media()) == 1


@pytest.mark.django_db
def test_rename_existing_for_duplicate_content():
    first = register_upload(upload("first.txt", PERSIAN_TEXT))
    renamed = register_upload(upload("second.txt", PERSIAN_TEXT), rename_existing=True)
    assert renamed.renamed is True
    assert renamed.document.pk == first.document.pk
    assert renamed.document.filename == "second.txt"
    assert renamed.document.normalized_filename == "second.txt"
    assert Document.objects.count() == 1
    assert len(files_under_media()) == 1


@pytest.mark.django_db
def test_rename_conflict_is_rejected():
    register_upload(upload("first.txt", PERSIAN_TEXT))
    register_upload(upload("second.txt", b"different content\n"))
    with pytest.raises(FilenameConflictError):
        register_upload(upload("second.txt", PERSIAN_TEXT), rename_existing=True)
    assert Document.objects.count() == 2


@pytest.mark.django_db
def test_delete_removes_file_and_chunks():
    result = register_upload(upload("delete.txt", PERSIAN_TEXT))
    document = result.document
    DocumentChunk.objects.create(
        document=document, ordinal=0, text="chunk", content_hash="b" * 64
    )
    path = Path(document.file.path)
    delete_document(document)
    assert not path.exists()
    assert Document.objects.count() == 0
    assert DocumentChunk.objects.count() == 0
    assert files_under_media() == []


@pytest.mark.django_db
def test_no_orphans_after_upload_replace_duplicate_delete():
    first = register_upload(upload("a.txt", PERSIAN_TEXT))
    register_upload(upload("a.txt", b"replacement\n"))
    register_upload(upload("b.txt", b"replacement\n"))
    delete_document(Document.objects.get(pk=first.document.pk))
    assert Document.objects.count() == 0
    assert files_under_media() == []


@pytest.mark.django_db
def test_same_content_different_filename_case_is_identical():
    first = register_upload(upload("Report.TXT", PERSIAN_TEXT))
    second = register_upload(upload("report.txt", PERSIAN_TEXT))
    assert second.identical is True
    assert second.document.pk == first.document.pk
    assert Document.objects.count() == 1


@pytest.mark.django_db
def test_same_filename_casefold_with_new_content_replaces():
    first = register_upload(upload("Report.TXT", PERSIAN_TEXT))
    second = register_upload(upload("report.txt", b"different\n"))
    assert second.replaced is True
    assert second.document.pk == first.document.pk
    assert second.document.version == 2


@pytest.mark.django_db
def test_clear_temp_uploads():
    temp_dir = Path(settings.MEDIA_ROOT) / "tmp"
    temp_dir.mkdir(parents=True, exist_ok=True)
    (temp_dir / "upload-abc.part").write_bytes(b"partial")
    assert clear_temp_uploads() == 1
    assert not (temp_dir / "upload-abc.part").exists()


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("../../etc/passwd.pdf", "passwd.pdf"),
        ("..\\..\\evil.txt", "evil.txt"),
        ("a/b/c.txt", "c.txt"),
        ("..", "upload"),
        ("", "upload"),
    ],
)
def test_sanitize_filename(raw: str, expected: str):
    assert sanitize_filename(raw) == expected


def test_sniff_file_rejects_unknown(tmp_path):
    path = tmp_path / "unknown.bin"
    path.write_bytes(b"\x00\x01\x02\x03")
    with pytest.raises(UnsupportedFileTypeError):
        sniff_file(path)
