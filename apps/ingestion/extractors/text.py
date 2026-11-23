"""Plain text, Markdown, HTML and EPUB extraction.

These formats are cheap to parse but easy to damage: HTML needs script/style
removal without dropping visible content, Markdown needs structure-aware
headings/tables/lists, and EPUB is a ZIP of XHTML documents.  All three share
the same block and section model as the binary formats.
"""

from __future__ import annotations

import base64
import binascii
import logging
import re
import zipfile
from collections.abc import Callable
from pathlib import PurePosixPath
from typing import Any
from xml.etree import ElementTree

from apps.ingestion.extractors.base import (
    LIST_MARKER,
    ExtractionContext,
    ExtractionError,
    Extractor,
    SectionTracker,
    decode_text_bytes,
    make_block,
    markdown_table,
    page_with_blocks,
)
from apps.ingestion.types import BlockType, ExtractionResult, TextBlock

logger = logging.getLogger(__name__)

_FENCE_RE = re.compile(r"^\s*(```+|~~~+)\s*([A-Za-z0-9_+-]*)\s*$")
_ATX_HEADING_RE = re.compile(r"^\s*(#{1,6})\s+(.*?)\s*#*\s*$")
_SETEXT_RE = re.compile(r"^\s*(=+|-+)\s*$")
_TABLE_SEPARATOR_RE = re.compile(r"^\s*\|?[\s:|-]+\|?\s*$")
_HTML_HEADING_TAGS = {f"h{level}": level for level in range(1, 7)}
_HTML_CONTAINER_TAGS = {
    "body",
    "div",
    "section",
    "article",
    "main",
    "header",
    "footer",
    "aside",
    "nav",
    "figure",
    "details",
    "summary",
    "form",
    "fieldset",
}
_HTML_BLOCK_TAGS = {
    "p",
    "blockquote",
    "pre",
    "figcaption",
    "dt",
    "dd",
    "caption",
}


class TextExtractor(Extractor):
    name = "text"
    families = ("text",)

    def extract(self, context: ExtractionContext) -> ExtractionResult:
        text, encoding, warnings = decode_text_bytes(context.path.read_bytes())
        blocks = self._paragraph_blocks(text, context.options)
        page = page_with_blocks(
            1,
            blocks,
            metadata={"format": "text", "encoding": encoding, "line_count": len(text.splitlines())},
        )
        result = ExtractionResult(
            blocks=blocks,
            pages=[page],
            page_count=1,
            warnings=list(warnings),
            metadata={"format": "text", "extractor": self.name, "encoding": encoding, "paginated": False},
        )
        if not blocks:
            result.warnings.append("text_has_no_extractable_text")
        return result

    @staticmethod
    def _paragraph_blocks(text: str, options: Any) -> list[TextBlock]:
        blocks: list[TextBlock] = []
        for paragraph in re.split(r"\n\s*\n", text.replace("\r\n", "\n").replace("\r", "\n")):
            stripped = paragraph.strip()
            if not stripped:
                continue
            block_type = BlockType.TEXT
            if LIST_MARKER.match(stripped):
                block_type = BlockType.LIST
            block = make_block(
                stripped,
                block_type=block_type,
                page_number=1,
                options=options,
                repair_lines=True,
            )
            if block is not None:
                blocks.append(block)
        return blocks


