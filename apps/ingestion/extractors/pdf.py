"""PDF extraction with text-layer quality scoring, reversal repair and OCR.

The text layer is tried first because it preserves structure and exact glyphs.
Persian/Arabic PDFs frequently expose presentation forms, reversed runs or a
missing text layer, so each page is scored.  A poor page is repaired and/or
rasterised and OCRed, and the better text wins.  Embedded images are OCRed
separately when the page text is trustworthy, so figures and scanned excerpts
inside an otherwise digital PDF are not silently lost.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any

from apps.ingestion.extractors.base import (
    CAPTION_START,
    LIST_MARKER,
    ExtractionContext,
    ExtractionError,
    Extractor,
    SectionTracker,
    bbox_overlap_ratio,
    hash_bytes,
    is_probably_decorative_image,
    make_block,
    markdown_table,
    ocr_blocks_to_text_blocks,
    page_with_blocks,
    plain_text_blocks,
)
from apps.ingestion.ocr import OCRError, OCRResult
from apps.ingestion.quality import (
    ReversalRepair,
    needs_ocr,
    repair_reversed_text,
    score_text_quality,
)
from apps.ingestion.types import BlockType, ExtractionResult, PageResult, TextBlock

logger = logging.getLogger(__name__)


class PDFExtractor(Extractor):
    name = "pymupdf"
    families = ("pdf",)

    def extract(self, context: ExtractionContext) -> ExtractionResult:
        try:
            import pymupdf
        except ImportError as exc:  # pragma: no cover - pinned dependency
            raise ExtractionError("PyMuPDF is not installed; cannot read PDF files") from exc

        try:
            document = pymupdf.open(context.path)
        except Exception as exc:
            raise ExtractionError(f"Could not open PDF: {exc}") from exc

        try:
            if getattr(document, "needs_pass", False):
                raise ExtractionError("The PDF is password protected and cannot be read")
            total_pages = int(document.page_count)
            result = ExtractionResult(
                page_count=total_pages,
                metadata={
                    "format": "pdf",
                    "extractor": self.name,
                    "pdf_version": getattr(document, "metadata", {}).get("format", ""),
                    "paginated": True,
                },
            )
            if total_pages == 0:
                result.warnings.append("pdf_has_no_pages")
                return result

            tracker = SectionTracker()
            seen_images: set[str] = set()
            max_pages = context.options.pdf_max_pages
            for index in range(total_pages):
                if max_pages and index >= max_pages:
                    result.warnings.append(f"page_limit_reached:{max_pages}")
                    break
                page = document[index]
                page_result = self._extract_page(
                    context,
                    document,
                    page,
                    index + 1,
                    tracker,
                    seen_images,
                    result,
                )
                result.pages.append(page_result)
                result.blocks.extend(page_result.blocks)
            result.page_count = len(result.pages)
            return result
        finally:
            document.close()

    # ------------------------------------------------------------------
    # One page
    # ------------------------------------------------------------------
    def _extract_page(
        self,
        context: ExtractionContext,
        document: Any,
        page: Any,
        page_number: int,
        tracker: SectionTracker,
        seen_images: set[str],
        result: ExtractionResult,
    ) -> PageResult:
        options = context.options
        width = float(page.rect.width)
        height = float(page.rect.height)
        native_text = page.get_text("text") or ""
        native_quality = score_text_quality(native_text)
        repaired = ReversalRepair(native_text, False, "disabled", native_quality.score, native_quality.score)
        if options.pdf_repair_reversal and native_text.strip():
            repaired = repair_reversed_text(native_text)

        warnings: list[str] = []
        metadata: dict[str, Any] = {
            "native_chars": len(native_text),
            "native_quality": native_quality.to_dict(),
            "reversal": {
                "changed": repaired.changed,
                "method": repaired.method,
                "original_score": repaired.original_score,
                "repaired_score": repaired.repaired_score,
            },
        }

        if repaired.changed:
            blocks = plain_text_blocks(
                repaired.repaired,
                page_number=page_number,
                section_path=tracker.current,
                metadata={"source": "pdf_text_repaired", "reversal_method": repaired.method},
                options=options,
            )
            warnings.append("reversed_text_repaired:" + repaired.method)
        else:
            blocks = self._native_blocks(
                page, page_number, tracker, width, height, context.options
            )

        table_blocks: list[TextBlock] = []
        if not repaired.changed:
            table_blocks, table_bboxes = self._table_blocks(
                page, page_number, tracker
            )
            if table_bboxes:
                blocks = [
                    block
                    for block in blocks
                    if not any(
                        bbox_overlap_ratio(block.bbox, bbox) > 0.45
                        for bbox in table_bboxes
                    )
                ]
                blocks = self._insert_table_blocks(blocks, table_blocks, table_bboxes)
        metadata["table_count"] = len(table_blocks)

        used_ocr = False
        ocr_confidence: float | None = None
        ocr_quality: float | None = None
        if options.pdf_ocr_fallback and options.ocr_enabled and needs_ocr(
            native_text, threshold=options.pdf_quality_threshold
        ):
            ocr_result, ocr_warnings = self._ocr_page(context, page, page_number)
            warnings.extend(ocr_warnings)
            if ocr_result is not None and ocr_result.text.strip():
                ocr_quality_value = score_text_quality(ocr_result.text)
                ocr_quality = ocr_quality_value.score
                native_better = (
                    native_text.strip()
                    and native_quality.score >= ocr_quality_value.score + 0.01
                )
                if native_better:
                    warnings.append("ocr_not_better_than_text_layer")
                else:
                    blocks = ocr_blocks_to_text_blocks(
                        ocr_result,
                        page_number=page_number,
                        section_path=tracker.current,
                        metadata={"source": "pdf_page_ocr"},
                        options=options,
                    )
                    used_ocr = True
                    ocr_confidence = ocr_result.confidence
                warnings.extend(
                    warning
                    for warning in ocr_result.warnings
                    if warning not in warnings
                )
                metadata["ocr_languages"] = list(ocr_result.languages)
                metadata["ocr_script"] = ocr_result.metadata.get("script", "")
                metadata["ocr_engine"] = ocr_result.metadata.get("engine", "")
            elif not native_text.strip():
                warnings.append("ocr_unavailable" if not options.ocr_enabled else "ocr_returned_no_text")
        elif not native_text.strip() and options.pdf_ocr_fallback:
            warnings.append("ocr_unavailable" if not options.ocr_enabled else "ocr_disabled")

        image_blocks: list[TextBlock] = []
        if options.ocr_embedded_images and options.ocr_enabled and not used_ocr:
            image_blocks, image_warnings = self._embedded_image_blocks(
                context, document, page, page_number, tracker, seen_images, width, height
            )
            warnings.extend(image_warnings)
            blocks.extend(image_blocks)
        metadata["embedded_image_text_blocks"] = len(image_blocks)
        metadata["embedded_image_count"] = len(page.get_images(full=True))

        if not blocks:
            warnings.append("page_has_no_extractable_text")

        unique_warnings = list(dict.fromkeys(warnings))
        page_result = page_with_blocks(
            page_number,
            blocks,
            width=width,
            height=height,
            native_quality=native_quality.score,
            ocr_quality=ocr_quality,
            used_ocr=used_ocr,
            ocr_confidence=ocr_confidence,
            warnings=unique_warnings,
            metadata=metadata,
        )
        if used_ocr:
            result.warnings.append(f"ocr_page:{page_number}")
        return page_result

    # ------------------------------------------------------------------
    # Native text layer
    # ------------------------------------------------------------------
    def _native_blocks(
        self,
        page: Any,
        page_number: int,
        tracker: SectionTracker,
        page_width: float,
        page_height: float,
        options: Any,
    ) -> list[TextBlock]:
        try:
            data = page.get_text("dict")
        except Exception:
            logger.warning("Could not read PDF text dict for page %s", page_number)
            return []
        raw_blocks = data.get("blocks") or []
        weighted_sizes: list[tuple[float, int]] = []
        for raw in raw_blocks:
            if raw.get("type") != 0:
                continue
            for line in raw.get("lines") or []:
                for span in line.get("spans") or []:
                    text = str(span.get("text") or "").strip()
                    if text:
                        weighted_sizes.append((float(span.get("size") or 10.0), len(text)))
        if weighted_sizes:
            total_chars = sum(count for _, count in weighted_sizes)
            body_size = (
                sum(size * count for size, count in weighted_sizes) / max(1, total_chars)
            )
        else:
            body_size = 10.0

        blocks: list[TextBlock] = []
        for raw in raw_blocks:
            if raw.get("type") != 0:
                continue
            line_texts: list[str] = []
            line_sizes: list[tuple[float, int]] = []
            bold_chars = 0
            total_chars = 0
            for line in raw.get("lines") or []:
                text = "".join(str(span.get("text") or "") for span in line.get("spans") or [])
                if text.strip():
                    line_texts.append(text)
                for span in line.get("spans") or []:
                    span_text = str(span.get("text") or "")
                    count = len(span_text.strip())
                    if not count:
                        continue
                    line_sizes.append((float(span.get("size") or body_size), count))
                    total_chars += count
                    if int(span.get("flags") or 0) & 16:
                        bold_chars += count
            text = "\n".join(line_texts).strip()
            if not text:
                continue
            reversal_method = ""
            if options.pdf_repair_reversal and any(
                "\u0600" <= char <= "\u06ff" for char in text
            ):
                repaired_block = repair_reversed_text(text)
                if repaired_block.changed:
                    text = repaired_block.repaired
                    reversal_method = repaired_block.method
            average_size = (
                sum(size * count for size, count in line_sizes) / max(1, total_chars)
                if line_sizes
                else body_size
            )
            bold_ratio = bold_chars / max(1, total_chars)
            bbox = tuple(float(value) for value in raw.get("bbox") or ()) or None
            block_type = BlockType.TEXT
            section_path = tracker.current
            heading = (
                len(line_texts) <= 3
                and len(text) <= 180
                and average_size >= body_size * 1.12
                and not text.rstrip().endswith((".", "?", "!", "؟", "؛", ";", ":"))
            )
            if heading or (bold_ratio >= 0.7 and average_size >= body_size * 1.04 and len(text) <= 120):
                if average_size >= body_size * 1.5:
                    level = 1
                elif average_size >= body_size * 1.25:
                    level = 2
                else:
                    level = 3
                section_path = tracker.update(text, level)
                block_type = BlockType.HEADING
            elif bbox and bbox[1] > page_height * 0.82 and average_size < body_size * 0.92:
                block_type = BlockType.FOOTNOTE
            elif CAPTION_START.match(text):
                block_type = BlockType.CAPTION
            elif LIST_MARKER.match(text):
                block_type = BlockType.LIST

            block = make_block(
                text,
                block_type=block_type,
                page_number=page_number,
                bbox=bbox,
                section_path=section_path,
                metadata={
                    "font_size": round(average_size, 2),
                    "body_font_size": round(body_size, 2),
                    "bold_ratio": round(bold_ratio, 3),
                    **({"reversal_method": reversal_method} if reversal_method else {}),
                },
                options=options,
                repair_lines=block_type
                not in {BlockType.TABLE, BlockType.FOOTNOTE},
            )
            if block is not None:
                blocks.append(block)
        return blocks

    # ------------------------------------------------------------------
    # Tables
    # ------------------------------------------------------------------
    def _table_blocks(
        self, page: Any, page_number: int, tracker: SectionTracker
    ) -> tuple[list[TextBlock], list[tuple[float, float, float, float]]]:
        try:
            finder = page.find_tables()
        except Exception:
            logger.debug("Table detection failed on page %s", page_number, exc_info=True)
            return [], []
        blocks: list[TextBlock] = []
        bboxes: list[tuple[float, float, float, float]] = []
        for table in getattr(finder, "tables", ()) or ():
            try:
                rows = table.extract()
            except Exception:
                logger.debug("Could not extract a table on page %s", page_number, exc_info=True)
                continue
            markdown = markdown_table(rows)
            if not markdown:
                continue
            bbox = tuple(float(value) for value in table.bbox)
            block = make_block(
                markdown,
                block_type=BlockType.TABLE,
                page_number=page_number,
                bbox=bbox,
                section_path=tracker.current,
                metadata={"source": "pdf_table", "row_count": len(rows)},
                repair_lines=False,
            )
            if block is not None:
                blocks.append(block)
                bboxes.append(bbox)
        return blocks, bboxes

    def _insert_table_blocks(
        self,
        blocks: list[TextBlock],
        table_blocks: list[TextBlock],
        table_bboxes: list[tuple[float, float, float, float]],
    ) -> list[TextBlock]:
        """Insert table blocks near their original position without reordering text."""

        merged = list(blocks)
        for table_block, table_bbox in zip(table_blocks, table_bboxes, strict=False):
            insert_at = len(merged)
            for index, block in enumerate(merged):
                if block.bbox and bbox_overlap_ratio(block.bbox, table_bbox) > 0.1:
                    insert_at = index
                    break
                if (
                    block.bbox
                    and block.bbox[1] >= table_bbox[1]
                    and block.bbox[0] <= table_bbox[2]
                ):
                    insert_at = index
                    break
            merged.insert(insert_at, table_block)
        return merged

    # ------------------------------------------------------------------
    # OCR
    # ------------------------------------------------------------------
    def _ocr_page(
        self, context: ExtractionContext, page: Any, page_number: int
    ) -> tuple[OCRResult | None, list[str]]:
        engine = context.ocr()
        if engine is None:
            return None, ["ocr_unavailable"]
        try:
            png = context.render_page(page, page_number)
            result = engine.recognize(
                png,
                psm=context.options.ocr_page_psm,
                auto_rotate=context.options.ocr_auto_rotate,
            )
            return result, []
        except Exception as exc:
            logger.warning("OCR failed on PDF page %s: %s", page_number, exc)
            return None, [f"ocr_failed:page_{page_number}"]

    def _embedded_image_blocks(
        self,
        context: ExtractionContext,
        document: Any,
        page: Any,
        page_number: int,
        tracker: SectionTracker,
        seen_images: set[str],
        page_width: float,
        page_height: float,
    ) -> tuple[list[TextBlock], list[str]]:
        engine = context.ocr()
        if engine is None:
            return [], ["ocr_unavailable"]
        options = context.options
        warnings: list[str] = []
        blocks: list[TextBlock] = []
        page_area = max(1.0, page_width * page_height)
        for image_info in page.get_images(full=True):
            try:
                xref = int(image_info[0])
                width = int(image_info[2])
                height = int(image_info[3])
            except (IndexError, TypeError, ValueError):
                continue
            if width < options.ocr_min_image_width or height < options.ocr_min_image_height:
                continue
            if is_probably_decorative_image(width, height):
                continue
            if width * height > options.max_image_pixels:
                warnings.append(f"image_too_large_skipped:{xref}")
                continue
            try:
                extracted = document.extract_image(xref)
                image_bytes = extracted.get("image")
            except Exception:
                warnings.append(f"image_extract_failed:{xref}")
                continue
            if not image_bytes or len(image_bytes) < options.ocr_min_image_bytes:
                continue
            digest = hash_bytes(image_bytes)
            if digest in seen_images:
                continue
            seen_images.add(digest)
            rects = page.get_image_rects(xref)
            page_bbox = tuple(float(value) for value in rects[0]) if rects else None
            if page_bbox:
                area = max(1.0, (page_bbox[2] - page_bbox[0]) * (page_bbox[3] - page_bbox[1]))
                if area / page_area > 0.85:
                    warnings.append(f"full_page_image_skipped:{xref}")
                    continue
            try:
                result = engine.recognize(
                    image_bytes,
                    psm=options.ocr_image_psm,
                    auto_rotate=options.ocr_auto_rotate,
                )
            except OCRError as exc:
                logger.warning("OCR failed for PDF image xref %s: %s", xref, exc)
                warnings.append(f"image_ocr_failed:{xref}")
                continue
            if not result.text.strip():
                continue
            for item in result.blocks:
                bbox = self._map_bbox(item.bbox, page_bbox, width, height)
                block = make_block(
                    item.text,
                    block_type=BlockType.IMAGE_TEXT,
                    page_number=page_number,
                    bbox=bbox,
                    section_path=tracker.current,
                    ocr=True,
                    ocr_confidence=item.confidence,
                    metadata={
                        "source": "pdf_embedded_image",
                        "xref": xref,
                        "image_width": width,
                        "image_height": height,
                    },
                    options=options,
                    repair_lines=True,
                )
                if block is not None:
                    blocks.append(block)
            warnings.extend(
                warning for warning in result.warnings if warning not in warnings
            )
        return blocks, warnings

    @staticmethod
    def _map_bbox(
        bbox: Sequence[float] | None,
        page_bbox: Sequence[float] | None,
        image_width: int,
        image_height: int,
    ) -> tuple[float, float, float, float] | None:
        if not bbox or not page_bbox or image_width <= 0 or image_height <= 0:
            return None
        x0, y0, x1, y1 = (float(value) for value in page_bbox)
        scale_x = (x1 - x0) / image_width
        scale_y = (y1 - y0) / image_height
        return (
            x0 + float(bbox[0]) * scale_x,
            y0 + float(bbox[1]) * scale_y,
            x0 + float(bbox[2]) * scale_x,
            y0 + float(bbox[3]) * scale_y,
        )
