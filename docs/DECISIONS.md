# Technical Decision Log

Dated decisions, trade-offs and rejected alternatives. New decisions are added
at the top. Status values: `accepted`, `superseded`, `proposed`, `rejected`.

---

## D-016 — Grounded QA: evidence labels, strict quote verification and exam-bank answers

**Date:** 2026-11-23 · **Status:** accepted

Milestone 9 implements the answer layer in `apps.qa`. Accuracy and refusal
behaviour take priority over always returning text.

Choices:

1. **Evidence is labelled, not identified by file path.** The prompt receives
   `[S1]…[Sn]` blocks with filename/page/section headers; the model may only
   cite those labels. Document ids and paths never become citable handles, so an
   invented handle is detectable. `ContextSource.quote` remains the exact
   retrieved child text even when parent/neighbour context is packed.
2. **Hard context budget with an explicit failure.** The evidence budget is
   `LLM_CONTEXT_SIZE − LLM_MAX_TOKENS − QA_CONTEXT_SAFETY_TOKENS` (optionally
   capped by `QA_CONTEXT_MAX_TOKENS`). Oversized sources are truncated at a word
   boundary and recorded; dropped sources carry a reason. If nothing fits, the
   model is not called and the user gets `context_overflow`. This avoids the
   silent evidence loss that `LLMContextOverflowError` was designed to prevent.
3. **Deterministic verification is the gate.** Parsing tolerates markdown,
   Persian/Arabic labels, guillemets and missing section labels; verification is
   strict. Every cited `[S#]` must exist, every quote must occur verbatim after
   loose normalization (harakat, yeh/kaf, digits, ZWNJ, presentation forms), a
   quote found in a different source is a mismatch, every cited source needs a
   verified quote, and a factual answer needs an inline citation. On failure the
   pipeline regenerates once with the precise issue list, then withholds the
   answer. `NOT_FOUND` is always a refusal. A configurable non-strict mode marks
   the answer `verified=false` for debugging only.
4. **Optional LLM faithfulness check is deliberately postponed.** The brief
   lists it as optional. A second model pass would double latency and can itself
   hallucinate; M12 must measure whether it reduces unsupported answers on the
   gold set before it is enabled. It is documented as a known limitation rather
   than silently simulated.
5. **Exam questions are answered from the stored key, not generated.** The
   chunker already keeps question + options + key together. Lookup is restricted
   to question chunks, normalizes numbering/harakat/yeh-kaf/digits, requires an
   exact match or a fuzzy score ≥ `QA_EXAM_MATCH_THRESHOLD` with at least two
   meaningful tokens, and also compares the stem-plus-options form when the user
   pastes options. MCQ supports multiple correct labels; true/false emits a
   canonical verdict; fill-in-the-blank returns the exact term; descriptive
   returns the stored answer. A missing key falls back to grounded QA; an
   unrecognizable key becomes `needs_review` instead of a guess. The exam path
   makes no model call.
6. **Direct-model mode requires confirmation and is labelled ungrounded.** An
   explicitly empty document scope returns `confirmation_required` with a
   bilingual (en/fa/ar) payload and button labels; only `direct_confirmed=True`
   calls the model, without retrieval. The result is `grounded=false`,
   `verified=false` and has no citations, so the UI can label it as answered
   without documents. A non-empty scope with direct mode is rejected.
7. **Conversation memory is bounded and rewrites are sanitized.** Only answered
   turns enter the window (`QA_MAX_HISTORY_TURNS`, `QA_HISTORY_CHARS`). Short or
   follow-up questions are rewritten into one standalone query by the local
   model; the rewrite is rejected if it echoes prompt labels, is too long, says
   `NOT_FOUND` or equals the original. Any rewrite failure keeps the original
   question, so chat never breaks.
8. **Turn storage is structured.** `QATurn` stores citations, verification,
   exam data, warnings and retrieval metadata as JSON, so old turns keep
   rendering after prompt changes. Sequence allocation is transactional.

**Prompt versioning:** templates are UTF-8 files named `<name>_<version>.txt`;
`QA_PROMPT_VERSION` selects one. Structural labels stay English for
deterministic parsing; a separate language instruction controls speech. Missing
placeholders and path traversal are rejected at load time.

