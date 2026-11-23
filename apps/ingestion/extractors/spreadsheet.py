"""XLSX and CSV extraction as structured Markdown tables.

Spreadsheets have no prose structure; the most faithful representation for
retrieval and citation is a table with the header repeated in every block.  The
sheet name becomes the section path and the sheet index becomes the page
number, which keeps citations meaningful without inventing pagination.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import logging
from typing import Any

from apps.ingestion.extractors.base import (
    ExtractionContext,
    ExtractionError,
    Extractor,
    decode_text_bytes,
    make_block,
    markdown_table,
    page_with_blocks,
    table_groups,
)
from apps.ingestion.types import BlockType, ExtractionResult, TextBlock

logger = logging.getLogger(__name__)


def _cell_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (dt.datetime, dt.date, dt.time)):
        return value.isoformat()
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return f"{value:g}"
    return str(value)


class XLSXExtractor(Extractor):
    name = "openpyxl"
    families = ("xlsx",)

    def extract(self, context: ExtractionContext) -> ExtractionResult:
        try:
            from openpyxl import load_workbook
        except ImportError as exc:  # pragma: no cover - pinned dependency
            raise ExtractionError("openpyxl is not installed; cannot read XLSX files") from exc
        try:
            workbook = load_workbook(
                filename=str(context.path), read_only=True, data_only=True
            )
        except Exception as exc:
            raise ExtractionError(f"Could not open XLSX: {exc}") from exc

        options = context.options
        result = ExtractionResult(
            page_count=len(workbook.worksheets),
            metadata={"format": "xlsx", "extractor": self.name, "paginated": True},
        )
        try:
            for index, sheet in enumerate(workbook.worksheets, start=1):
                page_blocks: list[TextBlock] = []
                rows: list[list[str]] = []
                for row in sheet.iter_rows(values_only=True):
                    values = [_cell_text(value) for value in row]
                    if any(value.strip() for value in values):
                        rows.append(values)
                if not rows:
                    result.warnings.append(f"empty_sheet:{sheet.title}")
                for group, part in table_groups(
                    rows, rows_per_block=options.table_rows_per_block
                ):
                    markdown = markdown_table(group)
                    block = make_block(
                        markdown,
                        block_type=BlockType.TABLE,
                        page_number=index,
                        section_path=sheet.title,
                        metadata={
                            "source": "xlsx_sheet",
                            "sheet": sheet.title,
                            "part": part,
                            "row_count": len(rows),
                        },
                        options=options,
                        repair_lines=False,
                    )
                    if block is not None:
                        page_blocks.append(block)
                result.blocks.extend(page_blocks)
                result.pages.append(
                    page_with_blocks(
                        index,
                        page_blocks,
                        metadata={
                            "sheet": sheet.title,
                            "row_count": len(rows),
                            "column_count": max((len(row) for row in rows), default=0),
                        },
                    )
                )
        finally:
            workbook.close()
        if not result.blocks:
            result.warnings.append("xlsx_has_no_extractable_text")
        return result


class CSVExtractor(Extractor):
    name = "csv"
    families = ("csv",)

    def extract(self, context: ExtractionContext) -> ExtractionResult:
        options = context.options
        raw = context.path.read_bytes()
        text, encoding, decode_warnings = decode_text_bytes(raw)
        result = ExtractionResult(
            page_count=1,
            warnings=list(decode_warnings),
            metadata={
                "format": "csv",
                "extractor": self.name,
                "paginated": False,
                "encoding": encoding,
            },
        )
        rows = self._read_rows(text, result)
        page_blocks: list[TextBlock] = []
        for group, part in table_groups(rows, rows_per_block=options.table_rows_per_block):
            markdown = markdown_table(group)
            block = make_block(
                markdown,
                block_type=BlockType.TABLE,
                page_number=1,
                section_path="",
                metadata={"source": "csv", "part": part, "row_count": len(rows)},
                options=options,
                repair_lines=False,
            )
            if block is not None:
                page_blocks.append(block)
        result.blocks.extend(page_blocks)
        result.pages.append(
            page_with_blocks(
                1,
                page_blocks,
                metadata={"row_count": len(rows), "column_count": max((len(row) for row in rows), default=0)},
            )
        )
        if not result.blocks:
            result.warnings.append("csv_has_no_extractable_text")
        return result

    @staticmethod
    def _read_rows(text: str, result: ExtractionResult) -> list[list[str]]:
        sample = "\n".join(line for line in text.splitlines()[:40] if line.strip())
        dialect: Any = None
        if sample:
            try:
                dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
            except csv.Error:
                dialect = None
        if dialect is None:
            result.warnings.append("csv_dialect_not_detected")
            dialect = csv.excel
        try:
            reader = csv.reader(io.StringIO(text), dialect)
            return [[cell.strip() for cell in row] for row in reader if any(cell.strip() for cell in row)]
        except csv.Error as exc:
            result.warnings.append(f"csv_read_failed:{exc}")
            return []
