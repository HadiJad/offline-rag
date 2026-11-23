"""Upload validation, content sniffing, deduplication and atomic replacement.

The service is deliberately independent of Django views so it can be called by
the upload UI, management commands and tests.  Content type is determined from
bytes (with ZIP container inspection for Office/EPUB), never from the filename
extension alone.
"""

from __future__ import annotations

import csv
import hashlib
import io
import logging
import os
import re
import tempfile
import unicodedata
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from django.conf import settings
from django.core.files.storage import default_storage
from django.db import transaction

from apps.documents.models import Document, normalize_filename_for_identity

logger = logging.getLogger(__name__)

TEXT_SAMPLE_BYTES = 1_000_000
MAX_FILENAME_BYTES = 180
ZIP_MAX_ENTRIES = 20_000
ZIP_MAX_UNCOMPRESSED = 4 * 1024 * 1024 * 1024


class UploadError(Exception):
    """Base class for upload validation failures."""


class EmptyFileError(UploadError):
    pass


class UploadTooLargeError(UploadError):
    pass


class UnsupportedFileTypeError(UploadError):
    pass


class FilenameConflictError(UploadError):
    pass


@dataclass(frozen=True)
class DetectedFileType:
    family: str
    mime: str
    extension: str


@dataclass(frozen=True)
class TempUpload:
    path: Path
    size: int
    sha256: str


@dataclass(frozen=True)
class ValidatedUpload:
    temp: TempUpload
    detected: DetectedFileType
    safe_filename: str
    normalized_filename: str


@dataclass(frozen=True)
class UploadResult:
    document: Document
    created: bool = False
    replaced: bool = False
    identical: bool = False
    duplicate_content: bool = False
    renamed: bool = False
    detected: DetectedFileType | None = None
    message: str = ""

    @property
    def ok(self) -> bool:
        return True


_MIME_BY_FAMILY = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "epub": "application/epub+zip",
    "text": "text/plain",
    "markdown": "text/markdown",
    "csv": "text/csv",
    "html": "text/html",
    "png": "image/png",
    "jpeg": "image/jpeg",
    "tiff": "image/tiff",
    "webp": "image/webp",
    "gif": "image/gif",
    "bmp": "image/bmp",
}

_EXT_BY_FAMILY = {
    "pdf": "pdf",
    "docx": "docx",
    "pptx": "pptx",
    "xlsx": "xlsx",
    "epub": "epub",
    "text": "txt",
    "markdown": "md",
    "csv": "csv",
    "html": "html",
    "png": "png",
    "jpeg": "jpg",
    "tiff": "tiff",
    "webp": "webp",
    "gif": "gif",
    "bmp": "bmp",
}

_HTML_RE = re.compile(r"<\s*(?:!doctype\s+html|html|head|body|div|p|table|article)\b", re.I)
_MULTISPACE_RE = re.compile(r"\s+")


def sanitize_filename(filename: str, *, fallback: str = "upload") -> str:
    """Return a safe basename: no path traversal, controls, or absurd length."""

    raw = unicodedata.normalize("NFKC", str(filename or "")).replace("\\", "/")
    base = PurePosixPath(raw).name
    base = "".join(
        char
        for char in base
        if (char.isprintable() or char == "\u200c") and char not in {"\x00", "/"}
    )
    base = base.strip().strip(".")
    base = _MULTISPACE_RE.sub(" ", base)
    if not base or base in {".", ".."}:
        base = fallback
    if len(base.encode("utf-8")) > MAX_FILENAME_BYTES:
        suffix = PurePosixPath(base).suffix
        stem = base[: -len(suffix)] if suffix else base
        max_stem_bytes = max(1, MAX_FILENAME_BYTES - len(suffix.encode("utf-8")))
        encoded = stem.encode("utf-8")[:max_stem_bytes]
        stem = encoded.decode("utf-8", errors="ignore") or fallback
        base = f"{stem}{suffix}"
    return base


def _ensure_extension(filename: str, extension: str) -> str:
    if PurePosixPath(filename).suffix:
        return filename
    return f"{filename}.{extension}" if extension else filename


def _read_bytes(path: Path, limit: int | None = None) -> bytes:
    with path.open("rb") as handle:
        return handle.read() if limit is None else handle.read(limit)