**Rejected:** free-form model citations such as filenames/page numbers (easy to
fabricate); trusting `generated answer` when the quote check fails; returning a
best-effort answer in direct mode without confirmation; injecting retrieved text
without `[S#]` labels; an unmeasured LLM-as-judge pass; storing prompt text in
the conversation history; exam answers generated when a stored key exists.

---

## D-015 — In-process llama.cpp with Qwen2.5 GGUF profiles

**Date:** 2026-11-23 · **Status:** accepted

Milestone 8 implements the primary LLM backend as an in-process
`llama-cpp-python` runtime over a local GGUF file. The QA layer depends on a
backend-neutral `LLMBackend` (`generate` streaming, options, cancellation,
context accounting, close); no Ollama and no model HTTP server are used.

Choices:

1. **In-process, not a subprocess.** A single local user does not benefit from a
   separate server; in-process removes lifecycle/PID/socket complexity and keeps
   the air-gapped install smaller. Generation is serialized because a llama.cpp
   context is not thread-safe. `scripts/run.sh` already supervises the web
   process; nothing extra must be stopped.
2. **Profiles are configuration.** `small`/`medium`/`large` map to
   Qwen2.5-3B/7B/14B-Instruct Q4_K_M GGUF at `models/llm/`, with global and
   per-profile path overrides plus deterministic discovery. Qwen2.5-Instruct has
   official GGUFs, Apache-2.0 licensing, strong fa/ar/en behaviour for its size
   and a reliable ChatML template. M12 benchmarks quality/throughput and may
   change defaults; no code is tied to the model.
3. **CPU by default, GPU by layer count.** `LLM_GPU_LAYERS=0` is CPU-only; a
   CUDA/Metal build of llama-cpp-python can offload layers without app changes.
4. **Temperature 0 and explicit limits.** Grounded answering requires near-zero
   sampling. `GenerationOptions` validates temperature, top-p, repetition
   penalty and output budget. If prompt + answer exceeds the context, the
   backend raises `LLMContextOverflowError`; it never silently truncates
   evidence. M9 owns evidence/history trimming.
5. **Cancellation is cooperative.** A thread-safe `CancellationToken` is checked
   between deltas, allowing the UI stop button to end generation while preserving
   partial text.
6. **Readiness never loads the model.** `llm_status()`/`/health/` check the
   runtime package and validate file size + GGUF magic only. `manage.py
   llm_status [--json]` exposes the same check to scripts.
7. **No silent fallback.** A missing runtime/model is an explicit
   `LLMUnavailableError`; the document pipeline and lexical retrieval still work.
   There is no hidden smaller model or heuristic answer generator.

**Dependencies:** `llama-cpp-python==0.3.37` is in `requirements-llm.txt` (MIT)
because it requires a C++ build and is not needed for ingestion/retrieval tests.
`requirements-ml.txt` holds the optional sentence-transformers/torch stack
(Apache-2.0/BSD-3-Clause). Model weights: Qwen2.5 Apache-2.0.

**Rejected:** Ollama (explicitly forbidden); a separate llama.cpp server
(unneeded process/socket lifecycle for one user); defaulting to the 7B/14B model
on low-RAM machines (3.8 GB host); using the GGUF chat template blindly without a
`chatml`/`plain` escape hatch (templates are sometimes missing); passing URLs to
the runtime (offline guarantee).

---

## D-014 — Hybrid retrieval: FTS5 + FAISS with chunk-id vectors, weighted RRF and conservative refusal

**Date:** 2026-11-23 · **Status:** accepted

Milestone 7 implements dense retrieval over local BAAI/bge-m3 embeddings,
lexical retrieval over SQLite FTS5/BM25, weighted Reciprocal Rank Fusion,
local bge-reranker-v2-m3 reranking, parent/neighbour context expansion and an
explicit evidence-sufficiency decision.

Key choices:

