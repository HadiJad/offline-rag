# Data model

SQLite holds metadata and queue state; files live under `MEDIA_ROOT`/`UPLOAD_DIR`
and vector/lexical indexes under `INDEX_DIR`. FTS5 rows share the chunk id as
their `rowid`, and FAISS stores the same chunk id in an `IndexIDMap`, so deleting
or replacing a document is an id-based cleanup rather than a rebuild.

```mermaid
erDiagram
    Document ||--o{ DocumentChunk : contains
    Document ||--o{ IngestionJob : queues
    Conversation ||--o{ QATurn : has
    DocumentChunk ||--o{ DocumentChunk : parent_of
```

## `Document`

`apps/documents/models.py` — one row per filename identity.

| Field group | Fields | Meaning |
|---|---|---|
| Identity | `filename`, `normalized_filename` (unique), `content_hash` | Display name, Unicode/case-folded basename, SHA-256 of the bytes |
| File | `file`, `file_size`, `mime_type`, `extension` | Content-sniffed type and stored upload |
| Progress | `status`, `stage`, `progress`, `version` | Lifecycle state, current stage, monotonic 0–100, replacement version |
| Language | `language`, `display_language` | Detected fa/ar/en/mixed (property falls back to `unknown`) |
| Extraction | `page_count`, `chunk_count`, `ocr_page_count`, `low_confidence_blocks`, `ocr_confidence`, `extraction_report` | Per-document extraction/OCR report |
| Index | `metadata["retrieval"]`, `indexed_at` | `hybrid`/`lexical_only`, model, dimension, counts, last successful index |
| Errors | `last_error`, `job_id`, `metadata` | User-facing failure and queue linkage |

Statuses: `uploaded → queued → extracting → ocr → chunking → embedding →
indexing → ready`, with `failed` as a terminal failure until retry. `progress`
reaches 100 only after FTS5 and (when available) FAISS writes succeed.

Identity semantics:

- same normalized filename + same hash → no-op;
- same filename + different hash → atomic replacement (`version += 1`, old
  chunks/vectors/rows removed);
- same hash + different filename → not indexed twice; the caller may rename;
- different name + different hash → a new document.

The service layer `apps/documents/services.py` is the only supported way to
create, replace or delete documents, so files, chunks, FTS rows and vectors stay
consistent.

## `DocumentChunk`

`apps/documents/models.py` — retrieval units and their parent sections.

| Field group | Fields | Meaning |
|---|---|---|
| Structure | `document`, `ordinal`, `chunk_type`, `parent`, `is_parent` | Order, `text`/`table`/`question`/`parent`, parent link |
| Text | `text`, `normalized_text`, `strict_text` | Display form, loose search form, strict search form |
| Location | `page_start`, `page_end`, `section_path`, `source_start`, `source_end` | Citation coordinates |
| Language/OCR | `language`, `ocr`, `ocr_confidence` | Per-chunk detection and OCR provenance |
| Index | `content_hash`, `token_count`, `embedding_id`, `fts_rowid` | Dedup key and index handles |
| Extra | `metadata` | Question number/format/options/answer key, extraction notes |

Display text is stored exactly as extracted; only the search forms are
normalized (D-010). Parents are context-expansion containers and are excluded
from retrieval candidates. Question chunks keep the stem, options and answer key
together so an exam answer can never be retrieved without its options.

## `IngestionJob`

`apps/ingestion/models.py` — the durable DB queue.

| Field | Meaning |
|---|---|
| `document`, `kind` | Target and `ingest`/`reindex` |
| `status` | `queued`, `running`, `succeeded`, `failed`, `retry`, `cancelled` |
| `priority`, `progress`, `stage`, `eta_seconds` | Ordering and UI progress |
| `attempts`, `max_attempts`, `next_retry_at` | Bounded retry with backoff |
| `worker_id`, `heartbeat_at`, `started_at`, `finished_at` | Claim and stale-job recovery |
| `last_error`, `payload`, `metadata` | User-facing error and pending-stage bookkeeping |

Jobs are claimed transactionally, so multiple worker processes do not run the
same job. A stale heartbeat returns the job to the queue or marks it failed when
attempts are exhausted.

## `Conversation` and `QATurn`

`apps/qa/models.py` — optional chat history.

`Conversation` has a language, a session key and a title. `QATurn` stores the
original and standalone question, answer, mode (`grounded`/`direct`), status,
verification result, citations, sources, exam payload, warnings, model name and
latency. Turns are ordered per conversation by `sequence`.

Persisted turns are audit records. The UI renders the authoritative final result,
so a failed verification cannot leave a stale citation list attached to cleared
text. Deleting a conversation is session-scoped.

## Indexes and deletion guarantees

- FTS5 virtual table: `rowid = DocumentChunk.id`, three views (words, stems,
  3–5-grams), BM25-ranked.
- FAISS: one `IndexIDMap` over 1024-dimensional bge-m3 vectors (or the
  configured dimension), persisted with a metadata sidecar. A model/dimension
  change is refused rather than mixed.
- Upload replacement, re-chunking, delete and `pre_delete` signals remove FTS
  rows, vectors and files. Tests assert zero orphans after normal paths.
- A crash between the FTS and FAISS writes can leave a non-`ready` document; the
  job fails and a re-index performs id-based cleanup first.

## Migrations

Every app owns its migrations. Run:

```bash
.venv/bin/python manage.py migrate
.venv/bin/python manage.py makemigrations --check --dry-run
```

The evaluation profile uses an in-memory SQLite database and temporary
directories, so `scripts/eval.py` never touches `data/db.sqlite3`.
