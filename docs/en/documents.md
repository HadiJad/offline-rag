# Documents, uploads and deduplication

## Data model

### `Document`

| Field | Meaning |
|---|---|
| `filename` | Safe display filename (Unicode preserved, basename only) |
| `normalized_filename` | Identity: NFKC + casefold + collapsed spaces, unique |
| `content_hash` | SHA-256 of the uploaded bytes |
| `file` | Stored file under `MEDIA_ROOT/documents/<hash-prefix>/` |
| `file_size`, `mime_type`, `extension` | Sniffed metadata (content wins over extension) |
| `status`, `stage`, `progress` | Ingestion lifecycle and live progress |
| `version` | Incremented on atomic replacement |
| `language` | fa / ar / en / mixed / unknown (set by extraction) |
| `page_count`, `chunk_count`, `ocr_page_count`, `low_confidence_blocks`, `ocr_confidence` | Extraction report summary |
| `extraction_report` | Per-page warnings/OCR details (JSON) |
| `last_error`, `job_id` | Failure/retry and worker linkage |
| `created_at`, `updated_at`, `indexed_at` | Timestamps |

### `DocumentChunk`

Stores both display text and normalized/strict search text, language, chunk
type (`text`, `heading`, `table`, `question`, `parent`), page range, section
path, source offsets, content hash, OCR confidence, parent-child link and
embedding/FTS ids. Chunks cascade with the document.

## Upload pipeline

1. **Stream to a temp file** under `MEDIA_ROOT/tmp/` while computing SHA-256 and
   enforcing `MAX_UPLOAD_SIZE`; empty files are rejected.
2. **Sniff content from bytes**, not the extension:
   - PDF (`%PDF-`), PNG/JPEG/TIFF/WEBP/GIF/BMP magic;
   - ZIP containers inspected for `word/document.xml` (DOCX),
     `ppt/presentation.xml` (PPTX), `xl/workbook.xml` (XLSX) and EPUB
     `mimetype`;
   - text decoded as UTF-8/UTF-16 and classified as HTML, CSV, Markdown or plain
     text.
3. **Sanitize the filename**: NFKC, basename only, no path separators/control
   characters, ZWNJ preserved, bounded UTF-8 length.
4. **Deduplicate** (see below) and move the temp file atomically into
   `MEDIA_ROOT/documents/<hash[:2]>/<hash[:16]>_<safe-name>`.
5. **Persist** inside a transaction. On failure the moved file is removed; the
   old file is deleted only after a successful replacement commit.

## Identity and deduplication semantics

Identity = `normalized_filename` + `content_hash`.

| Situation | Result |
|---|---|
| Same normalized filename, same hash | `identical=True`, nothing changes |
| Same normalized filename, different hash | Replace in place: same row id, `version += 1`, old chunks deleted, old file removed after commit, status reset to `uploaded` for re-ingestion |
| Same hash, different filename | `duplicate_content=True`; the existing document is returned and **not** indexed twice. The caller may offer a rename. |
| Same hash, different filename, `rename_existing=True` | Rename the existing document if the target name is free; otherwise `FilenameConflictError` |
| New name + new hash | New `Document` |

The service returns an `UploadResult` with `created`, `replaced`, `identical`,
`duplicate_content`, `renamed`, `detected`, `document` and a human-readable
`message`.

```python
from apps.documents.services import register_upload

result = register_upload(request.FILES["file"])
if result.duplicate_content:
    # ask the user: rename existing, or keep the existing name?
    ...
```

## Delete

`delete_document(document)` deletes the row (cascading chunks) and a
`post_delete` signal removes the stored file. Later milestones register the
same cleanup path for FTS5 and FAISS ids. Tests assert no files or rows remain
after upload → replace → duplicate → delete sequences.

## Validation errors

`EmptyFileError`, `UploadTooLargeError`, `UnsupportedFileTypeError` and
`FilenameConflictError` are raised before any permanent row/file is created.
Temporary `.part` files are removed on every failure; `clear_temp_uploads()`
removes abandoned files after a crash.

## Tests

`tests/unit/test_documents_models.py` and
`tests/unit/test_documents_upload.py` cover content sniffing (PDF/DOCX/HTML/CSV/
text/binary), traversal and Unicode filenames, identical uploads, replacement,
duplicate content, rename conflicts, deletion and orphan-file checks.