1. **FAISS id = `DocumentChunk.id`.** `IndexIDMap(IndexFlatIP)` avoids a second
   mapping and makes delete/replace a deterministic id operation with no
   positional shifts. Writes are lock-protected, temp-file + fsync + `os.replace`
   atomic, and guarded by a metadata sidecar (model, dimension, count, size).
   A model/dimension change is refused with a rebuild instruction instead of
   mixing incompatible vector spaces.
2. **FTS5 is an index, not a model.** The virtual table's `rowid` is the chunk
   id. Three columns (words, stems, 3–5-grams) are written once so M12 can tune
   BM25 weights without re-ingestion (D-011). N-grams are a bounded, down-weighted
   fallback for OCR/spelling damage.
3. **RRF, then a local cross-encoder.** RRF needs no score calibration between
   BM25 and cosine, which matters across three languages. The reranker reorders
   the candidate pool only; a missing/failing model keeps RRF order and records a
   warning. No heuristic is substituted silently outside explicit tests.
4. **`auto` never falls back to the hash backend.** A deterministic hash index
   would look healthy but carry no semantics. Missing model ⇒ explicit
   `lexical_only` mode with warnings on the document and job payload; a model that
   loads but fails inference fails the job and does not mark the document READY.
5. **Refusal is part of retrieval.** Confidence blends top-chunk query-term
   coverage (50%), normalized reranker/RRF score (30%), dense/lexical top-3
   agreement (10%) and exact phrase match (10%). Zero coverage forces zero
   confidence, so a similarity collision cannot bypass refusal. Defaults
   (`MIN_COVERAGE=0.30`, `CONFIDENCE_THRESHOLD=0.35`, `MIN_HITS=1`) are
   deliberately conservative and will be tuned by the M12 gold set.
6. **Context expansion is separate from the citation quote.** A hit may carry its
   parent/neighbours as `context`, but `Citation.quote` is always the exact
   retrieved child text from the display form, so quotes remain verbatim.
7. **Scope semantics are explicit.** `document_ids=None` = all READY documents;
   a tuple = exactly those; `()` = none. Empty scope never means “all”.

**Dependencies / licensing:** `faiss-cpu` (MIT) is now in `requirements.txt`.
`sentence-transformers` (Apache-2.0), torch (BSD-3-Clause) and the local model
weights (bge-m3 MIT, bge-reranker-v2-m3 Apache-2.0) live in the optional
`requirements-ml.txt` because they are large and not needed for ingestion or
lexical retrieval. The offline bundle (M11) will vendor and checksum them.

**Trade-offs:** `IndexFlatIP` is exhaustive O(n) search; appropriate for a
single-user local corpus and exact. A document-scope filter resolves allowed chunk
ids in the ORM, which is O(corpus) per query; acceptable at this scale and
replaceable with an id-batched selector later. FTS5 requires SQLite; other
databases degrade to dense-only.

**Rejected:** score normalization between BM25 and cosine (language-dependent,
fragile); a silent hash embedding default (misleading); silent heuristic
reranking (unmeasured quality); storing only child text without parent context
(loses section context); FAISS positional ids (unsafe on deletion).

---

## D-013 — Custom ORM job queue instead of Huey/django-q2

**Date:** 2026-11-23 · **Status:** accepted

Milestone 6 needs a durable queue with no Redis, restart recovery, retries and
live progress on a single-user SQLite install. A small `IngestionJob` model with
transactional claiming, heartbeats, exponential backoff and stale-job recovery
is implemented in `apps/ingestion/jobs.py`.

**Rationale:** no extra dependency or broker configuration in the air-gapped
bundle; the queue is inspectable through the same ORM as the rest of the app;
job semantics (one active job per document, stage weights, ETA, bilingual
labels) are first-class and fully testable. The workload is serial, so a
broker's concurrency features are unused.

**Trade-offs:** no multi-process fan-out out of the box (one worker is
recommended; claiming is still safe for two); heartbeats are written at stage
boundaries, so a very long OCR job needs a stale threshold above its runtime
(default 30 minutes). A background heartbeat can be added later without changing
the model.

**Rejected:** Huey+SQLite (extra dependency, its scheduler/storage semantics add
surface area for little benefit); django-q2 ORM broker (heavier, less control
over progress/ETA fields); Celery (needs Redis/RabbitMQ, explicitly forbidden).

