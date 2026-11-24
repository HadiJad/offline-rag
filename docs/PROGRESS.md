# Progress Ledger

**Project:** Offline Multilingual (Persian / Arabic / English) Document-Grounded QA
**Status:** All milestones complete (M1–M13) — maintenance mode
**Last updated:** 2026-11-24 (session 9)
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
| M9 | Grounded QA + verification + exam handling + direct-model mode | **DONE** | `apps/qa/{pipeline,context,verification,exams,conversation,prompts,models,admin}.py`, `apps/qa/prompts/*.txt`, `apps/qa/migrations/0001_initial.py`, `apps/qa/README.md`, `tests/unit/{qa_helpers,test_qa_*}.py`, `docs/en/qa.md`, `docs/fa/qa.md`; settings/`.env.example` QA block; `apps/llm/registry.py` shared generation options | `.venv/bin/python -m pytest tests/unit/test_qa_*.py -q` → **96 passed**; full suite → **432 passed**; `.venv/bin/ruff check .` → clean; `.venv/bin/python manage.py check` → no issues; `makemigrations --check --dry-run` → no changes; tests cover prompt safety/versions, context budgets/truncation/dedup, parser tolerance, every verification failure, fa/ar quote parity (harakat/yeh/kaf/digits/ZWNJ), all exam formats and multi-correct keys, options-inclusive matching, history rewriting, localized refusals, direct-mode confirmation payload, exam answers without generation, persistence, streaming events, cancellation, overflow and missing runtime | Evidence blocks labelled `[S#]`; strict quote-in-source gate with one regeneration; model-reported NOT_FOUND is a refusal; exam path uses stored keys and never calls the model; direct mode requires confirmation and is labelled ungrounded; session review also fixed mid-stream cancellation detection and simplified retrieval-refusal normalization |
| M10 | UI (chat, documents, dark/light, bilingual, sources, Exit) | **DONE** | `apps/ui/{views,urls,i18n,presentation,middleware,context_processors}.py`, `apps/ui/templatetags/ui_tags.py`, `config/runtime_preferences.py`, `templates/base.html`, `apps/ui/templates/ui/{home,documents,chat,settings,stopped,exit_error,_turn}.html`, `static/css/app.css`, `static/js/{common,theme,documents,chat,settings}.js`, `static/fonts/`, `tests/unit/test_ui_views.py`, `docs/en/ui.md`, `docs/fa/ui.md`, settings/`.env.example` UI block | `.venv/bin/python -m pytest tests/unit/test_ui_views.py -q` → **26 passed**; full suite → **458 passed**; `.venv/bin/ruff check .` → clean; `.venv/bin/python manage.py check` → no issues; `makemigrations --check --dry-run` → no changes; tests cover RTL/LTR cookie switching, no-flash script order and local fonts, embedded library/scope controls, existing turn/source rendering, upload→job→progress APIs, report and source quote highlighting, SSE result/refusal/confirmation events, generation 409/stop token, session-scoped conversation deletion, settings validation/persistence/reset, POST/CSRF/loopback Exit rejection, a real supervisor subprocess killing its child, and static-offline contracts | Server-rendered pages progressively enhanced by vanilla JS (D-017); shared fa/en dictionary instead of compiled gettext; scope shared through `localStorage`; SSE uses POST + `fetch` reader because `EventSource` cannot send CSRF; one generation per process with a cancellation registry; settings overlay is an atomic validated JSON allow-list applied by middleware and before jobs; Exit only signals the `run.sh` supervisor (full scripts M11); source panel renders the verified final result, not an unverified draft |
| M11 | Scripts (setup/run/stop/offline bundle) | **DONE** | `scripts/{setup,run,stop,download_models,build_offline_bundle}.sh`, `scripts/lib/common.sh`, `scripts/models.lock`, `Makefile`, `requirements.txt` (gunicorn, WhiteNoise), `config/settings/{base,test}.py`, `tests/unit/test_scripts.py`, `docs/en/run.md`, `docs/fa/run.md`, installation/configuration/README/`.env.example` updates | `.venv/bin/python -m pytest -q` → **478 passed** (20 script tests); `.venv/bin/ruff check .` → clean; `.venv/bin/python manage.py check` → no issues; `makemigrations --check --dry-run` → no changes; a real `run.sh` + gunicorn/gthread + WhiteNoise start on 127.0.0.1 served `/health/`, `/`, CSS and the vendored font with 200, and `stop.sh` removed supervisor/web/worker PIDs and processes; script tests cover bash syntax/exec bits/help, manifest pinning for all model kinds, checksum accept/reject, dry-run output and a real supervisor with two sleep children that `stop.sh` stops | One supervisor owns the tree; gunicorn 27.0.1 `gthread` (1 worker/8 threads) + WhiteNoise 6.12.0 for static; manifest is commit-pinned and SHA-256 verified; 7B/14B use bartowski single-file Q4_K_M because official repos are split shards; bundle = source + wheels + models/tessdata + generated `install.sh`; decisions in D-018 |
| M12 | Evaluation harness + tuning | **DONE** | `apps/evaluation/{__init__,apps,metrics,datasets,harness,README}.py`, `config/settings/eval.py`, `scripts/eval.py`, `tests/eval/gold_set.json`, `tests/unit/test_evaluation.py`, `config/settings/base.py`, `.env.example`, `docs/en/{testing,qa,configuration}.md`, `docs/fa/{testing,qa,configuration}.md` | `.venv/bin/python -m pytest -q` → **507 passed** (29 evaluation tests); `.venv/bin/ruff check .` → clean; `.venv/bin/python manage.py check` → no issues; `makemigrations --check --dry-run` → no changes; `.venv/bin/python scripts/eval.py --tune` → Recall@1 92.86%, Recall@3/5/10 100%, MRR 0.9524, answerable sufficient 100%, unanswerable refusal 100%, exam accuracy 100%, unmatched exam rejection 100%, answer-term/citation/quote validity 100%, missing-evidence refusal 100%; `scripts/eval.py --check` exits 0; tests cover gold-set validation, pure metrics/threshold tie-breaking, corpus indexing, the end-to-end baseline, JSON/Markdown output and CLI gates | Deterministic default (`hash` + `heuristic` + oracle LLM) measures the pipeline without weights; real models are opt-in with `--embedding auto --reranker auto --llm auto`; isolated `config.settings.eval`; retrieval defaults retained (answerable ≥0.4842 confidence/0.50 coverage, closest unanswerable 0.3487/0.3333); exam threshold raised 0.82→0.90 because the false match scored 0.8727 and real matches 1.0; LLM-as-judge remains deferred; decisions in D-019 |
| M13 | Full bilingual docs + GitHub polish | **DONE** | `docs/en/{README,data-model,ingestion,customization,security,limitations}.md`, `docs/fa/{README,data-model,ingestion,customization,security,limitations}.md`, `README.md`, `README.fa.md`, `SECURITY.md`, `samples/` (CC0 fa/ar/en/mixed docs + demo questions), `tests/integration/test_offline_network.py`, `.github/workflows/ci.yml`, `Makefile`, `THIRD_PARTY_LICENSES.md`, `docs/PROGRESS.md`, `docs/DECISIONS.md` | `.venv/bin/python -m pytest -q` → **511 passed** (4 offline-guard tests); `.venv/bin/ruff check .` → clean; `.venv/bin/python manage.py check` → no issues; `makemigrations --check --dry-run` → no changes; `scripts/eval.py --check --quiet` and `make eval` → exit 0; docs indexes/root READMEs cross-link every chapter and the sample set | Socket guard blocks non-loopback `getaddrinfo`/`connect`/`connect_ex` and runs `/health/`, `/` and the full evaluation under the guard; all five pending chapters written in both languages; CI adds migration and evaluation gates; decisions in D-020 |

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
is reported explicitly while ingestion/retrieval keep working. Milestone 9 adds
the answer layer: versioned prompt templates, `[S#]` evidence packing inside the
model context budget with truncation/drop reports, a strict citation and verbatim
quote verifier (loose harakat/yeh/kaf/digit/ZWNJ matching), one feedback
regeneration and withholding on failure, localized refusals, model-reported
NOT_FOUND handling, exam question-bank answers from stored keys, bilingual
direct-mode confirmation, bounded conversation memory with standalone follow-up
rewriting, streaming events, cancellation, and `Conversation`/`QATurn`
persistence. Milestone 10 adds the bilingual web interface: a Persian/English
dictionary with RTL/LTR switching, a no-flash light/dark/system theme, a
responsive document library with drag-and-drop upload, live browser upload plus
polled weighted ingestion progress, extraction reports and delete/retry/re-index
actions, a localStorage-shared chat scope, POST/streamed SSE chat with stop,
copy, regenerate, session-scoped history and a source dialog that highlights the
verified quote, a bilingual direct-mode confirmation flow, an allow-listed
settings overlay persisted atomically and applied by the web middleware and
ingestion worker, and a CSRF-protected loopback-only Exit endpoint that signals
the supervisor PID. Milestone 11 adds the lifecycle and delivery layer: an
idempotent `setup.sh`, a checksum-pinned `download_models.sh` backed by
`models.lock`, a supervisor `run.sh` that writes the PID file and runs gunicorn
(`gthread`) plus the ingestion worker, a `stop.sh` that verifies the PID and
cleans up children/PID files, a dry-run-capable `build_offline_bundle.sh` that
produces source + wheels + verified models/tessdata + a generated offline
installer, a `Makefile`, bilingual run/stop docs, and script tests that execute
the real lifecycle. Milestone 12 adds the evaluation and tuning layer: a
model-free gold set covering fa/ar/en/mixed text and spelling variants, a
pure-metrics module, an isolated `apps/evaluation` harness with an oracle LLM and
deterministic hash/heuristic backends, `scripts/eval.py` with `--tune`, JSON,
Markdown and `--check` gates, 29 tests, and tuned defaults (retrieval retained at
0.35/0.30; exam fuzzy matching raised to 0.90). On the deterministic baseline the
harness reports 100% Recall@3/5/10, 100% refusal for unanswerable questions, 100%
exam accuracy/rejection and 100% citation/quote validity. Milestone 13 completes
the documentation and GitHub-readiness layer: the five remaining chapters (data
model, ingestion pipeline, “how to modify the system”, security/privacy and
known limitations) are written in both `docs/en/` and `docs/fa/` and linked from
both indexes and the root READMEs; the root READMEs document testing/evaluation
commands and the sample set; `SECURITY.md` and CC0 fa/ar/en/mixed sample
documents (with demo questions and an exam bank) are added; the CI workflow now
also gates missing migrations and the evaluation baseline; `make eval` wraps the
gate; and `tests/integration/test_offline_network.py` installs a socket guard
that fails on any non-loopback DNS/connect while exercising the web UI and the
full evaluation pipeline. The full suite passes (511 tests) and lint is clean.

