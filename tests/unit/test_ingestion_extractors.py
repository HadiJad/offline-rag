"""Per-format extraction tests for Persian, Arabic and English (Milestone 4)."""

from __future__ import annotations

import pymupdf
import pytest

from apps.ingestion.extractors import (
    ExtractionError,
    ExtractionOptions,
    UnsupportedFormatError,
    extract_file,
)
from apps.ingestion.ocr import TesseractOCREngine
from apps.ingestion.types import BlockType
from tests.unit.ingestion_helpers import (
    FakeOCREngine,
    write_csv,
    write_docx,
    write_epub,
    write_image,
    write_pdf,
    write_pdf_with_image,
    write_pptx,
    write_scanned_pdf,
    write_text,
    write_xlsx,
)


def test_plain_text_preserves_display_diacritics_and_detects_language(tmp_path):
    text = "العِلْمُ نُورٌ.\n\nاین یک متن فارسی است.\n\nEnglish paragraph."
    path = write_text(tmp_path / "sample.txt", text)
    result = extract_file(path)
    assert result.page_count == 1
    assert "العِلْمُ نُورٌ." in result.text
    assert result.language == "mixed"
    assert all(block.source_start is None for block in result.blocks)


def test_markdown_structure_headings_lists_and_tables(tmp_path):
    path = write_text(
        tmp_path / "sample.md",
        "# عنوان\n\nمتن فارسی.\n\n## Section\n\n- item one\n- item two\n\n"
        "| A | B |\n|---|---|\n| 1 | 2 |\n",
    )
    result = extract_file(path)
    types = [block.block_type for block in result.blocks]
    assert types.count(BlockType.HEADING) == 2
    assert types.count(BlockType.LIST) == 2
    assert types.count(BlockType.TABLE) == 1
    table = next(block for block in result.blocks if block.block_type == BlockType.TABLE)
    assert "| 1 | 2 |" in table.text
    assert result.blocks[0].section_path == "عنوان"
    assert result.blocks[2].section_path == "عنوان > Section"


def test_html_removes_scripts_keeps_inline_text_and_tables(tmp_path):
    path = write_text(
        tmp_path / "sample.html",
        "<html><head><title>Demo</title><script>alert(1)</script></head><body>"
        "<h1>Heading</h1><p>Hello <b>world</b>.</p>"
        "<ul><li>One</li><li>Two</li></ul>"
        "<table><tr><th>A</th><th>B</th></tr><tr><td>1</td><td>2</td></tr></table>"
        "</body></html>",
    )
    result = extract_file(path)
    assert result.metadata["title"] == "Demo"
    assert "alert" not in result.text
    assert any(block.text == "Hello world." for block in result.blocks)
    assert any(block.block_type == BlockType.TABLE and "| 1 | 2 |" in block.text for block in result.blocks)
    assert sum(1 for block in result.blocks if block.block_type == BlockType.LIST) == 2


def test_csv_and_xlsx_become_markdown_tables(tmp_path):
    csv_path = write_csv(tmp_path / "sample.csv", "name,value\nکتاب,42\n")
    csv_result = extract_file(csv_path)
    assert "| name | value |" in csv_result.text
    assert "| کتاب | 42 |" in csv_result.text

    xlsx_path = write_xlsx(tmp_path / "sample.xlsx")
    xlsx_result = extract_file(xlsx_path)
    assert xlsx_result.page_count == 2
    assert "| name | value |" in xlsx_result.text
    assert "| x | y |" in xlsx_result.text
    assert xlsx_result.pages[0].metadata["sheet"] == "Sheet1"


def test_docx_headings_sections_and_tables(tmp_path):
    path = write_docx(tmp_path / "sample.docx")
    result = extract_file(path)
    assert result.page_count == 0
    headings = [block for block in result.blocks if block.block_type == BlockType.HEADING]
    assert [block.text for block in headings] == ["عنوان فارسی", "English Section"]
    assert headings[1].section_path == "عنوان فارسی > English Section"
    table = next(block for block in result.blocks if block.block_type == BlockType.TABLE)
    assert "| کتاب | 42 |" in table.text
    assert result.metadata["paginated"] is False


def test_docx_embedded_image_uses_ocr_engine(tmp_path):
    path = write_docx(tmp_path / "image.docx", with_image=True)
    fake = FakeOCREngine("DOCX image text")
    result = extract_file(path, ocr_engine=fake, options=ExtractionOptions(ocr_auto_rotate=False))
    image_blocks = [block for block in result.blocks if block.block_type == BlockType.IMAGE_TEXT]
    assert image_blocks
    assert image_blocks[0].text == "DOCX image text"
    assert image_blocks[0].ocr is True