class MarkdownExtractor(Extractor):
    name = "markdown"
    families = ("markdown",)

    def extract(self, context: ExtractionContext) -> ExtractionResult:
        text, encoding, warnings = decode_text_bytes(context.path.read_bytes())
        blocks = self._parse(text, context.options)
        page = page_with_blocks(
            1,
            blocks,
            metadata={"format": "markdown", "encoding": encoding, "line_count": len(text.splitlines())},
        )
        result = ExtractionResult(
            blocks=blocks,
            pages=[page],
            page_count=1,
            warnings=list(warnings),
            metadata={"format": "markdown", "extractor": self.name, "encoding": encoding, "paginated": False},
        )
        if not blocks:
            result.warnings.append("markdown_has_no_extractable_text")
        return result

    def _parse(self, text: str, options: Any) -> list[TextBlock]:
        lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        blocks: list[TextBlock] = []
        tracker = SectionTracker()
        paragraph: list[str] = []
        index = 0

        def flush() -> None:
            nonlocal paragraph
            if not paragraph:
                return
            block = make_block(
                "\n".join(paragraph),
                block_type=BlockType.TEXT,
                page_number=1,
                section_path=tracker.current,
                options=options,
                repair_lines=True,
            )
            if block is not None:
                blocks.append(block)
            paragraph = []

        while index < len(lines):
            line = lines[index]
            fence = _FENCE_RE.match(line)
            if fence:
                flush()
                fence_marker = fence.group(1)
                language = fence.group(2)
                code_lines: list[str] = []
                index += 1
                while index < len(lines) and not lines[index].strip().startswith(fence_marker):
                    code_lines.append(lines[index])
                    index += 1
                index += 1
                block = make_block(
                    "\n".join(code_lines),
                    block_type=BlockType.TEXT,
                    page_number=1,
                    section_path=tracker.current,
                    metadata={"preformatted": True, "language": language},
                    options=options,
                    repair_lines=False,
                )
                if block is not None:
                    blocks.append(block)
                continue

            heading = _ATX_HEADING_RE.match(line)
            if heading:
                flush()
                level = len(heading.group(1))
                heading_text = heading.group(2).strip()
                section_path = tracker.update(heading_text, level)
                block = make_block(
                    heading_text,
                    block_type=BlockType.HEADING,
                    page_number=1,
                    section_path=section_path,
                    options=options,
                    repair_lines=False,
                )
                if block is not None:
                    blocks.append(block)
                index += 1
                continue

            if (
                line.strip()
                and index + 1 < len(lines)
                and _SETEXT_RE.match(lines[index + 1])
            ):
                flush()
                marker = lines[index + 1].strip()
                level = 1 if marker.startswith("=") else 2
                section_path = tracker.update(line.strip(), level)
                block = make_block(
                    line.strip(),
                    block_type=BlockType.HEADING,
                    page_number=1,
                    section_path=section_path,
                    options=options,
                    repair_lines=False,
                )
                if block is not None:
                    blocks.append(block)
                index += 2
                continue

            if self._is_table_start(lines, index):
                flush()
                rows = self._table_rows(lines, index)
                if rows:
                    markdown = markdown_table(rows)
                    block = make_block(
                        markdown,
                        block_type=BlockType.TABLE,
                        page_number=1,
                        section_path=tracker.current,
                        metadata={"source": "markdown_table", "row_count": len(rows)},
                        options=options,
                        repair_lines=False,
                    )
                    if block is not None:
                        blocks.append(block)
                index = self._table_end(lines, index)
                continue

            if LIST_MARKER.match(line):
                flush()
                item_lines = [line.strip()]
                index += 1
                while index < len(lines):
                    next_line = lines[index]
                    if not next_line.strip() or LIST_MARKER.match(next_line):
                        break
                    if _ATX_HEADING_RE.match(next_line) or self._is_table_start(lines, index):
                        break
                    if next_line.startswith((" ", "\t")):
                        item_lines.append(next_line.strip())
                        index += 1
                        continue
                    break
                block = make_block(
                    "\n".join(item_lines),
                    block_type=BlockType.LIST,
                    page_number=1,
                    section_path=tracker.current,
                    options=options,
                    repair_lines=True,
                )
                if block is not None:
                    blocks.append(block)
                continue

            if line.lstrip().startswith(">"):
                flush()
                quote_lines: list[str] = []
                while index < len(lines) and lines[index].lstrip().startswith(">"):
                    quote_lines.append(lines[index].lstrip()[1:].strip())
                    index += 1
                block = make_block(
                    "\n".join(quote_lines),
                    block_type=BlockType.TEXT,
                    page_number=1,
                    section_path=tracker.current,
                    metadata={"blockquote": True},
                    options=options,
                    repair_lines=True,
                )
                if block is not None:
                    blocks.append(block)
                continue

            if not line.strip():
                flush()
                index += 1
                continue

            paragraph.append(line.strip())
            index += 1

        flush()
        return blocks

    @staticmethod
    def _is_table_start(lines: list[str], index: int) -> bool:
        if index + 1 >= len(lines):
            return False
        header = lines[index]
        separator = lines[index + 1]
        if "|" not in header or "|" not in separator:
            return False
        return bool(_TABLE_SEPARATOR_RE.match(separator)) and "-" in separator

    @staticmethod
    def _table_end(lines: list[str], index: int) -> int:
        index += 2
        while index < len(lines) and "|" in lines[index] and lines[index].strip():
            index += 1
        return index

    @staticmethod
    def _table_rows(lines: list[str], index: int) -> list[list[str]]:
        end = MarkdownExtractor._table_end(lines, index)
        raw_rows = [lines[index]] + lines[index + 2 : end]
        rows: list[list[str]] = []
        for raw in raw_rows:
            stripped = raw.strip()
            if stripped.startswith("|"):
                stripped = stripped[1:]
            if stripped.endswith("|"):
                stripped = stripped[:-1]
            cells = [cell.replace("\\|", "|").strip() for cell in re.split(r"(?<!\\)\|", stripped)]
            if any(cells):
                rows.append(cells)
        return rows