## NEXT ACTION

All milestones are complete. Remaining work is acceptance on a host with the
real weights: run `scripts/download_models.sh --all`, then
`scripts/eval.py --embedding auto --reranker auto --llm auto` and record
quality/throughput in `docs/en/testing.md` / `docs/fa/testing.md`. Candidates for
later maintenance are an orphan-file sweep command, a browser smoke suite, the
deferred LLM-as-judge faithfulness experiment (D-019), and the optional `pypdf`
extraction backend for MIT-only distributions (D-003).

## Known issues / deviations

- System Python is 3.14, but Django 5.2 supports 3.10–3.13. The project uses the
  available `/usr/bin/python3.10` and documents Python 3.10+ (3.11+ recommended
  in docs; see `DECISIONS.md` D-002).
- Tesseract has `fas`, `eng`, `osd` installed but **not `ara`** on this machine.
  `scripts/download_models.sh --tessdata` downloads `ara.traineddata` into
  `MODELS_DIR/tessdata` and `run.sh`/`setup.sh` export that directory as
  `TESSDATA_PREFIX`; the system package can be installed instead. OCR tests that
  need Arabic are skipped until it exists (M4).
- PyMuPDF is AGPL-3.0; the project is MIT. Tracked as D-003 with a planned
  optional extraction backend.