def test_pptx_title_text_table_and_notes(tmp_path):
    path = write_pptx(tmp_path / "sample.pptx")
    result = extract_file(path)
    assert result.page_count == 1
    assert any(block.text == "Slide Title" and block.block_type == BlockType.HEADING for block in result.blocks)
    assert any(block.text == "Bullet one" for block in result.blocks)
    assert any(block.block_type == BlockType.TABLE and "| 1 | 2 |" in block.text for block in result.blocks)
    assert any(block.block_type == BlockType.FOOTNOTE and block.text == "Speaker note" for block in result.blocks)


def test_epub_spine_order_and_sections(tmp_path):
    path = write_epub(tmp_path / "book.epub")
    result = extract_file(path)
    assert result.page_count == 2
    assert "این متن فارسی است." in result.text
    assert "English text in EPUB." in result.text
    assert result.pages[0].metadata["epub_href"] == "chapter1.xhtml"
    assert result.metadata["title"] == "Test Book"


def test_pdf_native_text_repairs_reversed_persian_and_keeps_pages(tmp_path):
    path = write_pdf(tmp_path / "sample.pdf")
    result = extract_file(path)
    assert result.page_count == 2
    assert "این یک متن فارسی است." in result.text
    assert "کتاب‌ها و می‌خواهم." in result.text
    assert "Another paragraph on the second page." in result.text
    assert result.ocr_page_count == 0
    assert result.pages[0].native_text_quality > 0


def test_scanned_pdf_falls_back_to_ocr(tmp_path):
    engine = TesseractOCREngine(languages="eng", auto_rotate=False)
    if not engine.available() or "eng" not in engine.installed_languages():
        pytest.skip("Tesseract English data is not installed")
    path = write_scanned_pdf(tmp_path / "scan.pdf")
    result = extract_file(
        path,
        options=ExtractionOptions(ocr_page_psm=6, ocr_auto_rotate=False),
    )
    assert result.ocr_page_count == 1
    assert result.pages[0].used_ocr is True
    assert "Hello" in result.text
    assert result.pages[0].ocr_confidence and result.pages[0].ocr_confidence > 0


def test_pdf_embedded_image_is_ocred_without_duplicating_page_text(tmp_path):
    path = write_pdf_with_image(tmp_path / "mixed.pdf")
    fake = FakeOCREngine("Embedded figure text")
    result = extract_file(
        path,
        ocr_engine=fake,
        options=ExtractionOptions(ocr_auto_rotate=False),
    )
    assert "Main page text about a topic." in result.text
    image_blocks = [block for block in result.blocks if block.block_type == BlockType.IMAGE_TEXT]
    assert image_blocks
    assert image_blocks[0].text == "Embedded figure text"
    assert image_blocks[0].ocr is True


def test_standalone_image_requires_and_uses_ocr(tmp_path):
    path = write_image(tmp_path / "scan.png")
    fake = FakeOCREngine("Standalone image text")
    result = extract_file(path, ocr_engine=fake)
    assert result.page_count == 1
    assert result.pages[0].used_ocr is True
    assert result.text == "Standalone image text"

    with pytest.raises(ExtractionError):
        extract_file(path, options=ExtractionOptions(ocr_enabled=False))


def test_unknown_family_and_corrupt_pdf_fail_clearly(tmp_path):
    path = write_text(tmp_path / "sample.txt", "hello")
    with pytest.raises(UnsupportedFormatError):
        extract_file(path, family="unknown-family")

    corrupt = tmp_path / "corrupt.pdf"
    corrupt.write_bytes(b"%PDF-1.4\nthis is not a valid pdf")
    with pytest.raises(ExtractionError):
        extract_file(corrupt)


def test_encrypted_pdf_is_rejected(tmp_path):
    path = tmp_path / "encrypted.pdf"
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), "secret", fontsize=12)
    document.save(
        path,
        encryption=pymupdf.PDF_ENCRYPT_AES_256,
        owner_pw="owner",
        user_pw="user",
    )
    document.close()
    with pytest.raises(ExtractionError):
        extract_file(path)


def test_content_sniffing_wins_over_extension(tmp_path):
    path = write_pdf(tmp_path / "misleading.bin")
    result = extract_file(path)
    assert result.metadata["format"] == "pdf"
    assert result.page_count == 2


def test_large_table_is_split_with_repeated_header(tmp_path):
    rows = ["id,value"] + [f"{index},{index * 2}" for index in range(1, 101)]
    path = write_csv(tmp_path / "large.csv", "\n".join(rows) + "\n")
    result = extract_file(path, options=ExtractionOptions(table_rows_per_block=25))
    tables = [block for block in result.blocks if block.block_type == BlockType.TABLE]
    assert len(tables) > 1
    for table in tables:
        assert table.text.startswith("| id | value |")
        assert "| 1 | 2 |" in table.text or table.metadata["part"] > 0


def test_option_fingerprint_changes_with_options():
    first = ExtractionOptions()
    second = ExtractionOptions(ocr_enabled=False)
    assert first.fingerprint() != second.fingerprint()
    assert first.fingerprint() == ExtractionOptions().fingerprint()