---

## D-001 — Start a new Django repository; do not modify the FastAPI prototype

**Date:** 2026-11-21 · **Status:** accepted

`/home/itman/offline-ai` is an existing FastAPI + BM25 prototype. The master
prompt requires Django, FAISS, hybrid retrieval, a DB-backed job queue and a
full bilingual UI. Per the session protocol, because no `docs/PROGRESS.md`
existed, this session starts a fresh repository at `/home/itman/offline-rag`.
The prototype remains untouched for reference and user data preservation.

**Rejected:** refactoring the FastAPI app in place (would mix architectures and
risk destroying prior user work).

---

## D-002 — Python 3.10 virtual environment with Django 5.2 LTS

**Date:** 2026-11-21 · **Status:** accepted

The host has Python 3.14 (too new for Django 5.2's supported range) and Python
3.10. We use `/usr/bin/python3.10` in `.venv` and pin Django 5.2.19. Code targets
Python 3.10 syntax (`from __future__ import annotations` where useful) while
remaining compatible with 3.11/3.12 on other machines.

**Rejected:** Django 6.x (prompt asks for Django 5.x); installing a new Python
interpreter (unnecessary for a local offline deployment).

---

## D-003 — PyMuPDF for PDF extraction, with a documented licensing caveat

**Date:** 2026-11-21 · **Status:** accepted with caveat

PyMuPDF is the most reliable local PDF text/table extractor and is used for
Milestone 4. It is AGPL-3.0, which conflicts with an MIT-only distribution.
The project records this in `THIRD_PARTY_LICENSES.md`; an optional pure-Python
(`pypdf`) fallback will be added so users can avoid AGPL if required. The
default offline bundle documents the obligation.

**Alternatives:** `pypdf` (weaker layout/table handling), `pdfplumber`
(MIT, slower, still depends on pdfminer), `pdftotext` (external binary, weaker
structure).

---

## D-004 — Model profile choices (defaults confirmed in M8; benchmark in M12)

**Date:** 2026-11-21 · **Status:** accepted for defaults

| Role | Default | License | Rationale |
|---|---|---|---|
| LLM small | Qwen2.5-3B-Instruct Q4_K_M | Apache-2.0 | Fits ~8 GB RAM CPU-only; good fa/ar/en |
| LLM medium | Qwen2.5-7B-Instruct Q4_K_M | Apache-2.0 | Better reasoning if RAM ≥ 12 GB |
| LLM large | Qwen2.5-14B-Instruct Q4_K_M | Apache-2.0 | Optional high-RAM profile |
| Embeddings | BAAI/bge-m3 | MIT | Multilingual dense retrieval, 8k context |
| Reranker | BAAI/bge-reranker-v2-m3 | Apache-2.0 | Strong multilingual cross-encoder |
| OCR | Tesseract 5 + tessdata_best | Apache-2.0 | `fas`, `ara`, `eng` |

The host has 3.8 GB RAM, so the small profile is the only practical local test
target. The `LLMBackend` interface keeps model choice configurable; final
selection and benchmark numbers will be recorded in M12.

---

## D-005 — Two text forms with explicit offset mapping

**Date:** 2026-11-21 · **Status:** accepted

Every extracted block keeps:

1. **display text** — original logical-order text, only safe cleanup (NFC,
   control/BOM removal, line-ending normalization). Diacritics, ZWNJ and
   presentation-form glyphs are preserved for citations.
2. **search text** — aggressively normalized (NFKC, presentation forms folded,
   diacritics/tatweel/BiDi marks removed, letter/digit/punctuation unification,
   ZWNJ variants handled) for indexing and matching.

A per-character offset map from search text back to display text lets citations
highlight the exact original span. A separate **strict** search form preserves
hamza/yeh/kaf distinctions so exact quoted matches can be scored higher.

**Rejected:** normalizing in place (loses faithful quotes); storing only the
original (misses spelling variants).

---

## D-006 — SQLite FTS5 + FAISS + RRF, no external search service

**Date:** 2026-11-21 · **Status:** accepted

Metadata/chunks live in SQLite via Django ORM. Lexical search uses SQLite FTS5
(BM25) over normalized pre-tokenized text plus a character n-gram column.
Dense search uses `faiss-cpu` with `IndexIDMap` for id-based deletion. Results
are fused with Reciprocal Rank Fusion and reranked locally. This avoids Redis,
Elasticsearch and Chroma while satisfying deletion/atomicity requirements.

---

## D-007 — DB-backed worker queue, no Redis

**Date:** 2026-11-21 · **Status:** proposed

Use Huey with its SQLite storage backend (or `django-q2` ORM broker) for
ingestion jobs so jobs survive restarts and can be retried. Final choice will
be validated in M6 against Python 3.10 and Django 5.2. Jobs must be idempotent
and resumable; a supervised worker is started by `scripts/run.sh`.

---

## D-008 — Offline installation artifacts

**Date:** 2026-11-21 · **Status:** accepted

`scripts/download_models.sh` is the only network-using step. It downloads GGUF
and Hugging Face model directories plus `tessdata_best`, verifies SHA-256
checksums, and writes a manifest. `scripts/build_offline_bundle.sh` packages
`pip download` wheels, models, tessdata and fonts for air-gapped installation.
At runtime all HTTP access is loopback-only and a socket-blocking test enforces
it.

---

## D-009 — UI: Django templates + vanilla JS, vendored fonts/assets

**Date:** 2026-11-21 · **Status:** accepted

No Node build step. All CSS/JS/fonts are vendored under `static/`; Vazirmatn
(OFL-1.1) and Noto Naskh Arabic (OFL-1.1) will be added in M10. Theme is
persisted in `localStorage` with a no-flash inline script and OS preference
fallback. `dir="auto"` is applied to user/model text; stored text is always
logical order.

---

## D-010 — Normalization is pure; ZWNJ/space equivalence lives in query variants

**Date:** 2026-11-21 · **Status:** accepted

`normalize_search()` does not globally turn spaces between Persian morphemes
into ZWNJ (or vice versa). The standalone word `می` can mean “wine”, and
unconditional joining would corrupt valid text. Instead:

- the search form is a deterministic, idempotent transform;
- `generate_query_variants()` emits joined/spaced/half-space forms (plus
  Arabic↔Persian yeh/kaf, digit and diacritic variants);
- retrieval fuses variant results with weights;
- an acceptance test asserts every required pair shares at least one search
  form.

This preserves both accuracy and the user-visible “all spellings match”
behaviour. A strict search form preserves hamza/yeh/kaf/teh-marbuta/ZWNJ for
exact quoted matches, scored higher than loose variants.

---

## D-011 — Three lexical views: words + conservative stems + char n-grams

**Date:** 2026-11-21 · **Status:** accepted

FTS5 indexes normalized words, lightly stemmed words and character 3–5-grams.
Stemming is deliberately conservative (minimum three characters, small affix
lists, exception lists) because aggressive Arabic/Persian stemming destroys
meaning. Whether stems are weighted in BM25 will be decided by the M12
evaluation harness; all three views are stored now so tuning does not require
re-ingestion.

---

## D-012 — Content sniffing and document identity semantics

**Date:** 2026-11-21 · **Status:** accepted

Uploads are validated by inspecting bytes (magic numbers, ZIP container
structure, text decoding/classification), never by trusting the extension.
Identity is `normalized_filename` (NFKC + casefold + basename) plus SHA-256.
Semantics:

- same name + same hash → no-op (“identical”);
- same name + different hash → atomic in-place replacement, `version += 1`,
  old chunks/files removed;
- same hash + different name → not indexed twice; the caller may rename the
  existing document (`rename_existing=True`) or keep the old name;
- new name + new hash → new document.

Files are streamed to a temp file with a size cap, moved with `os.replace`, and
the old file is removed only after a successful replacement commit. A
`post_delete` signal removes files for every deletion path.

**Rejected:** extension-based validation (trivially spoofable), hash-only
identity (would hide renames), and filename-only identity (would duplicate
content).

