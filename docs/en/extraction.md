# Extraction and OCR

This chapter describes how uploaded files become ordered text blocks. Chunking
is a separate stage (see `chunking.md`); extraction only produces faithful
display text plus structure and quality metadata.

## Supported formats

| Family | Library | Structure preserved |
|---|---|---|
| PDF | PyMuPDF | pages, text blocks, headings, tables, footnotes, embedded images |
| DOCX | python-docx | paragraphs, headings, lists, tables, footnotes/endnotes, embedded images |
| PPTX | python-pptx | slides, titles/body, tables, notes, pictures |
| XLSX | openpyxl | sheets, header row, row groups as Markdown tables |
| CSV | stdlib `csv` | header + row groups as Markdown tables |
| HTML | BeautifulSoup + lxml | headings, paragraphs, lists, tables, titles; scripts/styles removed |
| Markdown | custom parser | ATX/setext headings, paragraphs, lists, fenced code, tables |
| TXT | stdlib | paragraphs and heading-like lines |
| EPUB | custom ZIP/OPF reader | spine order, headings, paragraphs |
| Images | Pillow + Tesseract | one OCR block per paragraph/line group |

The file family comes from byte sniffing (`apps.documents.services.sniff_file`),
never from the extension. A `.pdf` file that is really a DOCX is parsed as DOCX.

## Block model

Every extractor returns `ExtractionResult`:

- `blocks: list[TextBlock]` — ordered units with `text`, `block_type`
  (`text`, `heading`, `list`, `table`, `image_text`, `footnote`, `caption`,
  `question`), `page_number`, bounding box, `section_path`, OCR flag/confidence,
  language, source offsets and free-form metadata.
- `pages: list[PageResult]` — per-page quality, OCR decision, warnings.
- `page_count`, `language`, `warnings`, `report`.

Text is stored in **logical order**; no BiDi reordering is applied. Display text
goes through `normalize_display()` only (safe Unicode/control cleanup), so
diacritics, ZWNJ and original spellings remain available for citations.

Document-global `source_start`/`source_end` offsets are assigned by the pipeline
after extraction, in block order, so a citation can be traced to a character
span in the reconstructed document text.

## PDF: text layer, quality scoring and reversal repair

Persian/Arabic PDFs frequently extract as presentation forms, with reversed
word order, split glyphs or missing ZWNJ. The PDF extractor therefore scores the
native text layer before trusting it.

`score_text_quality()` combines:

| Signal | Weight | Meaning |
|---|---|---|
| valid printable ratio | +0.30 | controls/BOM/replacement characters lower it |
| letter ratio | +0.15 | flow of actual letters vs punctuation noise |
| word plausibility | +0.15 | share of 1–30 character tokens |
| script consistency | +0.15 | mixed/absent scripts score lower |
| length factor | +0.10 | very short strings are less reliable |
| dictionary ratio | +0.15 | hits in small fa/ar/en cue lists |
| presentation-form ratio | −0.50 | Arabic presentation forms signal a broken layer |
| replacement-char ratio | −0.60 | U+FFFD |
| control-char ratio | −0.40 | unexpected control characters |

A page needs OCR when the score is below `PDF_TEXT_QUALITY_THRESHOLD` (0.55), or
presentation forms are high with a mediocre score, or replacement/control
characters appear.

Before OCR, the extractor tries **reversal repair**: line-character reversal,
whole-text reversal, line-word reversal and word reversal are scored, and a
candidate is accepted only if it improves the score by a meaningful margin
(0.03). Line-order-preserving candidates are preferred so multi-line paragraphs
are not scrambled. A structural cue (line starts with sentence punctuation and
ends with a letter) can select a repair when scores are close.

If OCR text is not better than the native layer (by at least 0.01), the native
layer is kept and the page is marked `ocr_not_better_than_text_layer`. Junk OCR
is never allowed to replace good text. Pages that already used full-page OCR do
not additionally OCR their embedded images, which prevents duplicated text.

Tables are extracted separately, rendered as Markdown with a repeated header
row, and native blocks overlapping a table are removed to avoid duplication.

## OCR

`OCREngine` is an abstract interface (`available`, `installed_languages`,
`recognize`). The default implementation is `TesseractOCREngine`; tests inject a
deterministic fake engine.

Preprocessing (`preprocess_image`) is deliberately conservative:

1. grayscale + autocontrast;
2. denoise (median filter);
3. deskew only for small credible angles (Hough transform);
4. optional adaptive binarization (`OCR_BINARIZE`, off by default);
5. trim uniform borders with padding;
6. upscale small images to `min_width` (default 1000 px, max 2×).

Page segmentation uses PSM 3 (fully automatic, suitable for multi-column
pages); standalone and embedded images use PSM 6 (single uniform block). Tesseract
itself handles multi-column reading order, so no custom column splitter is used.

Language handling:

- `OCR_LANGUAGES` defaults to `fas+ara+eng` plus `osd` when auto-rotation is on.
- Requested languages are filtered against installed `traineddata`; missing ones
  are reported as warnings (`ocr_missing_languages:ara`) and never crash the job.
- If none of the requested languages are installed, the engine falls back to
  `eng` (or any installed language) and records the fallback.
- Orientation/script detection uses Tesseract OSD when available.

