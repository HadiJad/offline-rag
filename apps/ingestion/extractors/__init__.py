"""Format registry for the ingestion extractors.

``extract_file`` is the only entry point the pipeline needs.  The detected file
family comes from byte sniffing (``apps.documents.services.sniff_file``), so a
misleading extension cannot select the wrong parser.
"""

from __future__ import annotations

from pathlib import Path

from apps.ingestion.extractors.base import (
    EXTRACTION_VERSION,
    EncryptedDocumentError,
    ExtractionContext,
    ExtractionError,
    ExtractionOptions,
    Extractor,
    UnsupportedFormatError,
)
from apps.ingestion.extractors.docx import DOCXExtractor
from apps.ingestion.extractors.image import ImageExtractor
from apps.ingestion.extractors.pdf import PDFExtractor
from apps.ingestion.extractors.pptx import PPTXExtractor
from apps.ingestion.extractors.spreadsheet import CSVExtractor, XLSXExtractor
from apps.ingestion.extractors.text import (
    EPUBExtractor,
    HTMLExtractor,
    MarkdownExtractor,
    TextExtractor,
)
from apps.ingestion.ocr import OCREngine
from apps.ingestion.types import ExtractionResult
from apps.nlp.language import detect_language

_EXTRACTOR_LIST: tuple[Extractor, ...] = (
    PDFExtractor(),
    DOCXExtractor(),
    PPTXExtractor(),
    XLSXExtractor(),
    CSVExtractor(),
    HTMLExtractor(),
    MarkdownExtractor(),
    TextExtractor(),
    EPUBExtractor(),
    ImageExtractor(),
)

EXTRACTORS: dict[str, Extractor] = {
    family: extractor for extractor in _EXTRACTOR_LIST for family in extractor.families
}
SUPPORTED_FAMILIES = tuple(sorted(EXTRACTORS))


def get_extractor(family: str) -> Extractor:
    try:
        return EXTRACTORS[family.lower()]
    except KeyError as exc:
        raise UnsupportedFormatError(
            f"No extractor is registered for file family {family!r}. "
            f"Supported families: {', '.join(SUPPORTED_FAMILIES)}"
        ) from exc


def extract_file(
    path: str | Path,
    *,
    family: str | None = None,
    options: ExtractionOptions | None = None,
    ocr_engine: OCREngine | None = None,
    content_hash: str = "",
    file_hash: str = "",
) -> ExtractionResult:
    """Extract one file into ordered blocks.

    ``family`` is normally omitted and detected from bytes.  Callers that have
    already sniffed the file (the upload service does) can pass it to avoid a
    second read.
    """

    file_path = Path(path)
    if not file_path.is_file():
        raise ExtractionError(f"File does not exist: {file_path}")
    if family is None:
        from apps.documents.services import UnsupportedFileTypeError, sniff_file

        try:
            family = sniff_file(file_path).family
        except UnsupportedFileTypeError as exc:
            raise UnsupportedFormatError(str(exc)) from exc
    extractor = get_extractor(family)
    context = ExtractionContext(
        path=file_path,
        options=options or ExtractionOptions.from_settings(),
        ocr_engine=ocr_engine,
        content_hash=content_hash,
        file_hash=file_hash,
    )
    result = extractor.extract(context)
    result.metadata.setdefault("extractor", extractor.name)
    result.metadata.setdefault("format", family)
    result.metadata.setdefault("extraction_version", EXTRACTION_VERSION)
    if result.language in {"", "unknown"} and result.text.strip():
        result.language = detect_language(result.text).code
    return result


__all__ = [
    "EXTRACTORS",
    "SUPPORTED_FAMILIES",
    "EXTRACTION_VERSION",
    "EncryptedDocumentError",
    "ExtractionContext",
    "ExtractionError",
    "ExtractionOptions",
    "ExtractionResult",
    "Extractor",
    "UnsupportedFormatError",
    "extract_file",
    "get_extractor",
]
