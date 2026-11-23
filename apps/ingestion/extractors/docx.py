"""DOCX extraction: headings, paragraphs, lists, tables, images and footnotes."""

from __future__ import annotations

import io
import logging
import re
from typing import Any

from apps.ingestion.extractors.base import (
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

_HEADING_RE = re.compile(r"^heading\s+(\d+)$", re.IGNORECASE)


class DOCXExtractor(Extractor):
    name = "python-docx"
    families = ("docx",)

    def extract(self, context: ExtractionContext) -> ExtractionResult:
        try:
            from docx import Document as DocxDocument
            from docx.oxml.ns import qn
        except ImportError as exc:  # pragma: no cover - pinned dependency
            raise ExtractionError("python-docx is not installed; cannot read DOCX files") from exc

        try:
            document = DocxDocument(str(context.path))
        except Exception as exc:
            raise ExtractionError(f"Could not open DOCX: {exc}") from exc

        result = ExtractionResult(
            page_count=0,
            metadata={"format": "docx", "extractor": self.name, "paginated": False},
        )
        tracker = SectionTracker()
        options = context.options
        seen_images: set[str] = set()
        ocr_warnings: set[str] = set()
        body = document.element.body
        for child in body.iterchildren():
            if child.tag == qn("w:p"):
                from docx.text.paragraph import Paragraph

                paragraph = Paragraph(child, document)
                self._handle_paragraph(
                    paragraph,
                    document,
                    context,
                    tracker,
                    result,
                    seen_images,
                    ocr_warnings,
                    options,
                )
            elif child.tag == qn("w:tbl"):
                from docx.table import Table

                table = Table(child, document)
                self._handle_table(table, tracker, result, options)

        self._handle_notes(document, result, options, kind="footnotes")
        self._handle_notes(document, result, options, kind="endnotes")
        self._report_skipped_parts(document, result)
        result.warnings.extend(sorted(ocr_warnings))

        if not result.blocks:
            result.warnings.append("docx_has_no_extractable_text")
        return result

    # ------------------------------------------------------------------
    def _handle_paragraph(
        self,
        paragraph: Any,
        document: Any,
        context: ExtractionContext,
        tracker: SectionTracker,
        result: ExtractionResult,
        seen_images: set[str],
        ocr_warnings: set[str],
        options: Any,
    ) -> None:
        text = paragraph.text or ""
        style_name = ""
        try:
            style_name = paragraph.style.name if paragraph.style is not None else ""
        except Exception:
            style_name = ""
        heading_level = self._heading_level(paragraph, style_name)
        if heading_level is not None:
            section_path = tracker.update(text, heading_level)
            block_type = BlockType.HEADING
        else:
            section_path = tracker.current
            if self._is_list(paragraph, style_name):
                block_type = BlockType.LIST
            elif self._is_caption(text):
                block_type = BlockType.CAPTION
            else:
                block_type = BlockType.TEXT
        if text.strip():
            block = make_block(
                text,
                block_type=block_type,
                section_path=section_path,
                metadata={"style": style_name},
                options=options,
                repair_lines=False,
            )
            if block is not None:
                result.blocks.append(block)

        # Images anchored in this paragraph are OCRed in document order.
        for rid, content_type in self._image_relationships(paragraph):
            part = document.part.related_parts.get(rid)
            if part is None:
                continue
            self._ocr_image_part(
                part,
                getattr(part, "content_type", content_type),
                context,
                section_path,
                result,
                seen_images,
                ocr_warnings,
            )

    def _handle_table(
        self,
        table: Any,
        tracker: SectionTracker,
        result: ExtractionResult,
        options: Any,
    ) -> None:
        rows = []
        for row in table.rows:
            rows.append([cell.text for cell in row.cells])
        for group, part in table_groups(rows, rows_per_block=options.table_rows_per_block):
            markdown = markdown_table(group)
            block = make_block(
                markdown,
                block_type=BlockType.TABLE,
                section_path=tracker.current,
                metadata={"source": "docx_table", "part": part},
                options=options,
                repair_lines=False,
            )
            if block is not None:
                result.blocks.append(block)

    def _ocr_image_part(
        self,
        part: Any,
        content_type: str,
        context: ExtractionContext,
        section_path: str,
        result: ExtractionResult,
        seen_images: set[str],
        ocr_warnings: set[str],
    ) -> None:
        if not content_type.startswith("image/"):
            return
        options = context.options
        if not options.ocr_enabled or not options.ocr_embedded_images:
            ocr_warnings.add("ocr_disabled_for_embedded_images")
            return
        engine = context.ocr()
        if engine is None:
            ocr_warnings.add("ocr_unavailable")
            return
        data = getattr(part, "blob", b"") or b""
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
            logger.warning("OCR failed for a DOCX image: %s", exc)
            ocr_warnings.add("docx_image_ocr_failed")
            return
        if not ocr.text.strip():
            return
        for item in ocr.blocks:
            block = make_block(
                item.text,
                block_type=BlockType.IMAGE_TEXT,
                section_path=section_path,
                ocr=True,
                ocr_confidence=item.confidence,
                metadata={"source": "docx_image", "content_type": content_type},
                options=options,
                repair_lines=True,
            )
            if block is not None:
                result.blocks.append(block)
        ocr_warnings.update(ocr.warnings)

    # ------------------------------------------------------------------
    def _handle_notes(
        self, document: Any, result: ExtractionResult, options: Any, *, kind: str
    ) -> None:
        """Extract footnotes/endnotes, which python-docx does not expose."""

        try:
            from docx.oxml.ns import qn
            from lxml import etree
        except ImportError:  # pragma: no cover
            return
        target = f"/{kind}.xml"
        part = next(
            (
                item
                for item in document.part.package.parts
                if str(item.partname).endswith(target)
            ),
            None,
        )
        if part is None:
            return
        try:
            root = etree.fromstring(part.blob)
        except Exception:
            result.warnings.append(f"{kind}_unreadable")
            return
        added = 0
        for note in root.findall(qn("w:footnote")) + root.findall(qn("w:endnote")):
            note_id = note.get(qn("w:id"))
            if note_id in {"-1", "0"}:
                continue
            text = " ".join("".join(note.itertext()).split())
            if not text:
                continue
            block = make_block(
                text,
                block_type=BlockType.FOOTNOTE,
                section_path=kind.capitalize(),
                metadata={"source": kind, "note_id": note_id},
                options=options,
                repair_lines=False,
            )
            if block is not None:
                result.blocks.append(block)
                added += 1
        if added:
            result.metadata[f"{kind}_count"] = added

    def _report_skipped_parts(self, document: Any, result: ExtractionResult) -> None:
        headers = 0
        footers = 0
        for section in document.sections:
            for header in (section.header, section.first_page_header, section.even_page_header):
                if header and not header.is_linked_to_previous and header.text.strip():
                    headers += 1
            for footer in (section.footer, section.first_page_footer, section.even_page_footer):
                if footer and not footer.is_linked_to_previous and footer.text.strip():
                    footers += 1
        if headers or footers:
            result.metadata["headers_footers_skipped"] = {
                "headers": headers,
                "footers": footers,
            }
            result.warnings.append("headers_footers_skipped")

    # ------------------------------------------------------------------
    @staticmethod
    def _heading_level(paragraph: Any, style_name: str) -> int | None:
        if style_name:
            match = _HEADING_RE.match(style_name.strip())
            if match:
                return max(1, min(int(match.group(1)), 9))
            if style_name.strip().lower() == "title":
                return 1
            if style_name.strip().lower() == "subtitle":
                return 2
        try:
            outline = paragraph.paragraph_format.outline_level
        except Exception:
            outline = None
        if outline is not None:
            try:
                return max(1, min(int(outline) + 1, 9))
            except (TypeError, ValueError):
                return None
        return None

    @staticmethod
    def _is_list(paragraph: Any, style_name: str) -> bool:
        if style_name and style_name.lower().startswith("list"):
            return True
        try:
            ppr = paragraph._p.pPr
            return bool(ppr is not None and ppr.numPr is not None)
        except Exception:
            return False

    @staticmethod
    def _is_caption(text: str) -> bool:
        from apps.ingestion.extractors.base import CAPTION_START

        return bool(CAPTION_START.match(text or ""))

    @staticmethod
    def _image_relationships(paragraph: Any) -> list[tuple[str, str]]:
        """Return ``(relationship_id, content_type_hint)`` for images in a run."""

        result: list[tuple[str, str]] = []
        try:
            from docx.oxml.ns import qn

            for blip in paragraph._p.xpath(".//a:blip"):
                rid = blip.get(qn("r:embed")) or blip.get(qn("r:link"))
                if rid:
                    result.append((rid, "image/"))
            for imagedata in paragraph._p.xpath(".//v:imagedata"):
                rid = imagedata.get(qn("r:id"))
                if rid:
                    result.append((rid, "image/"))
        except Exception:
            logger.debug("Could not inspect DOCX image relationships", exc_info=True)
        return result
