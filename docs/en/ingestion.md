# Ingestion pipeline

Uploading a file does not index it in the request. The upload service validates
and stores the file, creates a `Document` and an `IngestionJob`, and a separate
worker performs extraction, OCR, normalization, chunking and indexing. This keeps
the web process responsive, survives restarts and gives the UI a truthful
progress bar.

```mermaid
flowchart LR
    U[Upload] --> S[Sniff + store + hash]
    S --> Q[(IngestionJob)]
    Q --> E[Extract]
    E -->|low quality| O[OCR / reversal repair]
    E --> N[Normalize]
    O --> N
    N --> C[Chunk]
    C --> M[Embed]
    M --> I[FTS5 + FAISS]
    I --> R[ready]
```

## 1. Upload and validation

`apps/documents/services.py` streams the request body to a temporary file with a
size cap, sniffs the bytes (magic numbers, ZIP container structure, text
decoding), and only then trusts the file family. The extension is metadata, not
a security decision. Identity is the normalized filename plus SHA-256.

The same service enforces the overwrite rules (no-op / atomic replace / duplicate
content / new document) and removes old files/chunks/vectors on replacement.
`apps/documents/signals.py` removes files on every deletion path.

## 2. Queue

`apps/ingestion/jobs.py` creates a durable `IngestionJob` in the same
transaction as the document state. Jobs are claimed transactionally; stale
heartbeats are recovered at worker startup. Failures retry with backoff up to
`max_attempts`, then become permanent and expose `last_error`. The UI can call
retry or re-index.

## 3. Extraction

`apps/ingestion/extractors/` registers one extractor per family:

| Family | Extractor | Notes |
|---|---|---|
| PDF | `PDFExtractor` | Native text, per-page quality score, tables, embedded images, reversal repair, OCR fallback |
| DOCX | `DOCXExtractor` | Paragraphs, headings, tables, embedded images |
| PPTX | `PPTXExtractor` | Slide text, notes, images |
| XLSX / CSV | `XLSXExtractor`, `CSVExtractor` | Sheet/cell structure preserved as text/markdown |
| HTML / Markdown / TXT | `HTMLExtractor`, `MarkdownExtractor`, `TextExtractor` | Structure and encodings |
| EPUB | `EPUBExtractor` | Spined chapters |
| Images | `ImageExtractor` | PNG/JPG/TIFF/WEBP via OCR |

The PDF quality scorer checks valid-script ratio, presentation-form ratio,
replacement characters, dictionary/n-gram plausibility and reversed text. A page
that scores poorly is rendered and OCRed; the better candidate wins. Reversal
repair is attempted before OCR when the text is merely reversed.

Extraction never silently drops content: each block records page, section path,
offsets and type, and the per-document `extraction_report` records pages, OCR
pages, confidence and warnings.

## 4. OCR

`apps/ingestion/ocr.py` defines the `OCREngine` interface and a Tesseract
implementation. Preprocessing includes grayscale, border trim, deskew, denoise,
adaptive binarization, upscaling and orientation/script detection. Language
selection uses `fas`, `ara`, `eng` and `osd` where available; a missing
`ara.traineddata` is reported as `ocr_missing_languages`, not hidden.

OCR is content-addressed: page rasters and OCR results are cached by content
hash, so a retry or re-index does not repeat expensive work. OCR confidence is
stored per block; low-confidence blocks are counted and surfaced in the UI.

## 5. Normalization

Every block gets the three text forms from `apps/nlp/normalize.py`:

- `display` — safe cleanup only, used for citations and quotes;
- `search` — loose form (NFKC, presentation forms, harakat, yeh/kaf, digits,
  punctuation, ZWNJ policy);
- `strict` — preserves distinctions so an exact quoted match can score higher.

Offsets map search-form matches back to the display text. The stored text is
always in logical order; BiDi reordering happens only at render time.

## 6. Chunking

`apps/ingestion/chunking.py` is structure-aware: headings, paragraphs, lists,
tables and questions are respected. Sentences are split on `. ! ? ؟ ؛ ۔ …` and
Persian/Arabic conventions without splitting inside a quote, list item, table row
or question+options group.

- Child chunks target ~400–600 tokens with 10–15% overlap (configurable).
- Parent chunks hold the surrounding section for context expansion and are never
  retrieval candidates.
- Question chunks keep the stem, options and answer key in one chunk with
  `chunk_type=question` and metadata `question_number`, `question_format`,
  `options`, `answer`, `has_answer`.
- Tables stay row-intact; numbered list items are not split from their marker.

## 7. Embedding and indexes

`apps/retrieval/indexing.py` writes the lexical index first (FTS5: words, stems,
3–5-gram views) and then, when a local embedding model is available, the FAISS
index (`IndexIDMap` keyed by chunk id). A missing model is a supported degraded
mode: the document becomes `lexical_only` with a warning. A model that exists but
fails during inference is an error and never reported as a successful index.

`Document.status` becomes `ready`, `progress` becomes 100 and `indexed_at` is set
only after both writes succeed. The metadata records the mode, model, dimension,
counts and warnings.

## Progress weights

| Stage | Weight | Label |
|---|---:|---|
| Upload/validation | 5 | Upload and validation |
| Extract | 20 | Extracting text |
| OCR | 30 | Running OCR |
| Normalize | 5 | Cleaning and normalization |
| Chunk | 5 | Chunking |
| Embed | 25 | Creating embeddings |
| Index | 10 | Building indexes |

Progress is monotonic per job. A stage that does not apply (for example OCR on a
text file) is completed immediately; the bar never claims 100 before indexing.

## Failure and recovery

`Document` and `IngestionJob` both expose the stage and error. A failed job keeps
the uploaded file, so retry does not require re-upload. Re-index reuses the
extracted/chunked data when valid, cleans id-based FTS/FAISS rows first, and
starts from the missing pending stage. A worker crash is recovered by heartbeat
expiry; exhausted attempts mark the job failed and leave it retryable.

## Tests

- `tests/unit/test_documents_*.py` — sniffing, identity, replace/delete orphans.
- `tests/unit/test_ingestion_extractors.py` — every format and fallback path.
- `tests/unit/test_ingestion_quality.py` — quality scoring and reversal repair.
- `tests/unit/test_ingestion_ocr.py` — preprocessing, caching, missing languages.
- `tests/unit/test_ingestion_chunking.py` — structure, offsets, question groups.
- `tests/unit/test_ingestion_pipeline.py` — end-to-end extraction/persistence.
- `tests/unit/test_ingestion_jobs.py` — queue, retry, recovery, progress.