Results keep per-block confidence. Blocks below `OCR_MIN_CONFIDENCE` (55) are
counted in `low_confidence_blocks` and surfaced in the extraction report so the
UI can flag uncertain citations instead of hiding them.

## Caching

Two content-addressed caches make retries cheap and safe:

- `OCRCache` keys recognised JSON by image bytes + language + PSM +
  preprocessing version.
- `ExtractionStore` keys the full block list by content hash + an options
  fingerprint + `EXTRACTION_VERSION`.

Both write atomically (temp file + `os.replace`), tolerate corrupt entries by
discarding them, and are safe to delete at any time. They never affect
correctness; they only avoid recomputation.

## Extraction report

`build_report()` produces the JSON stored on `Document.extraction_report`:

```json
{
  "version": "2026-11-21.1",
  "format": "pdf",
  "page_count": 12,
  "block_count": 240,
  "char_count": 48210,
  "language": "fa",
  "block_types": {"text": 210, "heading": 18, "table": 4},
  "ocr": {
    "enabled": true,
    "page_count": 3,
    "block_count": 22,
    "average_confidence": 81.4,
    "low_confidence_blocks": 2,
    "languages": ["ara", "eng", "fas"]
  },
  "warnings": ["ocr_page:4", "reversed_text_repaired:line_char_reverse"],
  "skipped": ["ocr_missing_languages:ara"],
  "pages": [{"page_number": 1, "used_ocr": false, "native_text_quality": 0.87}]
}
```

Nothing is silently dropped: empty pages, missing language packs, page limits,
unavailable OCR, failed embedded images and low-confidence blocks all appear as
warnings. `pages` is truncated at `EXTRACTION_MAX_REPORT_PAGES` and
`pages_truncated` is set.

## Pipeline integration

`run_extraction(document)`:

1. sets status `extracting`, progress 5%;
2. loads the extraction cache or parses the file;
3. post-processes (offsets, language, report);
4. stores the result in the extraction cache;
5. persists language, page/OCR counters, report and progress 25% (no OCR) or 50%
   (with OCR) on the document.

Failures are recorded on the document (`failed`, `last_error`, report with the
error) and never escape as an unhandled exception. Chunking and indexing continue
in later milestones; the document stays `extracting` / stage `extracted` until
those stages finish, so the UI never claims readiness prematurely.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `OCR_ENABLED` | `1` | Master OCR switch |
| `OCR_EMBEDDED_IMAGES` | `1` | OCR images inside PDF/DOCX/PPTX |
| `OCR_LANGUAGES` | `fas+ara+eng` | Tesseract language string |
| `OCR_DPI` | `300` | PDF rasterization DPI |
| `OCR_MIN_CONFIDENCE` | `55` | Low-confidence flag threshold |
| `OCR_PAGE_PSM` | `3` | PSM for full pages |
| `OCR_IMAGE_PSM` | `6` | PSM for standalone/embedded images |
| `OCR_AUTO_ROTATE` | `1` | Use OSD to rotate pages |
| `OCR_BINARIZE` | `0` | Adaptive binarization (off by default) |
| `OCR_MAX_IMAGE_PIXELS` | `40000000` | Decompression-bomb guard |
| `OCR_MIN_IMAGE_WIDTH/HEIGHT/BYTES` | `80/40/1024` | Skip tiny images |
| `PDF_TEXT_QUALITY_THRESHOLD` | `0.55` | OCR fallback threshold |
| `PDF_REPAIR_REVERSAL` | `1` | Try reversal repair before OCR |
| `PDF_OCR_FALLBACK` | `1` | OCR bad/empty PDF pages |
| `PDF_MAX_PAGES` | `0` | 0 = all pages |
| `TABLE_ROWS_PER_BLOCK` | `40` | Rows per table block |
| `EXTRACTION_REPAIR_PERSIAN_SPACING` | `0` | Off by default (can damage valid text) |
| `EXTRACTION_LANGUAGE_MIN_CHARS` | `12` | Minimum text for language detection |
| `EXTRACTION_MAX_REPORT_PAGES` | `500` | Pages serialized into the report |
| `EXTRACTION_STORE_DIR` | `data/indexes/extracted` | Extraction cache |

## Known limitations

- `ara.traineddata` is not installed on every machine; Arabic OCR uses whatever
  is installed and records the missing language. `scripts/setup.sh` installs it.
- Scanned multi-column Arabic layouts may still need manual PSM tuning; the
  report exposes per-page quality and OCR confidence so users can detect it.
- PyMuPDF is AGPL-3.0; see `THIRD_PARTY_LICENSES.md` and D-003. A `pypdf`
  fallback is planned for MIT-only distributions.
- Headers/footers are preserved as text (they are not guessed away), because
  removing them incorrectly would lose content. Deduplication/boilerplate
  filtering is a retrieval-time tuning question; the M12 harness can measure
  whether a change helps.

## Tests

`tests/unit/test_ingestion_extractors.py`, `test_ingestion_ocr.py`,
`test_ingestion_quality.py` and `test_ingestion_pipeline.py` cover every format,
presentation forms, reversal repair, OCR fallback on a scanned PDF, language
fallback, cache reuse, confidence reporting and progress persistence. Tests that
need Tesseract skip cleanly when the binary or language data is absent.