def _looks_text(raw: bytes) -> str | None:
    if not raw:
        return ""
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return raw.decode("utf-16")
        except UnicodeDecodeError:
            return None
    for encoding in ("utf-8-sig", "utf-8"):
        try:
            text = raw.decode(encoding)
        except UnicodeDecodeError:
            continue
        printable = sum(1 for char in text if char.isprintable() or char in "\n\r\t")
        if text and printable / len(text) >= 0.85:
            return text
    return None


def _looks_html(text: str) -> bool:
    return bool(_HTML_RE.search(text[:8000]))


def _looks_csv(text: str) -> bool:
    sample = "\n".join(line for line in text.splitlines()[:30] if line.strip())
    if not sample or len(sample) > 200_000:
        return False
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        return False
    rows = list(csv.reader(io.StringIO(sample), dialect))
    rows = [row for row in rows if any(cell.strip() for cell in row)]
    if len(rows) < 2:
        return False
    widths = {len(row) for row in rows[:10]}
    return len(widths) == 1 and next(iter(widths)) >= 2


def _sniff_zip(path: Path) -> DetectedFileType | None:
    try:
        with zipfile.ZipFile(path) as archive:
            infos = archive.infolist()
            if len(infos) > ZIP_MAX_ENTRIES:
                raise UnsupportedFileTypeError("ZIP container has too many entries")
            if sum(info.file_size for info in infos) > ZIP_MAX_UNCOMPRESSED:
                raise UnsupportedFileTypeError("ZIP container is too large when expanded")
            names = {info.filename for info in infos}
            if "word/document.xml" in names:
                return DetectedFileType("docx", _MIME_BY_FAMILY["docx"], "docx")
            if "ppt/presentation.xml" in names:
                return DetectedFileType("pptx", _MIME_BY_FAMILY["pptx"], "pptx")
            if "xl/workbook.xml" in names:
                return DetectedFileType("xlsx", _MIME_BY_FAMILY["xlsx"], "xlsx")
            if "mimetype" in names:
                try:
                    mimetype = archive.read("mimetype")[:100]
                except KeyError:
                    mimetype = b""
                if mimetype.startswith(b"application/epub+zip"):
                    return DetectedFileType("epub", _MIME_BY_FAMILY["epub"], "epub")
    except zipfile.BadZipFile:
        return None
    return None


def sniff_file(path: str | Path, *, filename: str | None = None) -> DetectedFileType:
    """Detect the real file family from bytes, not from the extension.

    ``filename`` is an optional original-name hint used only to distinguish
    plain text from Markdown, which are byte-identical.  Binary formats are
    always identified from their magic bytes/container structure.
    """

    file_path = Path(path)
    name_for_suffix = filename or str(file_path)
    head = _read_bytes(file_path, 64)
    if head.startswith(b"%PDF-"):
        return DetectedFileType("pdf", _MIME_BY_FAMILY["pdf"], "pdf")
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return DetectedFileType("png", _MIME_BY_FAMILY["png"], "png")
    if head.startswith(b"\xff\xd8\xff"):
        return DetectedFileType("jpeg", _MIME_BY_FAMILY["jpeg"], "jpg")
    if head.startswith((b"II*\x00", b"MM\x00*")):
        return DetectedFileType("tiff", _MIME_BY_FAMILY["tiff"], "tiff")
    if head.startswith(b"GIF87a") or head.startswith(b"GIF89a"):
        return DetectedFileType("gif", _MIME_BY_FAMILY["gif"], "gif")
    if head.startswith(b"BM"):
        return DetectedFileType("bmp", _MIME_BY_FAMILY["bmp"], "bmp")
    if len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return DetectedFileType("webp", _MIME_BY_FAMILY["webp"], "webp")
    if head.startswith(b"PK\x03\x04"):
        detected = _sniff_zip(file_path)
        if detected:
            return detected
        raise UnsupportedFileTypeError("Unsupported or malformed ZIP-based document")

    raw = _read_bytes(file_path, TEXT_SAMPLE_BYTES)
    text = _looks_text(raw)
    if text is None:
        raise UnsupportedFileTypeError("Unsupported binary file type")
    if _looks_html(text):
        return DetectedFileType("html", _MIME_BY_FAMILY["html"], "html")
    if _looks_csv(text):
        return DetectedFileType("csv", _MIME_BY_FAMILY["csv"], "csv")
    # Markdown is still plain text; the subtype is only used by extraction.
    if PurePosixPath(name_for_suffix).suffix.lower() in {".md", ".markdown"}:
        return DetectedFileType("markdown", _MIME_BY_FAMILY["markdown"], "md")
    return DetectedFileType("text", _MIME_BY_FAMILY["text"], "txt")


