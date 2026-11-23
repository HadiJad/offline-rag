"""Shared extraction data structures.

All extractors return an :class:`ExtractionResult` containing ordered
:class:`TextBlock` objects plus a per-page/per-document report.  The block is the
unit that later becomes a chunk; it keeps page, section, OCR confidence and
language metadata so citations remain precise.

The classes are plain dataclasses (not Django models) so extraction can be
tested without a database and cached as JSON.  ``to_dict``/``from_dict`` are
the stable serialisation contract used by :mod:`apps.ingestion.store`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class BlockType(str, Enum):
    TEXT = "text"
    HEADING = "heading"
    LIST = "list"
    TABLE = "table"
    IMAGE_TEXT = "image_text"
    FOOTNOTE = "footnote"
    CAPTION = "caption"
    QUESTION = "question"


def _block_type(value: Any) -> BlockType:
    if isinstance(value, BlockType):
        return value
    try:
        return BlockType(str(value))
    except ValueError:
        return BlockType.TEXT


@dataclass
class TextBlock:
    text: str
    block_type: BlockType = BlockType.TEXT
    page_number: int | None = None
    bbox: tuple[float, float, float, float] | None = None
    section_path: str = ""
    ocr: bool = False
    ocr_confidence: float | None = None
    language: str = ""
    source_start: int | None = None
    source_end: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.block_type = _block_type(self.block_type)
        self.text = str(self.text or "").strip()
        if self.bbox is not None:
            self.bbox = tuple(float(value) for value in self.bbox)  # type: ignore[assignment]

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "block_type": self.block_type.value,
            "page_number": self.page_number,
            "bbox": list(self.bbox) if self.bbox else None,
            "section_path": self.section_path,
            "ocr": self.ocr,
            "ocr_confidence": self.ocr_confidence,
            "language": self.language,
            "source_start": self.source_start,
            "source_end": self.source_end,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> TextBlock:
        bbox = payload.get("bbox")
        return cls(
            text=str(payload.get("text", "")),
            block_type=_block_type(payload.get("block_type", "text")),
            page_number=(
                int(payload["page_number"])
                if payload.get("page_number") is not None
                else None
            ),
            bbox=tuple(float(value) for value in bbox) if bbox else None,
            section_path=str(payload.get("section_path", "")),
            ocr=bool(payload.get("ocr", False)),
            ocr_confidence=(
                float(payload["ocr_confidence"])
                if payload.get("ocr_confidence") is not None
                else None
            ),
            language=str(payload.get("language", "")),
            source_start=(
                int(payload["source_start"])
                if payload.get("source_start") is not None
                else None
            ),
            source_end=(
                int(payload["source_end"])
                if payload.get("source_end") is not None
                else None
            ),
            metadata=dict(payload.get("metadata") or {}),
        )


@dataclass
class PageResult:
    page_number: int
    blocks: list[TextBlock] = field(default_factory=list)
    width: float = 0.0
    height: float = 0.0
    native_text_quality: float = 0.0
    ocr_text_quality: float | None = None
    used_ocr: bool = False
    ocr_confidence: float | None = None
    warnings: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def text(self) -> str:
        return "\n\n".join(block.text for block in self.blocks if block.text)

    def to_dict(self) -> dict[str, Any]:
        return {
            "page_number": self.page_number,
            "width": self.width,
            "height": self.height,
            "native_text_quality": round(self.native_text_quality, 4),
            "ocr_text_quality": (
                round(self.ocr_text_quality, 4) if self.ocr_text_quality is not None else None
            ),
            "used_ocr": self.used_ocr,
            "ocr_confidence": self.ocr_confidence,
            "warnings": self.warnings,
            "block_count": len(self.blocks),
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> PageResult:
        return cls(
            page_number=int(payload.get("page_number", 0)),
            blocks=[TextBlock.from_dict(item) for item in payload.get("blocks") or ()],
            width=float(payload.get("width", 0.0)),
            height=float(payload.get("height", 0.0)),
            native_text_quality=float(payload.get("native_text_quality", 0.0)),
            ocr_text_quality=(
                float(payload["ocr_text_quality"])
                if payload.get("ocr_text_quality") is not None
                else None
            ),
            used_ocr=bool(payload.get("used_ocr", False)),
            ocr_confidence=(
                float(payload["ocr_confidence"])
                if payload.get("ocr_confidence") is not None
                else None
            ),
            warnings=list(payload.get("warnings") or ()),
            metadata=dict(payload.get("metadata") or {}),
        )


@dataclass
class ExtractionResult:
    blocks: list[TextBlock] = field(default_factory=list)
    pages: list[PageResult] = field(default_factory=list)
    page_count: int = 0
    language: str = "unknown"
    warnings: list[str] = field(default_factory=list)
    report: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def text(self) -> str:
        return "\n\n".join(block.text for block in self.blocks if block.text)

    @property
    def ocr_page_count(self) -> int:
        return sum(1 for page in self.pages if page.used_ocr)

    @property
    def low_confidence_blocks(self) -> int:
        threshold = 55.0
        return sum(
            1
            for block in self.blocks
            if block.ocr and block.ocr_confidence is not None and block.ocr_confidence < threshold
        )

    @property
    def average_ocr_confidence(self) -> float | None:
        values = [
            block.ocr_confidence
            for block in self.blocks
            if block.ocr and block.ocr_confidence is not None
        ]
        return round(sum(values) / len(values), 2) if values else None

    def to_dict(self) -> dict[str, Any]:
        return {
            "blocks": [block.to_dict() for block in self.blocks],
            "pages": [page.to_dict() for page in self.pages],
            "page_count": self.page_count,
            "language": self.language,
            "warnings": self.warnings,
            "report": self.report,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> ExtractionResult:
        return cls(
            blocks=[TextBlock.from_dict(item) for item in payload.get("blocks") or ()],
            pages=[PageResult.from_dict(item) for item in payload.get("pages") or ()],
            page_count=int(payload.get("page_count", 0)),
            language=str(payload.get("language", "unknown")),
            warnings=list(payload.get("warnings") or ()),
            report=dict(payload.get("report") or {}),
            metadata=dict(payload.get("metadata") or {}),
        )