- No `.env` committed; local dev uses defaults. Production requires
  `DJANGO_SECRET_KEY`.
- `docs/en` and `docs/fa` contain architecture, data model, ingestion pipeline,
  configuration, installation, NLP, documents, extraction, chunking, jobs,
  retrieval, LLM, QA, UI, run/stop, testing/evaluation, customization, security,
  troubleshooting and limitations chapters. Both indexes cross-link them.
- The offline guarantee is enforced at runtime by settings flags and at test time
  by `tests/integration/test_offline_network.py`, which blocks non-loopback
  `getaddrinfo`/`connect`/`connect_ex` while exercising `/health/`, `/` and the
  full evaluation pipeline. The guard is per-test; it is not an OS firewall, so
  an operator should still keep the host network policy strict.
- **Session 3 discrepancy:** the working tree already contained a complete,
  passing (303 tests) but uncommitted M7 implementation while the ledger still
  marked M7 TODO. It was reviewed, linted, documented, wired into requirements
  and the ledger, and committed rather than rewritten.
- **Session 4 discrepancy:** the working tree contained an uncommitted M9
  implementation (prompts, context, verification, exams, conversation, pipeline,
  models, admin, settings) while the ledger still marked M9 TODO and no M9 tests
  existed. It was reviewed and kept; this session added the 96-test QA suite,
  bilingual docs, the confirmation payload, options-inclusive exam matching,
  simplified refusal normalization and a mid-stream cancellation fix, then
  committed rather than recreating the work.
