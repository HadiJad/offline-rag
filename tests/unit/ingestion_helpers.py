"""Fixture builders for extraction tests (no network, deterministic)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from apps.ingestion.ocr import OCRBlock, OCREngine, OCRResult

ROOT = Path(__file__).resolve().parents[2]
FONTS = ROOT / "static" / "fonts"
PERSIAN_FONT = FONTS / "Vazirmatn-Regular.ttf"
ARABIC_FONT = FONTS / "NotoNaskhArabic-Regular.ttf"
LATIN_FONT = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")


def png_with_text(
    text: str,
    *,
    size: tuple[int, int] = (900, 220),
    font_size: int = 42,
    font_path: Path = LATIN_FONT,
) -> bytes:
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype(str(font_path), font_size)
    draw.text((30, 60), text, fill="black", font=font)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def write_text(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def write_csv(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def write_docx(path: Path, *, with_image: bool = False) -> Path:
    from docx import Document

    document = Document()
    document.add_heading("عنوان فارسی", level=1)
    document.add_paragraph("این یک پاراگراف فارسی است.")
    document.add_heading("English Section", level=2)
    document.add_paragraph("English paragraph with details.")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "نام"
    table.cell(0, 1).text = "مقدار"
    table.cell(1, 0).text = "کتاب"
    table.cell(1, 1).text = "42"
    if with_image:
        document.add_picture(io.BytesIO(png_with_text("DOCX image text", size=(600, 180))))
    document.save(path)
    return path


def write_pptx(path: Path) -> Path:
    from pptx import Presentation
    from pptx.util import Inches

    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[5])
    slide.shapes.title.text = "Slide Title"
    textbox = slide.shapes.add_textbox(Inches(1), Inches(2), Inches(4), Inches(1))
    textbox.text_frame.text = "Bullet one"
    table = slide.shapes.add_table(2, 2, Inches(1), Inches(3), Inches(4), Inches(1)).table
    table.cell(0, 0).text = "A"
    table.cell(0, 1).text = "B"
    table.cell(1, 0).text = "1"
    table.cell(1, 1).text = "2"
    slide.notes_slide.notes_text_frame.text = "Speaker note"
    presentation.save(path)
    return path


def write_xlsx(path: Path) -> Path:
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Sheet1"
    sheet.append(["name", "value"])
    sheet.append(["کتاب", 42])
    sheet2 = workbook.create_sheet("Second")
    sheet2.append(["x", "y"])
    sheet2.append([1, 2])
    workbook.save(path)
    return path


def write_pdf(path: Path, *, persian: bool = True) -> Path:
    import pymupdf

    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), "Introduction", fontsize=20)
    page.insert_text((72, 110), "This is a digital PDF page with a text layer.", fontsize=12)
    if persian:
        page.insert_font(fontname="Vazir", fontfile=str(PERSIAN_FONT))
        page.insert_text(
            (72, 160),
            "این یک متن فارسی است.",
            fontsize=14,
            fontname="Vazir",
        )
        page.insert_text(
            (72, 190),
            "کتاب‌ها و می‌خواهم.",
            fontsize=14,
            fontname="Vazir",
        )
    second = document.new_page()
    second.insert_text((72, 72), "Second Page", fontsize=18)
    second.insert_text((72, 110), "Another paragraph on the second page.", fontsize=12)
    document.save(path)
    document.close()
    return path


def write_scanned_pdf(path: Path) -> Path:
    import pymupdf

    image = png_with_text("Hello scanned page", size=(1000, 260), font_size=52)
    document = pymupdf.open()
    page = document.new_page(width=1000, height=260)
    page.insert_image(page.rect, stream=image)
    document.save(path)
    document.close()
    return path


def write_pdf_with_image(path: Path) -> Path:
    import pymupdf

    image = png_with_text("Embedded figure text", size=(600, 200), font_size=36)
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    page.insert_text((72, 72), "Main page text about a topic.", fontsize=12)
    page.insert_image(pymupdf.Rect(72, 150, 472, 300), stream=image)
    document.save(path)
    document.close()
    return path


def write_image(path: Path) -> Path:
    path.write_bytes(png_with_text("Standalone image text", size=(800, 220)))
    return path


def write_epub(path: Path) -> Path:
    container = """<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>"""
    opf = """<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:identifier id="id">test</dc:identifier><dc:title>Test Book</dc:title><dc:language>fa</dc:language>
  </metadata>
  <manifest>
    <item id="c1" href="chapter1.xhtml" media-type="application/xhtml+xml"/>
    <item id="c2" href="chapter2.xhtml" media-type="application/xhtml+xml"/>
  </manifest>
  <spine><itemref idref="c1"/><itemref idref="c2"/></spine>
</package>"""
    chapter1 = """<html><body><h1>فصل اول</h1><p>این متن فارسی است.</p></body></html>"""
    chapter2 = """<html><body><h1>Chapter Two</h1><p>English text in EPUB.</p></body></html>"""
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip")
        archive.writestr("META-INF/container.xml", container)
        archive.writestr("OEBPS/content.opf", opf)
        archive.writestr("OEBPS/chapter1.xhtml", chapter1)
        archive.writestr("OEBPS/chapter2.xhtml", chapter2)
    return path


class FakeOCREngine(OCREngine):
    """Deterministic OCR engine for exercising image paths without Tesseract."""

    name = "fake"

    def __init__(self, text: str = "Fake OCR text", confidence: float = 91.0) -> None:
        self.text = text
        self.confidence = confidence
        self.calls: list[dict[str, object]] = []

    def available(self) -> bool:
        return True

    def installed_languages(self) -> list[str]:
        return ["eng", "fas", "ara"]

    def recognize(self, image, *, languages=None, psm=6, use_cache=True, auto_rotate=None):
        self.calls.append({"psm": psm, "auto_rotate": auto_rotate})
        return OCRResult(
            text=self.text,
            blocks=(OCRBlock(text=self.text, confidence=self.confidence),),
            confidence=self.confidence,
            languages=("eng",),
            psm=psm,
        )
