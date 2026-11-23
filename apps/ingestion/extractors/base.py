"""Extraction interfaces, options and shared text/table helpers.

Extractors are deliberately small adapters: they turn one file format into
ordered :class:`~apps.ingestion.types.TextBlock` objects and page results.  All
cross-cutting behaviour (language detection, safe display cleanup, section
tracking, table markdown, OCR injection) lives here so every format behaves the
same way and is covered by the same tests.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from abc import ABC, abstractmethod
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from django.conf import settings

from apps.ingestion.cache import RasterCache, raster_key
from apps.ingestion.ocr import (
    OCREngine,
    OCRResult,
    PreprocessOptions,
    TesseractOCREngine,
)
from apps.ingestion.types import BlockType, ExtractionResult, PageResult, TextBlock
from apps.nlp.language import detect_language
from apps.nlp.normalize import normalize_display, repair_extracted_text

logger = logging.getLogger(__name__)

EXTRACTION_VERSION = "2026-11-21.1"

LIST_MARKER = re.compile(
    r"^\s*(?:[-*•–—]|\(?\d+[.)]|\(?[A-Za-z][.)]|\(?[\u0621-\u064A][.)])\s+"
)
CAPTION_START = re.compile(
    r"^\s*(?:figure|fig\.?|table|chart|image|شکل|تصویر|نمودار|جدول)\s*[\d۰-۹٠-٩]",
    re.IGNORECASE,
)


class ExtractionError(Exception):
    """Base class for extraction failures that should be shown to the user."""


class UnsupportedFormatError(ExtractionError):
    """No extractor is registered for the detected file family."""


class EncryptedDocumentError(ExtractionError):
    """The document is password protected and cannot be read offline."""


@dataclass(frozen=True)
class ExtractionOptions:
    """Configuration for one extraction run.

    Values come from Django settings by default but can be overridden per call
    (the tests use this to disable OCR or inject a fake engine).  The
    fingerprint is part of the extraction cache key, so changing an option
    never reuses a stale result.
    """

    ocr_enabled: bool = True
    ocr_embedded_images: bool = True
    ocr_min_image_width: int = 80
    ocr_min_image_height: int = 40
    ocr_min_image_bytes: int = 1024
    ocr_page_psm: int = 3
    ocr_image_psm: int = 6
    ocr_dpi: int = 300
    ocr_auto_rotate: bool = True
    ocr_binarize: bool = False
    pdf_quality_threshold: float = 0.55
    pdf_repair_reversal: bool = True
    pdf_ocr_fallback: bool = True
    pdf_max_pages: int = 0
    max_image_pixels: int = 40_000_000
    table_rows_per_block: int = 40
    repair_persian_spacing: bool = False
    language_min_chars: int = 12
    max_pages_in_report: int = 500

    @classmethod
    def from_settings(cls) -> ExtractionOptions:
        return cls(
            ocr_enabled=bool(getattr(settings, "OCR_ENABLED", True)),
            ocr_embedded_images=bool(getattr(settings, "OCR_EMBEDDED_IMAGES", True)),
            ocr_min_image_width=int(getattr(settings, "OCR_MIN_IMAGE_WIDTH", 80)),
            ocr_min_image_height=int(getattr(settings, "OCR_MIN_IMAGE_HEIGHT", 40)),
            ocr_min_image_bytes=int(getattr(settings, "OCR_MIN_IMAGE_BYTES", 1024)),
            ocr_page_psm=int(getattr(settings, "OCR_PAGE_PSM", 3)),
            ocr_image_psm=int(getattr(settings, "OCR_IMAGE_PSM", 6)),
            ocr_dpi=int(getattr(settings, "OCR_DPI", 300)),
            ocr_auto_rotate=bool(getattr(settings, "OCR_AUTO_ROTATE", True)),
            ocr_binarize=bool(getattr(settings, "OCR_BINARIZE", False)),
            pdf_quality_threshold=float(
                getattr(settings, "PDF_TEXT_QUALITY_THRESHOLD", 0.55)
            ),
            pdf_repair_reversal=bool(getattr(settings, "PDF_REPAIR_REVERSAL", True)),
            pdf_ocr_fallback=bool(getattr(settings, "PDF_OCR_FALLBACK", True)),
            pdf_max_pages=int(getattr(settings, "PDF_MAX_PAGES", 0)),
            max_image_pixels=int(getattr(settings, "OCR_MAX_IMAGE_PIXELS", 40_000_000)),
            table_rows_per_block=int(getattr(settings, "TABLE_ROWS_PER_BLOCK", 40)),
            repair_persian_spacing=bool(
                getattr(settings, "EXTRACTION_REPAIR_PERSIAN_SPACING", False)
            ),
            language_min_chars=int(getattr(settings, "EXTRACTION_LANGUAGE_MIN_CHARS", 12)),
            max_pages_in_report=int(getattr(settings, "EXTRACTION_MAX_REPORT_PAGES", 500)),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "ocr_enabled": self.ocr_enabled,
            "ocr_embedded_images": self.ocr_embedded_images,
            "ocr_min_image_width": self.ocr_min_image_width,
            "ocr_min_image_height": self.ocr_min_image_height,
            "ocr_min_image_bytes": self.ocr_min_image_bytes,
            "ocr_page_psm": self.ocr_page_psm,
            "ocr_image_psm": self.ocr_image_psm,
            "ocr_dpi": self.ocr_dpi,
            "ocr_auto_rotate": self.ocr_auto_rotate,
            "ocr_binarize": self.ocr_binarize,
            "pdf_quality_threshold": self.pdf_quality_threshold,
            "pdf_repair_reversal": self.pdf_repair_reversal,
            "pdf_ocr_fallback": self.pdf_ocr_fallback,
            "pdf_max_pages": self.pdf_max_pages,
            "max_image_pixels": self.max_image_pixels,
            "table_rows_per_block": self.table_rows_per_block,
            "repair_persian_spacing": self.repair_persian_spacing,
            "language_min_chars": self.language_min_chars,
            "max_pages_in_report": self.max_pages_in_report,
        }

    def fingerprint(self) -> str:
        payload = json.dumps(self.to_dict(), sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass
class ExtractionContext:
    """Everything an extractor needs, including an injectable OCR engine."""

    path: Path
    options: ExtractionOptions = field(default_factory=ExtractionOptions.from_settings)
    ocr_engine: OCREngine | None = None
    content_hash: str = ""
    file_hash: str = ""
    raster_cache: RasterCache | None = None
    _ocr_checked: bool = field(default=False, init=False, repr=False)

    def __post_init__(self) -> None:
        self.path = Path(self.path)
        if self.raster_cache is None:
            self.raster_cache = RasterCache()

    def ensure_file_hash(self) -> str:
        if self.file_hash:
            return self.file_hash
        digest = hashlib.sha256()
        with self.path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        self.file_hash = digest.hexdigest()
        return self.file_hash

    def ocr(self) -> OCREngine | None:
        """Return an available OCR engine, or None when OCR is unavailable.

        Tesseract discovery is lazy: text-only documents never pay the cost of
        probing the binary.  An explicitly injected engine is always honoured.
        """

        if not self.options.ocr_enabled:
            return None
        if self.ocr_engine is not None:
            return self.ocr_engine
        if self._ocr_checked:
            return None
        self._ocr_checked = True
        engine = TesseractOCREngine(
            languages=getattr(settings, "OCR_LANGUAGES", "fas+ara+eng"),
            dpi=self.options.ocr_dpi,
            auto_rotate=self.options.ocr_auto_rotate,
            preprocess_options=PreprocessOptions(binarize=self.options.ocr_binarize),
        )
        if not engine.available():
            logger.warning("Tesseract is not available; OCR-dependent content will be skipped")
            return None
        self.ocr_engine = engine
        return engine

    def render_page(self, page: Any, page_number: int) -> bytes:
        """Render a PyMuPDF page to PNG, using the raster cache when possible."""

        import pymupdf

        cache = self.raster_cache
        key = raster_key(
            self.content_hash or self.ensure_file_hash(),
            page_number,
            dpi=self.options.ocr_dpi,
            colorspace="gray",
        )
        if cache is not None:
            cached = cache.get(key)
            if cached is not None:
                return cached
        pixmap = page.get_pixmap(
            dpi=self.options.ocr_dpi, colorspace=pymupdf.csGRAY, alpha=False
        )
        png = pixmap.tobytes("png")
        if cache is not None:
            cache.set(key, png)
        return png


class Extractor(ABC):
    """Interface implemented by every format adapter."""

    name = "extractor"
    families: tuple[str, ...] = ()

    @abstractmethod
    def extract(self, context: ExtractionContext) -> ExtractionResult:
        ...


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------
def clean_text(
    text: str,
    *,
    repair_lines: bool = True,
    repair_persian: bool = False,
) -> str:
    """Safe display cleanup; optionally join PDF-style broken lines."""

    cleaned = normalize_display(text)
    if not cleaned:
        return ""
    if repair_lines:
        cleaned = repair_extracted_text(cleaned, repair_persian=repair_persian)
        cleaned = normalize_display(cleaned)
    return cleaned.strip()


def detect_block_language(text: str, *, minimum_chars: int = 12) -> str:
    if len(text.strip()) < minimum_chars:
        return ""
    return detect_language(text).code


def make_block(
    text: str,
    *,
    block_type: BlockType = BlockType.TEXT,
    page_number: int | None = None,
    bbox: Sequence[float] | None = None,
    section_path: str = "",
    ocr: bool = False,
    ocr_confidence: float | None = None,
    language: str = "",
    metadata: dict[str, Any] | None = None,
    options: ExtractionOptions | None = None,
    repair_lines: bool = True,
) -> TextBlock | None:
    """Create a cleaned block, returning None for empty content."""

    cleaned = clean_text(
        text,
        repair_lines=repair_lines,
        repair_persian=bool(options and options.repair_persian_spacing),
    )
    if not cleaned:
        return None
    minimum = options.language_min_chars if options is not None else 12
    return TextBlock(
        text=cleaned,
        block_type=block_type,
        page_number=page_number,
        bbox=tuple(float(value) for value in bbox) if bbox else None,
        section_path=section_path,
        ocr=ocr,
        ocr_confidence=ocr_confidence,
        language=language or detect_block_language(cleaned, minimum_chars=minimum),
        metadata=dict(metadata or {}),
    )


class SectionTracker:
    """Maintain a heading stack and produce ``A > B > C`` section paths."""

    def __init__(self) -> None:
        self._stack: list[tuple[int, str]] = []

    def update(self, heading: str, level: int) -> str:
        heading = " ".join(heading.split())
        if not heading:
            return self.current
        level = max(1, min(int(level), 9))
        while self._stack and self._stack[-1][0] >= level:
            self._stack.pop()
        self._stack.append((level, heading))
        return self.current

    @property
    def current(self) -> str:
        return " > ".join(text for _, text in self._stack)

    def reset(self) -> None:
        self._stack.clear()


def markdown_table(rows: Iterable[Sequence[Any]], *, header: bool = True) -> str:
    """Render a table as Markdown, preserving cell text and column count."""

    cleaned_rows: list[list[str]] = []
    for row in rows:
        cells = []
        for cell in row:
            value = "" if cell is None else str(cell)
            value = " ".join(value.replace("\r", " ").replace("\n", " ").split())
            value = value.replace("|", "\\|")
            cells.append(value)
        if any(cells):
            cleaned_rows.append(cells)
    if not cleaned_rows:
        return ""
    width = max(len(row) for row in cleaned_rows)
    padded = [row + [""] * (width - len(row)) for row in cleaned_rows]
    lines: list[str] = []
    if header:
        lines.append("| " + " | ".join(padded[0]) + " |")
        lines.append("| " + " | ".join("---" for _ in range(width)) + " |")
        body = padded[1:]
    else:
        lines.append("| " + " | ".join(f"Column {i + 1}" for i in range(width)) + " |")
        lines.append("| " + " | ".join("---" for _ in range(width)) + " |")
        body = padded
    lines.extend("| " + " | ".join(row) + " |" for row in body)
    return "\n".join(lines)


def table_groups(
    rows: Sequence[Sequence[Any]], *, rows_per_block: int = 40
) -> list[tuple[list[list[str]], int]]:
    """Split a table into blocks, repeating the header row in every block."""

    cleaned: list[list[str]] = []
    for row in rows:
        cells = ["" if cell is None else str(cell).strip() for cell in row]
        if any(cells):
            cleaned.append(cells)
    if not cleaned:
        return []
    if rows_per_block <= 0:
        rows_per_block = 40
    header = cleaned[0]
    body = cleaned[1:]
    if not body:
        return [([header], 0)]
    groups: list[tuple[list[list[str]], int]] = []
    step = max(1, rows_per_block - 1)
    for index, start in enumerate(range(0, len(body), step)):
        groups.append(([header, *body[start : start + step]], index))
    return groups


def plain_text_blocks(
    text: str,
    *,
    page_number: int | None,
    section_path: str = "",
    ocr: bool = False,
    ocr_confidence: float | None = None,
    metadata: dict[str, Any] | None = None,
    options: ExtractionOptions | None = None,
) -> list[TextBlock]:
    """Turn repaired/OCR text into paragraph blocks without dropping content."""

    paragraphs = re.split(r"\n\s*\n", text.replace("\r\n", "\n").replace("\r", "\n"))
    if len(paragraphs) == 1:
        paragraphs = [line for line in text.splitlines() if line.strip()]
    blocks: list[TextBlock] = []
    for paragraph in paragraphs:
        block_type = BlockType.TEXT
        stripped = paragraph.strip()
        if LIST_MARKER.match(stripped):
            block_type = BlockType.LIST
        elif stripped.startswith("#"):
            block_type = BlockType.HEADING
        block = make_block(
            stripped,
            block_type=block_type,
            page_number=page_number,
            section_path=section_path,
            ocr=ocr,
            ocr_confidence=ocr_confidence,
            metadata=metadata,
            options=options,
        )
        if block is not None:
            blocks.append(block)
    return blocks


def ocr_blocks_to_text_blocks(
    result: OCRResult,
    *,
    page_number: int | None,
    section_path: str = "",
    metadata: dict[str, Any] | None = None,
    options: ExtractionOptions | None = None,
) -> list[TextBlock]:
    blocks: list[TextBlock] = []
    for item in result.blocks:
        payload = dict(metadata or {})
        payload.update(
            {
                "ocr_engine": result.metadata.get("engine", "ocr"),
                "ocr_languages": list(result.languages),
                "ocr_script": result.metadata.get("script", ""),
            }
        )
        block = make_block(
            item.text,
            block_type=BlockType.TEXT,
            page_number=page_number,
            bbox=item.bbox,
            section_path=section_path,
            ocr=True,
            ocr_confidence=item.confidence,
            metadata=payload,
            options=options,
            repair_lines=True,
        )
        if block is not None:
            blocks.append(block)
    return blocks


def decode_text_bytes(raw: bytes) -> tuple[str, str, list[str]]:
    """Decode a text file, preferring UTF-8 and then Arabic Windows codepages."""

    warnings: list[str] = []
    if not raw:
        return "", "utf-8", ["empty_file"]
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return raw.decode("utf-16"), "utf-16", warnings
        except UnicodeDecodeError:
            warnings.append("utf16_decode_failed")
    for encoding in ("utf-8-sig", "utf-8"):
        try:
            return raw.decode(encoding), encoding, warnings
        except UnicodeDecodeError:
            continue
    for encoding in ("cp1256", "windows-1256", "iso-8859-6"):
        try:
            text = raw.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
        if sum(1 for char in text if char.isprintable() or char.isspace()) / max(1, len(text)) > 0.9:
            warnings.append(f"decoded_as_{encoding}")
            return text, encoding, warnings
    warnings.append("decoded_as_latin1")
    return raw.decode("latin-1", errors="replace"), "latin-1", warnings


def read_text_file(path: str | Path) -> tuple[str, str, list[str]]:
    return decode_text_bytes(Path(path).read_bytes())


def hash_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def is_probably_decorative_image(width: int, height: int) -> bool:
    """Reject tiny icons, rules and extremely elongated decorations."""

    if width < 20 or height < 20:
        return True
    ratio = width / max(1, height)
    return ratio > 12 or ratio < 1 / 12


def bbox_overlap_ratio(
    inner: Sequence[float] | None, outer: Sequence[float] | None
) -> float:
    if not inner or not outer or len(inner) < 4 or len(outer) < 4:
        return 0.0
    left = max(float(inner[0]), float(outer[0]))
    top = max(float(inner[1]), float(outer[1]))
    right = min(float(inner[2]), float(outer[2]))
    bottom = min(float(inner[3]), float(outer[3]))
    if right <= left or bottom <= top:
        return 0.0
    intersection = (right - left) * (bottom - top)
    area = max(1.0, (float(inner[2]) - float(inner[0])) * (float(inner[3]) - float(inner[1])))
    return intersection / area


def page_with_blocks(
    page_number: int,
    blocks: list[TextBlock],
    *,
    width: float = 0.0,
    height: float = 0.0,
    native_quality: float = 0.0,
    ocr_quality: float | None = None,
    used_ocr: bool = False,
    ocr_confidence: float | None = None,
    warnings: Iterable[str] = (),
    metadata: dict[str, Any] | None = None,
) -> PageResult:
    return PageResult(
        page_number=page_number,
        blocks=blocks,
        width=width,
        height=height,
        native_text_quality=native_quality,
        ocr_text_quality=ocr_quality,
        used_ocr=used_ocr,
        ocr_confidence=ocr_confidence,
        warnings=list(warnings),
        metadata=dict(metadata or {}),
    )
