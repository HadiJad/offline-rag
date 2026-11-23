# Progress Ledger

**Project:** Offline Multilingual (Persian / Arabic / English) Document-Grounded QA
**Status:** Active development — Milestone 8 complete; Milestone 9 (grounded QA) next
**Last updated:** 2026-11-23 (session 3)
**Repository root:** `/home/itman/offline-rag` (fresh repository; the pre-existing
FastAPI prototype at `/home/itman/offline-ai` is intentionally untouched)

## Milestone table

| ID | Milestone | Status | Key files | Verification evidence | Notes |
|---|---|---|---|---|---|
| M1 | Repo skeleton, settings, docs scaffolding, PROGRESS.md | **DONE** | `config/settings/*`, `manage.py`, `apps/*/apps.py`, `templates/base.html`, `static/css/app.css`, `tests/test_m1_smoke.py`, `docs/PROGRESS.md`, `docs/DECISIONS.md` | `.venv/bin/python manage.py check` → no issues; `pytest -q` → 5 passed; `makemigrations --check` → no changes | Python 3.10 venv; Django 5.2.19 |
| M2 | `apps/nlp`: normalization, offsets, language detection, tokenization, variants + tests | **DONE** | `apps/nlp/{constants,normalize,language,tokenize,variants}.py`, `apps/nlp/README.md`, `tests/unit/test_nlp_*.py`, `docs/en/nlp.md`, `docs/fa/nlp.md` | `.venv/bin/python -m pytest -q` → **173 passed**; `.venv/bin/ruff check .` → clean; acceptance-pair test covers ي/ی, ك/ک, harakat, digits, ZWNJ | Display + loose/strict search forms with char-level source offsets; idempotent normalization |
| M3 | Document models, upload, dedup/overwrite | **DONE** | `apps/documents/models.py`, `services.py`, `signals.py`, `admin.py`, `migrations/0001_initial.py`, `tests/unit/test_documents_*.py`, `docs/en/documents.md`, `docs/fa/documents.md` | `.venv/bin/python -m pytest -q` → **209 passed**; ruff clean; tests cover content sniffing, traversal/Unicode names, identical/replace/duplicate/rename, delete and zero orphans | `Document` + `DocumentChunk`; SHA-256 + normalized filename identity |
| M4 | Extraction (all formats) + OCR + quality scorer | **DONE** | `apps/ingestion/{types,quality,ocr,cache,store,pipeline}.py`, `extractors/`, `tests/unit/test_ingestion_*.py`, `docs/en/extraction.md`, `docs/fa/extraction.md` | `.venv/bin/python -m pytest -q` → **249 passed** (40 ingestion tests); ruff clean; pages: PDF native/text-dict/table/embedded-image OCR, DOCX/PPTX/XLSX/CSV/HTML/MD/TXT/EPUB/images; reversal repair + quality scorer; content-addressed OCR/extraction caches; per-document report | Arabic `ara.traineddata` absent locally → engine reports `ocr_missing_languages` and tests skip safely; `scripts/setup.sh` must install it |
| M5 | Chunking + question-aware chunks | **DONE** | `apps/ingestion/chunking.py`, `tests/unit/test_ingestion_chunking.py`, `docs/en/chunking.md`, `docs/fa/chunking.md` | `.venv/bin/python -m pytest tests/unit/test_ingestion_chunking.py -q` → **15 passed**; full suite below; tests cover fa/ar/en sentence splitting, ZWNJ/harakat preservation, token caps + overlap, heading section paths, table row integrity, MCQ/true-false/fill-blank grouping (Persian digits, inline options, answer keys), numbered-list protection, parent/child links, persistence idempotence and cascade delete | Parent/child chunks; question chunks may exceed `CHUNK_MAX_TOKENS` up to `CHUNK_QUESTION_MAX_TOKENS` by design; progress 30% (no OCR) / 55% (OCR) after chunking |
| M6 | Background jobs + progress bar | **DONE** | `apps/ingestion/models.py` (`IngestionJob`), `jobs.py`, `progress.py`, `management/commands/run_worker.py`, `migrations/0001_initial.py`, `tests/unit/test_ingestion_jobs.py`, `docs/en/jobs.md`, `docs/fa/jobs.md` | `.venv/bin/python -m pytest tests/unit/test_ingestion_jobs.py -q` → **13 passed**; full suite below; tests cover weight sums/monotonicity, enqueue idempotence, transactional claim, extraction+chunking+indexing success to 100%/READY, indexing failure, automatic retry→permanent failure, user retry reset, stale recovery/exhaustion, worker loop, management command and ETA | Custom ORM queue (D-013); single worker recommended; M7 completed the embed/index stages so progress only reaches 100 after both indexes exist; worker recovers stale jobs at startup |
| M7 | Embeddings + FAISS + FTS5 + hybrid retrieval + reranker | **DONE** | `apps/retrieval/{embeddings,faiss_store,fts,indexing,search,rerank,signals}.py`, `migrations/0001_initial.py`, `apps/ingestion/{jobs,progress}.py`, `apps/documents/services.py`, `scripts`-free config, `tests/unit/{retrieval_helpers,test_retrieval_*}.py`, `docs/en/retrieval.md`, `docs/fa/retrieval.md` | `.venv/bin/python -m pytest -q` → **303 passed**; `.venv/bin/ruff check .` → clean; tests cover FAISS id/scope/remove/reload/mismatch/corruption, FTS5 rowid/n-gram/scope/delete, hybrid indexing to 100%/READY, query parity (ي/ی، ك/ک، harakat، digits، ZWNJ), scope None/tuple/empty, not-found refusal, parent context with exact quotes, delete/replace/re-chunk index cleanliness, unready/parent exclusion and failing-backend non-READY | `requirements.txt` now pins `faiss-cpu`; `requirements-ml.txt` isolates optional sentence-transformers/torch; local host has no ML runtime/model so real bge-m3/bge-reranker quality is deferred to M12 (tests use explicit hash/heuristic backends); decisions in D-014 |
| M8 | LLM backend (llama.cpp) + model management | **DONE** | `apps/llm/{base,profiles,llama_cpp_backend,registry}.py`, `management/commands/llm_status.py`, `README.md`, `tests/unit/test_llm_{base,profiles,llamacpp,registry}.py`, `docs/en/llm.md`, `docs/fa/llm.md`, `models/README.md`, `requirements-llm.txt` | `.venv/bin/python -m pytest tests/unit/test_llm_*.py -q` → **33 passed**; full suite → **336 passed**; `.venv/bin/ruff check .` → clean; `.venv/bin/python manage.py check` → no issues; tests cover message/options validation, ChatML/plain prompts, token estimates, profile canonical/override/discovery/URL rejection/bad GGUF, lazy backend kwargs, streaming, temperature/stop, cancellation, context overflow, exact tokenizer accounting, runtime-failure wrapping, cache reload, status/health/CLI and disabled/unsupported backends | In-process llama.cpp (no Ollama/subprocess, D-015); `llama-cpp-python` and models are not installed on this host, so real-weight generation remains unverified until M11/M12 (fake runtime receives the exact production kwargs); readiness never loads the model |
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
detection with optional rename, and delete that removes files and chunks.
Milestone 4 adds per-format extraction, PDF quality scoring with reversal repair,
Tesseract OCR with preprocessing/confidence/caching, and per-document extraction
reports. Milestone 5 adds structure-aware chunking with sentence segmentation,
token caps, overlap, table-row integrity, parent/child section chunks and
exam-question grouping (MCQ/true-false/fill-blank with fa/ar/en option labels and
answer keys), persisted atomically into `DocumentChunk`. Milestone 6 adds a
durable ORM-backed `IngestionJob` queue, transactional claiming, a supervised
worker command, crash recovery, exponential retry, weighted monotonic progress
with ETA, bilingual stage labels and JSON job payloads. Milestone 7 completes the
indexing path: the worker now embeds and indexes after chunking, and a document
becomes `READY`/100% only after FTS5 and (when the local model exists) FAISS are
written. Retrieval is hybrid: normalized query variants, FTS5/BM25 over
words/stems/3–5-grams, FAISS `IndexIDMap(IndexFlatIP)` with chunk-id vectors,
weighted RRF, local cross-encoder reranking with a no-silent-fallback policy,
parent/neighbour context expansion, document-scope filters and a conservative
evidence-sufficiency decision (zero-coverage guard + configurable thresholds).
Deletion, replacement and re-chunking remove FTS rows and FAISS vectors by id.
Milestone 8 adds the local LLM: a backend-neutral streaming interface, lazy
in-process GGUF loading through llama-cpp-python, small/medium/large profile
resolution with explicit local-path overrides and deterministic discovery,
GGUF header/size validation, ChatML/plain/auto prompt formats, temperature-0
defaults, cooperative cancellation, exact/heuristic context accounting with an
explicit overflow error, a process-wide cache with reload-on-settings-change, a
sanitized `/health/` status and `manage.py llm_status`. A missing runtime or model
is reported explicitly while ingestion/retrieval keep working. The full suite
passes (336 tests) and lint is clean.

