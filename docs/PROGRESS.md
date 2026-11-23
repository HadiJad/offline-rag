# Progress Ledger

**Project:** Offline Multilingual (Persian / Arabic / English) Document-Grounded QA
**Status:** Active development — Milestone 4 complete; Milestone 5 (chunking) next
**Last updated:** 2026-11-21 (session 2)
**Repository root:** `/home/itman/offline-rag` (fresh repository; the pre-existing
FastAPI prototype at `/home/itman/offline-ai` is intentionally untouched)

## Milestone table

| ID | Milestone | Status | Key files | Verification evidence | Notes |
|---|---|---|---|---|---|
| M1 | Repo skeleton, settings, docs scaffolding, PROGRESS.md | **DONE** | `config/settings/*`, `manage.py`, `apps/*/apps.py`, `templates/base.html`, `static/css/app.css`, `tests/test_m1_smoke.py`, `docs/PROGRESS.md`, `docs/DECISIONS.md` | `.venv/bin/python manage.py check` → no issues; `pytest -q` → 5 passed; `makemigrations --check` → no changes | Python 3.10 venv; Django 5.2.19 |
| M2 | `apps/nlp`: normalization, offsets, language detection, tokenization, variants + tests | **DONE** | `apps/nlp/{constants,normalize,language,tokenize,variants}.py`, `apps/nlp/README.md`, `tests/unit/test_nlp_*.py`, `docs/en/nlp.md`, `docs/fa/nlp.md` | `.venv/bin/python -m pytest -q` → **173 passed**; `.venv/bin/ruff check .` → clean; acceptance-pair test covers ي/ی, ك/ک, harakat, digits, ZWNJ | Display + loose/strict search forms with char-level source offsets; idempotent normalization |
| M3 | Document models, upload, dedup/overwrite | **DONE** | `apps/documents/models.py`, `services.py`, `signals.py`, `admin.py`, `migrations/0001_initial.py`, `tests/unit/test_documents_*.py`, `docs/en/documents.md`, `docs/fa/documents.md` | `.venv/bin/python -m pytest -q` → **209 passed**; ruff clean; tests cover content sniffing, traversal/Unicode names, identical/replace/duplicate/rename, delete and zero orphans | `Document` + `DocumentChunk`; SHA-256 + normalized filename identity |
| M4 | Extraction (all formats) + OCR + quality scorer | **DONE** | `apps/ingestion/{types,quality,ocr,cache,store,pipeline}.py`, `extractors/`, `tests/unit/test_ingestion_*.py`, `docs/en/extraction.md`, `docs/fa/extraction.md` | `.venv/bin/python -m pytest -q` → **249 passed** (40 ingestion tests); ruff clean; pages: PDF native/text-dict/table/embedded-image OCR, DOCX/PPTX/XLSX/CSV/HTML/MD/TXT/EPUB/images; reversal repair + quality scorer; content-addressed OCR/extraction caches; per-document report | Arabic `ara.traineddata` absent locally → engine reports `ocr_missing_languages` and tests skip safely; `scripts/setup.sh` must install it |
| M5 | Chunking + question-aware chunks | TODO | — | — | Next milestone |
| M6 | Background jobs + progress bar | TODO | — | — | |
| M7 | Embeddings + FAISS + FTS5 + hybrid retrieval + reranker | TODO | — | — | |
| M8 | LLM backend (llama.cpp) + model management | TODO | — | — | |
| M9 | Grounded QA + verification + exam handling + direct-model mode | TODO | — | — | |
| M10 | UI (chat, documents, dark/light, bilingual, sources, Exit) | TODO | — | — | |
| M11 | Scripts (setup/run/stop/offline bundle) | TODO | — | — | |
| M12 | Evaluation harness + tuning | TODO | — | — | |
| M13 | Full bilingual docs + GitHub polish | TODO | — | — | |

## Current state

The Django project boots with four settings profiles (`base`, `dev`, `prod`,
`test`), all application packages are registered, a bilingual landing page and
a `/health/` endpoint are served from loopback, and offline environment flags
are forced at settings import. Milestone 2 is complete: `apps/nlp` provides
display/loose/strict text forms with exact source offset maps, Arabic
presentation-form folding, harakat/tatweel/Quranic-mark removal, Persian/Arabic
letter and digit unification, ZWNJ modes, punctuation canonicalization,
line-break/spacing repair, fa/ar/en/mixed detection, script-aware tokenization,
conservative light stemming, character 3–5-grams and weighted query variants.
Milestone 3 is complete: `Document`/`DocumentChunk` models, content-sniffed
uploads (PDF, Office ZIP containers, EPUB, HTML, CSV, text, images), streaming
to disk with SHA-256, Unicode-safe filenames, size/type validation, normalized
filename + hash identity, atomic replacement with versioning, duplicate-content
detection with optional rename, and delete that removes files and chunks. The
full suite (209 tests) passes and lint is clean.

## NEXT ACTION

Implement Milestone 5: structure-aware, token-aware chunking in
`apps/ingestion/chunking.py` with parent–child chunks, fa/ar/en sentence
segmentation, table/list/question preservation, exam-question grouping
(numbered/lettered options in fa/ar/en), content hashes, and persistence into
`DocumentChunk` (display + normalized + strict text, page range, section path,
offsets). Add tests and bilingual chunking docs, update this ledger, and commit.

## Known issues / deviations

- System Python is 3.14, but Django 5.2 supports 3.10–3.13. The project uses the
  available `/usr/bin/python3.10` and documents Python 3.10+ (3.11+ recommended
  in docs; see `DECISIONS.md` D-002).
- Tesseract has `fas`, `eng`, `osd` installed but **not `ara`** on this machine.
  `scripts/setup.sh` must install/download `ara.traineddata`; OCR tests that need
  Arabic will be skipped until it exists (M4).
- PyMuPDF is AGPL-3.0; the project is MIT. Tracked as D-003 with a planned
  optional extraction backend.
- No `.env` committed; local dev uses defaults. Production requires
  `DJANGO_SECRET_KEY`.
- `docs/en` and `docs/fa` currently contain the initial architecture,
  configuration, installation, NLP and testing chapters; remaining chapters are
  added per milestone.
- `normalize_search` deliberately does **not** globally equate `می خواهم` with
  `میخواهم` (the standalone word `می` can mean “wine”). Query variants provide
  the equivalence; see D-010.
- Document replacement deletes the old file after the DB commit; a crash in the
  tiny window between commit and unlink could leave an unreferenced old file.
  `clear_temp_uploads()` and a future orphan-sweep command handle abandoned
  files; normal replace/delete paths are tested to leave none.
- FTS5/FAISS cleanup hooks are not wired yet (they do not exist until M7);
  `DocumentChunk` cascade already guarantees DB chunk removal.
