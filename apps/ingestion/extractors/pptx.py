"""PPTX extraction: slide titles, text, tables, pictures, charts and notes."""

from __future__ import annotations

import io
import logging
from typing import Any

from apps.ingestion.extractors.base import (
    CAPTION_START,
    LIST_MARKER,
    ExtractionContext,
    ExtractionError,
    Extractor,
    SectionTracker,
    hash_bytes,
    is_probably_decorative_image,
    make_block,
    markdown_table,
    table_groups,
)
from apps.ingestion.types import BlockType, ExtractionResult

logger = logging.getLogger(__name__)


class PPTXExtractor(Extractor):
    name = "python-pptx"
    families = ("pptx",)

    def extract(self, context: ExtractionContext) -> ExtractionResult:
        try:
            from pptx import Presentation
            from pptx.enum.shapes import MSO_SHAPE_TYPE
        except ImportError as exc:  # pragma: no cover - pinned dependency
            raise ExtractionError("python-pptx is not installed; cannot read PPTX files") from exc

        try:
            presentation = Presentation(str(context.path))
        except Exception as exc:
            raise ExtractionError(f"Could not open PPTX: {exc}") from exc

        result = ExtractionResult(
            page_count=len(presentation.slides),
            metadata={"format": "pptx", "extractor": self.name, "paginated": True},
        )
        options = context.options
        seen_images: set[str] = set()
        ocr_warnings: set[str] = set()
        skipped_charts = 0
        for index, slide in enumerate(presentation.slides, start=1):
            tracker = SectionTracker()
            title_shape = slide.shapes.title
            title_text = title_shape.text.strip() if title_shape is not None else ""
            if title_text:
                tracker.update(title_text, 1)
                block = make_block(
                    title_text,
                    block_type=BlockType.HEADING,
                    page_number=index,
                    section_path=tracker.current,
                    metadata={"source": "slide_title"},
                    options=options,
                    repair_lines=False,
                )
                if block is not None:
                    result.blocks.append(block)
            for shape in slide.shapes:
                if title_shape is not None and shape.shape_id == title_shape.shape_id:
                    continue
                skipped_charts += self._handle_shape(
                    shape,
                    context,
                    index,
                    tracker,
                    result,
                    seen_images,
                    ocr_warnings,
                    MSO_SHAPE_TYPE,
                    options,
                )
            notes = self._notes_text(slide)
            if notes:
                block = make_block(
                    notes,
                    block_type=BlockType.FOOTNOTE,
                    page_number=index,
                    section_path=tracker.current,
                    metadata={"source": "slide_notes"},
                    options=options,
                    repair_lines=False,
                )
                if block is not None:
                    result.blocks.append(block)
        if skipped_charts:
            result.warnings.append(f"charts_skipped:{skipped_charts}")
        result.warnings.extend(sorted(ocr_warnings))
        if not result.blocks:
            result.warnings.append("pptx_has_no_extractable_text")
        return result

    # ------------------------------------------------------------------
    def _handle_shape(
        self,
        shape: Any,
        context: ExtractionContext,
        page_number: int,
        tracker: SectionTracker,
        result: ExtractionResult,
        seen_images: set[str],
        ocr_warnings: set[str],
        shape_type_enum: Any,
        options: Any,
    ) -> int:
        charts = 0
        try:
            if shape.shape_type == shape_type_enum.GROUP:
                for child in shape.shapes:
                    charts += self._handle_shape(
                        child,
                        context,
                        page_number,
                        tracker,
                        result,
                        seen_images,
                        ocr_warnings,
                        shape_type_enum,
                        options,
                    )
                return charts
        except Exception:
            logger.debug("Could not traverse a PPTX group", exc_info=True)

        if getattr(shape, "has_table", False):
            rows = []
            for row in shape.table.rows:
                rows.append([cell.text for cell in row.cells])
            for group, part in table_groups(
                rows, rows_per_block=options.table_rows_per_block
            ):
                markdown = markdown_table(group)
                block = make_block(
                    markdown,
                    block_type=BlockType.TABLE,
                    page_number=page_number,
                    section_path=tracker.current,
                    metadata={"source": "pptx_table", "part": part},
                    options=options,
                    repair_lines=False,
                )
                if block is not None:
                    result.blocks.append(block)
            return charts

        if getattr(shape, "has_chart", False):
            charts = 1
            try:
                title = shape.chart.chart_title.text_frame.text.strip()
            except Exception:
                title = ""
            if title:
                block = make_block(
                    title,
                    block_type=BlockType.CAPTION,
                    page_number=page_number,
                    section_path=tracker.current,
                    metadata={"source": "pptx_chart_title"},
                    options=options,
                    repair_lines=False,
                )
                if block is not None:
                    result.blocks.append(block)
            return charts

        if getattr(shape, "shape_type", None) == shape_type_enum.PICTURE:
            self._ocr_picture(
                shape,
                context,
                page_number,
                tracker,
                result,
                seen_images,
                ocr_warnings,
                options,
            )
            return charts

        if getattr(shape, "has_text_frame", False):
            for paragraph in shape.text_frame.paragraphs:
                text = paragraph.text.strip()
                if not text:
                    continue
                block_type = BlockType.TEXT
                if getattr(paragraph, "level", 0) > 0 or LIST_MARKER.match(text):
                    block_type = BlockType.LIST
                elif CAPTION_START.match(text):
                    block_type = BlockType.CAPTION
                block = make_block(
                    text,
                    block_type=block_type,
                    page_number=page_number,
                    section_path=tracker.current,
                    metadata={"source": "slide_text"},
                    options=options,
                    repair_lines=False,
                )
                if block is not None:
                    result.blocks.append(block)
        return charts

    def _ocr_picture(
        self,
        shape: Any,
        context: ExtractionContext,
        page_number: int,
        tracker: SectionTracker,
        result: ExtractionResult,
        seen_images: set[str],
        ocr_warnings: set[str],
        options: Any,
    ) -> None:
        if not options.ocr_enabled or not options.ocr_embedded_images:
            ocr_warnings.add("ocr_disabled_for_embedded_images")
            return
        engine = context.ocr()
        if engine is None:
            ocr_warnings.add("ocr_unavailable")
            return
        try:
            data = shape.image.blob
            content_type = shape.image.content_type
        except Exception:
            return
        if not data or len(data) < options.ocr_min_image_bytes:
            return
        digest = hash_bytes(data)
        if digest in seen_images:
            return
        seen_images.add(digest)
        try:
            from PIL import Image

            with Image.open(io.BytesIO(data)) as image:
                width, height = image.size
        except Exception:
            width = height = 0
        if (
            width
            and height
            and (
                width < options.ocr_min_image_width
                or height < options.ocr_min_image_height
                or is_probably_decorative_image(width, height)
            )
        ):
            return
        try:
            ocr = engine.recognize(
                data,
                psm=options.ocr_image_psm,
                auto_rotate=options.ocr_auto_rotate,
            )
        except Exception as exc:
            logger.warning("OCR failed for a PPTX picture: %s", exc)
            ocr_warnings.add("pptx_image_ocr_failed")
            return
        if not ocr.text.strip():
            return
        for item in ocr.blocks:
            block = make_block(
                item.text,
                block_type=BlockType.IMAGE_TEXT,
                page_number=page_number,
                section_path=tracker.current,
                ocr=True,
                ocr_confidence=item.confidence,
                metadata={"source": "pptx_image", "content_type": content_type},
                options=options,
                repair_lines=True,
            )
            if block is not None:
                result.blocks.append(block)
        ocr_warnings.update(ocr.warnings)

    @staticmethod
    def _notes_text(slide: Any) -> str:
        try:
            notes = slide.notes_slide
            if notes is None:
                return ""
            frame = notes.notes_text_frame
            return (frame.text if frame is not None else "").strip()
        except Exception:
            return ""