## NEXT ACTION

Implement Milestone 9: grounded QA, verification and exam handling in `apps/qa`.
Add versioned prompt template files (English rules + fa/ar/en output
instructions), a context builder that packs `SearchResponse` hits/citations
within the LLM context budget, and a `QAPipeline` that answers only from
evidence with document/page/section citations plus short verbatim quotes.
Implement not-found refusal from retrieval confidence, a post-generation
verification pass (normalized quote-in-context check, claim/quote support,
optional strict regeneration), conversation storage with a memory window and
standalone-query rewriting for follow-ups, streaming via the existing
`CancellationToken`, and direct-model mode only after explicit confirmation when
no documents are selected (answer labelled as ungrounded). Implement exam
handling: exact/fuzzy question-bank lookup, answer-key use, per-option evidence
for MCQ (multi-correct), true/false verdict, fill-in-the-blank exact term and
descriptive answers. Add tests with a scripted fake `LLMBackend` for grounded
success, unsupported quote/regeneration, refusal, citations, fa/ar/en language
parity, each exam type, question-bank lookup, follow-up rewriting and
direct-mode confirmation. Add bilingual docs and DECISIONS, update PROGRESS,
run the full suite + ruff, and commit. Do not build UI views yet (M10).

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
- **Session 3 discrepancy:** the working tree already contained a complete,
  passing (303 tests) but uncommitted M7 implementation while the ledger still
  marked M7 TODO. It was reviewed, linted, documented, wired into requirements
  and the ledger, and committed rather than rewritten.