def save_uploaded_file(uploaded_file) -> TempUpload:
    """Stream an UploadedFile to a temp file while hashing and enforcing size."""

    max_size = int(getattr(settings, "MAX_UPLOAD_SIZE", 200 * 1024 * 1024))
    temp_dir = Path(settings.MEDIA_ROOT) / "tmp"
    temp_dir.mkdir(parents=True, exist_ok=True)
    descriptor, temp_name = tempfile.mkstemp(prefix="upload-", suffix=".part", dir=temp_dir)
    temp_path = Path(temp_name)
    digest = hashlib.sha256()
    size = 0
    try:
        with os.fdopen(descriptor, "wb") as handle:
            for chunk in uploaded_file.chunks():
                if not chunk:
                    continue
                size += len(chunk)
                if size > max_size:
                    raise UploadTooLargeError(
                        f"File exceeds the maximum upload size of {max_size} bytes"
                    )
                digest.update(chunk)
                handle.write(chunk)
        if size == 0:
            raise EmptyFileError("The uploaded file is empty")
        return TempUpload(path=temp_path, size=size, sha256=digest.hexdigest())
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise


def validate_uploaded_file(
    temp: TempUpload,
    original_name: str,
    *,
    declared_content_type: str = "",
) -> ValidatedUpload:
    detected = sniff_file(temp.path, filename=original_name)
    allowed = set(getattr(settings, "ALLOWED_UPLOAD_MIME_TYPES", ()))
    if allowed and detected.mime not in allowed:
        raise UnsupportedFileTypeError(f"File type {detected.mime!r} is not allowed")
    safe_name = _ensure_extension(sanitize_filename(original_name), detected.extension)
    normalized = normalize_filename_for_identity(safe_name)
    return ValidatedUpload(
        temp=temp,
        detected=detected,
        safe_filename=safe_name,
        normalized_filename=normalized,
    )


def _final_relative_path(content_hash: str, safe_filename: str) -> str:
    return f"documents/{content_hash[:2]}/{content_hash[:16]}_{safe_filename}"


def _move_to_media(temp_path: Path, relative_path: str) -> Path:
    destination = Path(settings.MEDIA_ROOT) / relative_path
    destination.parent.mkdir(parents=True, exist_ok=True)
    os.replace(temp_path, destination)
    return destination


def _reset_document_fields(document: Document, validated: ValidatedUpload, relative_path: str) -> None:
    document.filename = validated.safe_filename
    document.normalized_filename = validated.normalized_filename
    document.content_hash = validated.temp.sha256
    document.file.name = relative_path
    document.file_size = validated.temp.size
    document.mime_type = validated.detected.mime
    document.extension = validated.detected.extension
    document.status = Document.Status.UPLOADED
    document.stage = "upload"
    document.progress = 0
    document.language = ""
    document.page_count = 0
    document.chunk_count = 0
    document.ocr_page_count = 0
    document.low_confidence_blocks = 0
    document.ocr_confidence = None
    document.extraction_report = {}
    document.last_error = ""
    document.job_id = ""
    document.indexed_at = None
    # The replacement has not been indexed yet; stale retrieval metadata would
    # make the UI and the job payload claim an index that no longer exists.
    metadata = dict(document.metadata or {})
    metadata.pop("retrieval", None)
    document.metadata = metadata


def _delete_old_file(file_name: str, new_name: str) -> None:
    if not file_name or file_name == new_name:
        return
    try:
        default_storage.delete(file_name)
    except Exception:  # pragma: no cover - filesystem failure is logged, not fatal
        logger.exception("Could not delete old document file %s", file_name)