ImageLoader = Callable[[str], bytes | None]


class HTMLExtractor(Extractor):
    name = "beautifulsoup"
    families = ("html",)

    def extract(self, context: ExtractionContext) -> ExtractionResult:
        raw = context.path.read_bytes()
        text, encoding, warnings = decode_text_bytes(raw)
        blocks, title, html_warnings, metadata = extract_html_content(
            text, context, page_number=1
        )
        page = page_with_blocks(1, blocks, metadata=metadata)
        result = ExtractionResult(
            blocks=blocks,
            pages=[page],
            page_count=1,
            warnings=[*warnings, *html_warnings],
            metadata={
                "format": "html",
                "extractor": self.name,
                "encoding": encoding,
                "paginated": False,
                "title": title,
            },
        )
        if not blocks:
            result.warnings.append("html_has_no_extractable_text")
        return result


class EPUBExtractor(Extractor):
    name = "epub"
    families = ("epub",)
    MAX_ENTRY_BYTES = 64 * 1024 * 1024

    def extract(self, context: ExtractionContext) -> ExtractionResult:
        try:
            archive = zipfile.ZipFile(context.path)
        except (zipfile.BadZipFile, OSError) as exc:
            raise ExtractionError(f"Could not open EPUB: {exc}") from exc
        result = ExtractionResult(
            metadata={"format": "epub", "extractor": self.name, "paginated": True}
        )
        try:
            container = self._read_entry(archive, "META-INF/container.xml", result)
            if container is None:
                result.warnings.append("epub_container_missing")
                return result
            rootfile = self._rootfile(container)
            if not rootfile:
                result.warnings.append("epub_rootfile_missing")
                return result
            opf_bytes = self._read_entry(archive, rootfile, result)
            if opf_bytes is None:
                return result
            opf = ElementTree.fromstring(opf_bytes)
            namespaces = {"opf": "http://www.idpf.org/2007/opf", "dc": "http://purl.org/dc/elements/1.1/"}
            title_node = opf.find(".//dc:title", namespaces)
            title = (title_node.text or "").strip() if title_node is not None else ""
            result.metadata["title"] = title
            manifest = {
                item.get("id"): item
                for item in opf.findall(".//opf:manifest/opf:item", namespaces)
                if item.get("id")
            }
            spine = [
                item.get("idref")
                for item in opf.findall(".//opf:spine/opf:itemref", namespaces)
                if item.get("idref")
            ]
            base_dir = PurePosixPath(rootfile).parent
            page_count = 0
            for spine_index, idref in enumerate(spine, start=1):
                item = manifest.get(idref)
                if item is None:
                    result.warnings.append(f"epub_spine_item_missing:{idref}")
                    continue
                href = item.get("href") or ""
                media_type = item.get("media-type") or ""
                if "html" not in media_type and not href.lower().endswith((".xhtml", ".html", ".htm")):
                    result.warnings.append(f"epub_non_html_spine_item:{idref}")
                    continue
                path = str((base_dir / href).as_posix())
                data = self._read_entry(archive, path, result)
                if data is None:
                    continue
                text, _encoding, decode_warnings = decode_text_bytes(data)
                result.warnings.extend(decode_warnings)
                blocks, _title, html_warnings, metadata = extract_html_content(
                    text,
                    context,
                    page_number=spine_index,
                    image_loader=self._image_loader(archive, base_dir),
                )
                result.warnings.extend(html_warnings)
                result.blocks.extend(blocks)
                result.pages.append(
                    page_with_blocks(
                        spine_index,
                        blocks,
                        metadata={"epub_href": href, **metadata},
                    )
                )
                page_count += 1
            result.page_count = page_count
            if not result.blocks:
                result.warnings.append("epub_has_no_extractable_text")
            return result
        finally:
            archive.close()

    def _read_entry(
        self, archive: zipfile.ZipFile, name: str, result: ExtractionResult
    ) -> bytes | None:
        try:
            info = archive.getinfo(name)
        except KeyError:
            result.warnings.append(f"epub_entry_missing:{name}")
            return None
        if info.file_size > self.MAX_ENTRY_BYTES:
            result.warnings.append(f"epub_entry_too_large:{name}")
            return None
        try:
            return archive.read(info)
        except (OSError, RuntimeError) as exc:
            result.warnings.append(f"epub_entry_unreadable:{name}:{exc}")
            return None

    @staticmethod
    def _rootfile(container: bytes) -> str:
        try:
            root = ElementTree.fromstring(container)
        except ElementTree.ParseError:
            return ""
        for element in root.iter():
            if element.tag.endswith("rootfile"):
                return element.get("full-path") or ""
        return ""

    def _image_loader(self, archive: zipfile.ZipFile, base_dir: PurePosixPath) -> ImageLoader:
        def load(src: str) -> bytes | None:
            if not src or src.startswith(("http://", "https://", "//", "data:")):
                return None
            path = str((base_dir / src).as_posix())
            try:
                info = archive.getinfo(path)
            except KeyError:
                return None
            if info.file_size > self.MAX_ENTRY_BYTES:
                return None
            try:
                return archive.read(info)
            except (OSError, RuntimeError):
                return None

        return load