- `sentence-transformers`, torch, bge-m3 and bge-reranker-v2-m3 are **not
  installed** on this host. Dense/reranker tests use the explicit `hash`/
  `heuristic` backends; production local-path loading is import-guarded and its
  quality will be measured in M12. The app explicitly runs `lexical_only`
  without them (never silently hashes).
- `llama-cpp-python` and GGUF weights are **not installed** on this host. LLM
  behaviour is verified with an injected fake runtime that receives the
  production keyword arguments; real-weight generation and quality are deferred
  to M11/M12. The app reports the missing runtime/model explicitly and keeps
  ingestion/lexical retrieval usable.
- `LLM_CHAT_FORMAT=auto` relies on the template embedded in the GGUF. If a model
  lacks a usable template, set `LLM_CHAT_FORMAT=chatml` or `plain`. Split GGUF
  shard sets are not yet supported.
- Only one LLM generation runs at a time per process (llama.cpp contexts are not
  thread-safe). The UI (M10) must serialize/queue generations; cancellation is
  cooperative between deltas.
- Prompt templates, answer/verification policy and exam handling are Milestone 9;
  `/health/` readiness is backend only, not an answer-quality signal.
- `RETRIEVAL_CONFIDENCE_THRESHOLD` (0.35) and `RETRIEVAL_MIN_COVERAGE` (0.30) are
  conservative initial values; M12 must tune them on the gold set and record
  recall/refusal trade-offs.
- Document replacement deletes the old file after the DB commit; a crash in the
  tiny window between commit and unlink could leave an unreferenced old file.
  `clear_temp_uploads()` and a future orphan-sweep command handle abandoned
  files; normal replace/delete paths are tested to leave none.
- FTS5/FAISS cleanup is now wired for delete (`pre_delete`), upload replacement
  and re-chunking; tests assert zero orphaned rows/vectors. A crash between the
  FTS write and FAISS write during indexing can leave a partially indexed
  document; the job fails/stays non-READY and a re-index performs id-based
  cleanup first.