def register_upload(
    uploaded_file,
    *,
    original_name: str | None = None,
    rename_existing: bool = False,
) -> UploadResult:
    """Validate, deduplicate and store one upload.

    Semantics
    ---------
    - same normalized filename + same hash: identical, nothing changes;
    - same normalized filename + different hash: replace atomically (same row,
      version incremented, old chunks/files removed);
    - same hash + different filename: duplicate content; not indexed twice.
      ``rename_existing=True`` renames the existing document instead;
    - otherwise: create a new document.
    """

    name = original_name or getattr(uploaded_file, "name", "upload")
    temp = save_uploaded_file(uploaded_file)
    try:
        validated = validate_uploaded_file(
            temp, name, declared_content_type=getattr(uploaded_file, "content_type", "")
        )
    except Exception:
        temp.path.unlink(missing_ok=True)
        raise

    content_hash = validated.temp.sha256
    normalized_name = validated.normalized_filename

    # 1) Content already exists somewhere.
    duplicate = Document.objects.filter(content_hash=content_hash).order_by("id").first()
    if duplicate is not None:
        if duplicate.normalized_filename == normalized_name:
            validated.temp.path.unlink(missing_ok=True)
            return UploadResult(
                document=duplicate,
                identical=True,
                detected=validated.detected,
                message="Identical content; nothing changed.",
            )
        if rename_existing:
            conflict = (
                Document.objects.filter(normalized_filename=normalized_name)
                .exclude(pk=duplicate.pk)
                .first()
            )
            if conflict is not None:
                validated.temp.path.unlink(missing_ok=True)
                raise FilenameConflictError(
                    f"The filename {validated.safe_filename!r} already belongs to another document"
                )
            duplicate.filename = validated.safe_filename
            duplicate.normalized_filename = normalized_name
            duplicate.save(update_fields=["filename", "normalized_filename", "updated_at"])
            validated.temp.path.unlink(missing_ok=True)
            return UploadResult(
                document=duplicate,
                renamed=True,
                detected=validated.detected,
                message=f"Content already existed; renamed to {validated.safe_filename!r}.",
            )
        validated.temp.path.unlink(missing_ok=True)
        return UploadResult(
            document=duplicate,
            duplicate_content=True,
            detected=validated.detected,
            message=(
                f"This content already exists as {duplicate.filename!r}; "
                "it was not indexed twice."
            ),
        )

    # 2) Same filename with different content -> replace in place.
    existing = Document.objects.filter(normalized_filename=normalized_name).first()
    relative_path = _final_relative_path(content_hash, validated.safe_filename)
    final_path = _move_to_media(validated.temp.path, relative_path)

    if existing is not None:
        old_file_name = existing.file.name
        try:
            with transaction.atomic():
                try:
                    from apps.retrieval.indexing import remove_document_from_indexes

                    remove_document_from_indexes(existing, strict=False)
                except Exception:  # pragma: no cover - index cleanup must not block replacement
                    logger.exception(
                        "Could not clean retrieval indexes for replaced document %s",
                        existing.pk,
                    )
                existing.chunks.all().delete()
                _reset_document_fields(existing, validated, relative_path)
                existing.version += 1
                existing.save()
        except Exception:
            final_path.unlink(missing_ok=True)
            raise
        _delete_old_file(old_file_name, relative_path)
        logger.info("Replaced document %s (version %s)", existing.pk, existing.version)
        return UploadResult(
            document=existing,
            replaced=True,
            detected=validated.detected,
            message=f"Replaced the previous version of {validated.safe_filename!r}.",
        )

    # 3) Brand new document.
    try:
        with transaction.atomic():
            document = Document.objects.create(
                filename=validated.safe_filename,
                normalized_filename=normalized_name,
                content_hash=content_hash,
                file=relative_path,
                file_size=validated.temp.size,
                mime_type=validated.detected.mime,
                extension=validated.detected.extension,
            )
    except Exception:
        final_path.unlink(missing_ok=True)
        raise
    logger.info("Created document %s (%s)", document.pk, validated.detected.family)
    return UploadResult(
        document=document,
        created=True,
        detected=validated.detected,
        message=f"Uploaded {validated.safe_filename!r}.",
    )


def delete_document(document: Document) -> None:
    """Delete DB rows (cascading chunks) and the stored file."""

    document.delete()


def clear_temp_uploads() -> int:
    """Remove abandoned ``*.part`` files from the temp upload directory."""

    temp_dir = Path(settings.MEDIA_ROOT) / "tmp"
    if not temp_dir.is_dir():
        return 0
    removed = 0
    for path in temp_dir.glob("upload-*.part"):
        try:
            path.unlink()
            removed += 1
        except OSError:  # pragma: no cover
            logger.warning("Could not remove temp upload %s", path)
    return removed