- **Session 5 discrepancy:** the working tree already contained an uncommitted
  M10 UI implementation (views, templates, static assets, runtime settings
  overlay, UI tests) while the ledger still marked M10 TODO and `DECISIONS.md`
  lacked D-017. It was reviewed, completed and verified rather than recreated;
  D-017 and the M10 evidence row were added in this session.
- **Session 6:** the M11 shell scripts and manifest existed uncommitted. They
  were reviewed, and the review fixed a real `download_models.sh` bug (an EXIT
  trap returning 1 after a successful verification), made PID liveness
  zombie-aware so `stop.sh` exits cleanly, narrowed the supervisor ownership
  match, simplified the generated offline installer's array expansion, wired
  WhiteNoise, and added the missing tests/docs before commit.
- **Session 7:** the M12 evaluation package, gold set and CLI existed
  uncommitted. They were reviewed end-to-end; the review fixed the oracle's dead
  prompt loop, the retriever's shadowed `top_k`, the pipeline display
  denominator, and threshold tie-breaking (prefer the current defaults). The
  exam fuzzy threshold was raised from 0.82 to 0.90 after measuring a false
  match at 0.8727 versus 1.0 for every real match. Experiments were added for
  gold validation, metrics, corpus construction, the end-to-end baseline, JSON
  output and CLI gates, and the bilingual docs/decisions were updated before
  commit.
- **Session 8:** M13 added the five missing bilingual chapters, cross-linked
  both indexes and root READMEs, documented test/eval commands, added CC0 sample
  documents and demo questions, wrote `SECURITY.md`, extended the CI workflow
  with migration/evaluation gates, added `make eval`, and added the socket-level
  offline guard. All checks pass with 511 tests; see D-020.
- **Session 9:** the M13 work (5 new English + 5 new Persian chapters, sample
  documents, `SECURITY.md`, offline socket guard, CI/eval/Makefile updates) was
  complete in the working tree but uncommitted, while the ledger already marked
  M13 DONE. It was re-verified rather than rewritten: `pytest -q` → 511 passed,
  `ruff check .` → clean, `manage.py check` → no issues,
  `makemigrations --check --dry-run` → no changes,
  `scripts/eval.py --check --quiet` → exit 0 (all gates 100%), and every link in
  both documentation indexes resolves. It was then committed. No code or docs
  were changed except this ledger entry. Discrepancy: ledger claimed the M13
  commit was made in session 8; the commit itself was outstanding.
  Post-commit lifecycle smoke test: `scripts/run.sh --host 127.0.0.1 --port 8765
  --no-worker` served `/health/` (200, `"offline": true`), `/` (200) and
  `/static/css/app.css` (200); `scripts/stop.sh` exited 0 and the port closed.
  The missing local GGUF/bge-m3 weights were reported as warnings, as designed.
- `normalize_search` deliberately does **not** globally equate `می خواهم` with
  `میخواهم` (the standalone word `می` can mean “wine”). Query variants provide
  the equivalence; see D-010.
- The optional LLM-as-judge faithfulness pass is **not enabled**. Verification
  is deterministic quote-in-source/citation checking (D-016). M12 measured the
  deterministic pipeline but had no real-weight answer corpus on this host; a
  semantic second pass would add nondeterminism and a second model dependency
  without a demonstrated gain on the current gold set (D-019), so it remains a
  future experiment.
- Quote verification proves the quoted span exists in the cited evidence, not
  full logical entailment of the surrounding paraphrase. Strict refusal and the
  prompt reduce but cannot eliminate subtle misinterpretation.
- Exam answers trust a successfully parsed stored answer key. An incorrect key
  in the uploaded document will produce an incorrect (but accurately cited)
  exam answer; only unrecognizable keys become `needs_review`.
- `/health/` readiness remains backend-only and is not an answer-quality signal.
  `QAPipeline.stream_answer` is exposed through `POST /api/chat/stream/`; streams
  are POST-based SSE parsed with `fetch`, because `EventSource` cannot carry a
  JSON body or CSRF token.