def extract_html_content(
    html: str,
    context: ExtractionContext,
    *,
    page_number: int,
    image_loader: ImageLoader | None = None,
) -> tuple[list[TextBlock], str, list[str], dict[str, Any]]:
    """Extract ordered blocks from an HTML/XHTML document.

    Shared by standalone HTML and EPUB spine items.  Images are never fetched
    from the network: ``data:`` URIs are decoded and local EPUB entries are
    loaded through ``image_loader``; everything else is reported as skipped.
    """

    try:
        from bs4 import BeautifulSoup, NavigableString, Tag
    except ImportError as exc:  # pragma: no cover - pinned dependency
        raise ExtractionError("beautifulsoup4 is not installed; cannot read HTML") from exc

    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "noscript", "iframe", "svg", "canvas", "template"]):
        tag.decompose()
    title = soup.title.get_text(" ", strip=True) if soup.title is not None else ""
    blocks: list[TextBlock] = []
    warnings: list[str] = []
    tracker = SectionTracker()
    image_count = 0
    image_text_blocks = 0
    remote_images = 0

    def add_block(
        text: str,
        block_type: BlockType,
        *,
        metadata: dict[str, Any] | None = None,
        repair_lines: bool = True,
    ) -> TextBlock | None:
        nonlocal image_text_blocks
        block = make_block(
            text,
            block_type=block_type,
            page_number=page_number,
            section_path=tracker.current,
            metadata=metadata,
            options=context.options,
            repair_lines=repair_lines,
        )
        if block is not None:
            blocks.append(block)
            if block_type == BlockType.IMAGE_TEXT:
                image_text_blocks += 1
        return block

    def own_text(node: Any) -> str:
        """Text of a block element without nested block children.

        Concatenating raw strings preserves the source's own spacing, so inline
        markup such as ``Hello <b>world</b>.`` becomes ``Hello world.`` rather
        than ``Hello world .``.
        """

        parts: list[str] = []
        for child in node.children:
            if isinstance(child, NavigableString):
                parts.append(str(child))
            elif isinstance(child, Tag) and child.name not in {
                "ul",
                "ol",
                "table",
                "pre",
                "blockquote",
                "div",
                "section",
            }:
                parts.append(child.get_text("", strip=False))
        return " ".join("".join(parts).split())

    def handle_image(img: Any) -> None:
        nonlocal image_count, remote_images
        image_count += 1
        alt = (img.get("alt") or img.get("title") or "").strip()
        if alt:
            add_block(alt, BlockType.CAPTION, metadata={"source": "html_image_alt"}, repair_lines=False)
        src = (img.get("src") or "").strip()
        if not src:
            return
        data: bytes | None = None
        if src.startswith("data:"):
            data = _decode_data_uri(src, warnings)
        elif src.startswith(("http://", "https://", "//")):
            remote_images += 1
            return
        elif image_loader is not None:
            data = image_loader(src)
        if data is None:
            warnings.append("html_local_image_unavailable")
            return
        if not context.options.ocr_enabled or not context.options.ocr_embedded_images:
            warnings.append("ocr_disabled_for_embedded_images")
            return
        engine = context.ocr()
        if engine is None:
            warnings.append("ocr_unavailable")
            return
        try:
            ocr = engine.recognize(
                data,
                psm=context.options.ocr_image_psm,
                auto_rotate=context.options.ocr_auto_rotate,
            )
        except Exception as exc:
            logger.warning("OCR failed for an HTML image: %s", exc)
            warnings.append("html_image_ocr_failed")
            return
        for item in ocr.blocks:
            block = add_block(
                item.text,
                BlockType.IMAGE_TEXT,
                metadata={"source": "html_image"},
                repair_lines=True,
            )
            if block is not None:
                block.ocr = True
                block.ocr_confidence = item.confidence
        warnings.extend(ocr.warnings)

    def walk(node: Any) -> None:
        for child in node.children:
            if not isinstance(child, Tag):
                continue
            name = (child.name or "").lower()
            if name in _HTML_HEADING_TAGS:
                text = own_text(child)
                if text:
                    section_path = tracker.update(text, _HTML_HEADING_TAGS[name])
                    block = make_block(
                        text,
                        block_type=BlockType.HEADING,
                        page_number=page_number,
                        section_path=section_path,
                        metadata={"source": "html_heading"},
                        options=context.options,
                        repair_lines=False,
                    )
                    if block is not None:
                        blocks.append(block)
                continue
            if name == "table":
                rows = []
                for row in child.find_all("tr"):
                    cells = row.find_all(["th", "td"])
                    if cells:
                        rows.append([cell.get_text(" ", strip=True) for cell in cells])
                markdown = markdown_table(rows)
                if markdown:
                    add_block(
                        markdown,
                        BlockType.TABLE,
                        metadata={"source": "html_table", "row_count": len(rows)},
                        repair_lines=False,
                    )
                continue
            if name in {"ul", "ol", "dl"}:
                walk(child)
                continue
            if name == "li":
                text = own_text(child)
                if text:
                    add_block(text, BlockType.LIST, metadata={"source": "html_list"})
                # Nested lists/tables are handled separately, without repeating
                # the parent item text.
                for nested in child.find_all(["ul", "ol", "table"], recursive=False):
                    walk(nested)
                continue
            if name in _HTML_BLOCK_TAGS:
                text = own_text(child) if name != "pre" else child.get_text()
                if text.strip():
                    block_type = BlockType.CAPTION if name == "figcaption" else BlockType.TEXT
                    add_block(
                        text,
                        block_type,
                        metadata={"source": f"html_{name}"},
                        repair_lines=name != "pre",
                    )
                for img in child.find_all("img"):
                    handle_image(img)
                continue
            if name == "img":
                handle_image(child)
                continue
            if name in _HTML_CONTAINER_TAGS or name in {"html", "center", "article"}:
                walk(child)
                continue
            # Unknown inline/block element: keep its text rather than dropping it.
            if child.find(["p", "div", "table", "ul", "ol", "h1", "h2", "h3"]):
                walk(child)
            else:
                text = child.get_text(" ", strip=True)
                if text:
                    add_block(text, BlockType.TEXT, metadata={"source": f"html_{name}"})

    body = soup.body or soup
    walk(body)
    metadata = {
        "format": "html",
        "title": title,
        "image_count": image_count,
        "image_text_blocks": image_text_blocks,
        "remote_images_skipped": remote_images,
    }
    return blocks, title, list(dict.fromkeys(warnings)), metadata


def _decode_data_uri(src: str, warnings: list[str]) -> bytes | None:
    try:
        header, _, payload = src.partition(",")
        if ";base64" in header:
            return base64.b64decode(payload, validate=False)
        return payload.encode("utf-8")
    except (ValueError, binascii.Error):
        warnings.append("html_data_uri_invalid")
        return None