- Only one LLM generation runs at a time per process (llama.cpp contexts are not
  thread-safe). The UI serializes/queues generations and returns HTTP 409 when
  another answer is active; cancellation is cooperative between deltas and a
  stopped turn stores no partial answer.
- `sentence-transformers`, torch, bge-m3 and bge-reranker-v2-m3 are **not
  installed** on this host. Dense/reranker tests use the explicit `hash`/
  `heuristic` backends; production local-path loading is import-guarded and its
  quality remains to be measured with `scripts/eval.py --embedding auto
  --reranker auto`. The app explicitly runs `lexical_only` without them (never
  silently hashes). The M12 deterministic baseline is not a bge-m3 quality claim.
- `llama-cpp-python` and GGUF weights are **not installed** on this host. LLM
  behaviour is verified with an injected fake runtime that receives the
  production keyword arguments; real-weight generation and quality remain an
  acceptance activity (`scripts/eval.py --llm auto`) on a host with the models.
  The app reports the missing runtime/model explicitly and keeps
  ingestion/lexical retrieval usable.
- The M11 scripts were exercised without downloading the multi-gigabyte GGUF and
  BAAI weights: the manifest URLs, sizes and SHA-256 values were fetched and
  pinned, `--verify-only` was tested against synthetic files, and the real
  gunicorn/worker lifecycle was smoke-tested. A full `download_models.sh --all`
  plus real-model `scripts/eval.py --embedding auto --reranker auto --llm auto`
  run remains an acceptance activity on a host with the models (or after an
  offline bundle install).
- `LLM_CHAT_FORMAT=auto` relies on the template embedded in the GGUF. If a model
  lacks a usable template, set `LLM_CHAT_FORMAT=chatml` or `plain`. Split GGUF
  shard sets are not yet supported.
- The settings overlay is applied in-process by middleware and by the ingestion
  worker when a job starts. A multi-worker deployment would need each process to
  re-read the file (already done per request/job) and should not edit it by hand;
  cross-process notification/broadcast is intentionally deferred.
- The sources panel is rendered from the authoritative final result, not from the
  early `sources` event, so a failed verification cannot leave a stable citation
  list attached to cleared text. Streamed `sources` events remain in the contract
  for future progressive UI.
- The Exit button only signals the supervisor PID; the full process tree is
  owned by `scripts/run.sh` and `scripts/stop.sh` (M11). `stop.sh` verifies that
  the PID still looks like `run.sh`, treats zombies as stopped and escalates
  TERM→KILL; when no PID file exists the UI reports a clear configuration error.
- UI behaviour is tested through Django request/response tests and static
  contract checks (no browser automation or screenshot suite). JavaScript is
  dependency-free and no Node build/test step is required; manual browser
  verification remains an acceptance activity (D-017).
- gunicorn runs one worker by design: llama.cpp contexts and the generation lock
  are process-local, and the DB queue is sized for one worker. Threads provide
  concurrency. `run.sh --workers N` warns for N > 1.
- WhiteNoise serves collected static files; `run.sh` runs `collectstatic` on
  each start and `WHITENOISE_MAX_AGE=0` avoids stale assets. A manual
  `runserver` under `prod` without `collectstatic` will not serve static files.
- `RETRIEVAL_CONFIDENCE_THRESHOLD` (0.35) and `RETRIEVAL_MIN_COVERAGE` (0.30)
  were retained after M12: all answerable gold probes are at least `0.4842`
  confidence / `0.50` coverage, while the closest unanswerable probe is
  `0.3487` / `0.3333`. `QA_EXAM_MATCH_THRESHOLD` is now `0.90` because the M12
  false-match probe scored `0.8727` and every real match scored `1.0`. The gold
  set is small; extend it before trusting changes close to either boundary.
- Document replacement deletes the old file after the DB commit; a crash in the
  tiny window between commit and unlink could leave an unreferenced old file.
  `clear_temp_uploads()` and a future orphan-sweep command handle abandoned
  files; normal replace/delete paths are tested to leave none.
- FTS5/FAISS cleanup is now wired for delete (`pre_delete`), upload replacement
  and re-chunking; tests assert zero orphaned rows/vectors. A crash between the
  FTS write and FAISS write during indexing can leave a partially indexed
  document; the job fails/stays non-READY and a re-index performs id-based
  cleanup first.
