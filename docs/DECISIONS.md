# Technical Decision Log

Dated decisions, trade-offs and rejected alternatives. New decisions are added
at the top. Status values: `accepted`, `superseded`, `proposed`, `rejected`.

---

## D-021 — Portable llama.cpp 0.3.38 and an explicit low-RAM GGUF override

**Date:** 2026-11-24 · **Status:** accepted

The pinned runtime was raised from `0.3.37` to `0.3.38`, the newest release with
published CPU wheels. Prebuilt wheels keep installation fast, but they assume
AVX2/FMA/F16C/BMI2 and crash with `Illegal instruction` on older x86-64 CPUs
(such as the 2011 Sandy Bridge host used for acceptance). Those hosts build a
portable wheel with `GGML_NATIVE=OFF`, `GGML_AVX2=OFF`, `GGML_FMA=OFF`,
`GGML_F16C=OFF` and `GGML_BMI2=OFF`; the exact command is in
`requirements-llm.txt`, `docs/en/llm.md` and `docs/fa/llm.md`.

The `small` profile still means Qwen2.5-3B-Instruct by default, but a deployment
may set `LLM_MODEL_PATH` to any local GGUF. On a 3.8 GB RAM host a
Qwen2.5-1.5B-Instruct Q4_K_M file (Apache-2.0) is used with the small profile's
context/thread/token settings. This is an explicit operator override, not a
silent fallback: `/health/` and `manage.py llm_status` report the exact file,
size and reason. Missing runtime or model remains a visible error, and the app
never downloads a model at runtime.

**Rejected:** automatically substituting a smaller model when the configured one
is missing (hides the failure and changes answer quality unexpectedly); shipping
the multi-gigabyte weights in git; requiring a compiler on every install when a
compatible wheel exists.

---

## D-020 — Bilingual documentation, CC0 samples and a socket-level offline guard

**Date:** 2026-11-23 · **Status:** accepted

The offline promise is enforced in two layers: settings force
`HF_HUB_OFFLINE`/`TRANSFORMERS_OFFLINE` and Chroma telemetry off, and
`tests/integration/test_offline_network.py` monkey-patches
`getaddrinfo`/`connect`/`connect_ex` so any non-loopback DNS or TCP attempt fails
the test while `/health/`, `/` and the full evaluation harness run. Loopback and
Unix sockets stay allowed because the app binds to `127.0.0.1`. The guard is a
test-time tripwire, not an OS firewall; operators should still keep a strict
host policy.

Documentation is written in paired `docs/en/` and `docs/fa/` chapters and kept in
the same commit as the code. Demo and evaluation documents are original CC0 text
so they can be redistributed. CI runs lint, Django checks, the migration check,
the offline test suite and the deterministic evaluation gate (also available as
`make eval`).

**Rejected:** relying only on environment variables as the offline guarantee;
downloading docs assets/fonts from a CDN; bundling third-party copyrighted
sample documents.

---

## D-018 — One supervisor for the lifecycle, pinned model manifest and offline bundle

**Date:** 2026-11-23 · **Status:** accepted

`scripts/run.sh` is the single owner of the process tree: it applies migrations,
collects static files, starts gunicorn (`gthread`, one worker, eight threads) and
the ingestion worker, writes a supervisor PID file, and forwards
SIGINT/SIGTERM. `stop.sh` verifies that the PID still belongs to the supervisor,
treats zombies as stopped and escalates TERM→KILL. The UI Exit button only
signals this supervisor; it never kills arbitrary PIDs.

`models.lock` pins every download URL to a commit together with size and SHA-256;
`download_models.sh` verifies after downloading and offers `--verify-only`.
`build_offline_bundle.sh` produces source + wheels + verified models/tessdata +
a generated `install.sh` for air-gapped machines. WhiteNoise serves collected
static assets in production.

**Rejected:** Celery/Redis (forbidden/extra service), one process per component
without a supervisor (orphans on Exit), unverified “latest” model downloads
(reproducibility), and multiple gunicorn workers (llama.cpp contexts and the
generation lock are process-local).

---

## D-019 — Evaluation is a deterministic regression gate; model-quality runs are opt-in

**Date:** 2026-11-23 · **Status:** accepted

Milestone 12 adds a small gold set and a harness that can fail CI, not a public
benchmark. The full suite must stay fast and model-free, so the default run is
deterministic and every model-dependent number is opt-in.

Choices:

1. **The harness is a Django app with no models or migrations
   (`apps/evaluation`).** `datasets.py` validates `tests/eval/gold_set.json` and
   builds an isolated corpus with the normal normalization and indexing path;
   `metrics.py` holds pure Recall@k/MRR/accuracy/threshold helpers;
   `harness.py` runs retrieval, refusal, exam and grounded-pipeline checks;
   `scripts/eval.py` is a thin CLI. The package is importable without weights.
2. **The default run is `hash` + `heuristic` + an oracle LLM.** The oracle only
   repeats gold evidence that it can find in the supplied `[S#]` context and
   returns `NOT_FOUND` otherwise. This measures retrieval, refusal, citation and
   quote verification deterministically. It is explicitly not evidence about
   bge-m3 or a GGUF; `--embedding auto --reranker auto --llm auto` is the
   model-quality mode. Cross-lingual probes marked `requires_dense` are reported
   as skipped rather than silently counted as failures.
3. **Evaluation uses `config.settings.eval`**, which reuses the in-memory SQLite
   and temporary-directory test profile. Runs never touch `data/`, the developer
   database or the real index.
4. **The gold set is original CC0 content.** It covers Persian, Arabic with and
   without harakat, English, mixed text, yeh/kaf and digit variants, ZWNJ,
   cross-lingual retrieval, all four exam formats and unanswerable questions.
   It is a regression gate; it is too small to justify aggressive tuning.
5. **Measured baseline (deterministic backends, 2026-11-23).** Recall@1 92.86%,
   Recall@3/5/10 100%, MRR 0.9524, answerable-sufficient 100%, unanswerable
   refusal 100%, exam accuracy 100%, unmatched exam rejection 100%, answer-term
   accuracy 100%, citation/quote validity 100%, missing-evidence refusal 100%.
6. **Retrieval thresholds stay at `0.35` / `0.30`.** Every answerable probe is at
   least `0.4842` confidence and `0.50` coverage; the closest unanswerable probe
   is `0.3487` confidence and `0.3333` coverage. The sweep finds broad tie
   plateaus (lower confidence still works only because coverage refuses the hard
   negative), so tie-breaking prefers the current defaults instead of loosening a
   knob on the basis of one small set.
7. **Exam fuzzy-match threshold is raised from `0.82` to `0.90`.** The false
   match `exam-fa-mcq-unmatched` scored `0.8727`; every real match scored `1.0`.
   `0.90` separates them with a margin without affecting exact normalized
   matches, and a rejected fuzzy match falls back to grounded document QA rather
   than answering from a near-miss question.
8. **No LLM-as-judge yet.** The deterministic citation/quote gate remains the
   production refusal rule. A semantic second pass would add nondeterminism,
   latency and a second model dependency without a measured faithfulness gain on
   this set; it stays a future experiment once real-weight answer quality can be
   measured.
9. **`--check` is the CI contract.** It fails on regressions in Recall@5,
   answerable sufficiency, unanswerable refusal, exam accuracy, quote validity
   and missing-evidence refusal. Test-only code asserts the same baseline, so a
   change in retrieval, prompts or verification cannot silently lower quality.

**Rejected:** shipping a real-model-only harness (weights are multi-gigabyte and
absent on this host), treating the oracle run as a model-quality claim, using an
external benchmark corpus (licensing, translation and offline reproducibility),
and tuning several knobs at once on a 22-question set.

---


**Date:** 2026-11-23 · **Status:** accepted

Milestone 11 turns the tested application into something a user can install,
start, stop and copy to an air-gapped machine without guessing. The scripts are
the only supported way to run the full stack.

Choices:

1. **`run.sh` is the single owner of the process tree.** It resolves settings
   and paths through the project's own `.env` loader, writes
   `SUPERVISOR_PID_FILE`, starts the web server and the ingestion worker, records
   `web.pid`/`worker.pid`, and traps `INT`/`TERM`/`HUP`. Cleanup walks each
   child's descendants (TERM, then KILL after a grace period), removes the PID
   files and reports the last log lines when a child dies unexpectedly. The M10
   Exit endpoint therefore has exactly one PID to signal and never hunts
   processes itself. A `flock` plus stale-PID detection prevents two
   supervisors; `stop.sh` checks that the PID still looks like `run.sh` before
   signalling and treats zombies as stopped (a zombie still answers `kill -0`).
2. **gunicorn `gthread` with one worker, plus WhiteNoise.** llama.cpp contexts
   and the generation lock are process-local, and the ingestion queue is designed
   for one worker; threads provide request concurrency without duplicating the
   model. More than one gunicorn process is accepted with a warning. WhiteNoise
   serves the collected `staticfiles/` tree from the same process, so there is no
   nginx/CDN dependency and no second service to supervise. `collectstatic` runs
   on each start (skippable) and caching is short by default so a changed asset
   is visible immediately.
3. **Ground truth is a pinned manifest, not a model downloader inside the app.**
   `scripts/models.lock` records kind, destination, byte size, SHA-256 and a
   commit-pinned URL for every GGUF, bge-m3/reranker shard and tessdata file.
   `download_models.sh` downloads to a `.part` file, verifies size and hash, and
   only then renames; valid files are skipped, `--verify-only` never downloads,
   and selection flags make a single-profile install possible. The application
   still never downloads anything.
4. **Official Qwen 7B/14B repositories are split GGUF shards; the loader does
   not support shard sets.** The manifest therefore uses the official 3B
   single-file Q4_K_M and bartowski's single-file Q4_K_M conversions of 7B/14B
   under the canonical project filenames. This keeps one-file profile resolution
   and validation (D-015) intact; shard support is a separate future change.
5. **The offline bundle is a directory plus a generated installer.** On the
   target platform the build copies the source (minus git/venv/data/models), runs
   `pip download` for the base/ML/dev files and `pip wheel` for
   `llama-cpp-python`, verifies and copies `models/` (including tessdata),
   writes `install.sh`, `README-OFFLINE.md` and `SHA256SUMS`, then optionally
   archives everything. `install.sh` calls the idempotent `setup.sh` with
   `--offline-wheels`, so online and offline installs share one code path. The
   target still provides the Tesseract **binary**; only its data is bundled.
6. **`.env.example` defaults to the `prod` profile.** `setup.sh` generates a
   random secret, so a copied `.env` starts safely with `DEBUG=False`; the `dev`
   profile stays available for autoreload work and is selected explicitly. This
   removes the old "dev settings under a production server" trap.
7. **Scripts are tested by running them.** `tests/unit/test_scripts.py` checks
   bash syntax/executable bits/help, manifest pinning, checksum accept/reject,
   dry-run output, and starts a real supervisor with sleep children to prove
   `stop.sh` removes both children and all PID files. Lifecycle helpers are kept
   bash-3.2-compatible (no associative arrays, no `wait -n`), with zombie-aware
   liveness and `sha256sum`/`shasum`/`openssl` fallbacks.

**Rejected:** a second web server or reverse proxy for static files; starting
one process per model; downloading models at application start; checksum-less
"latest" URLs; shard-set support in this milestone; and stopping only the
supervisor PID while leaving gunicorn workers or the queue worker orphaned.

---

## D-017 — Web UI: server-rendered templates, validated settings overlay, POST SSE and a supervisor Exit contract

**Date:** 2026-11-23 · **Status:** accepted

Milestone 10 adds the web interface in `apps/ui`, `templates/` and `static/`.
The guiding constraint is that the UI must stay a thin, auditable shell over the
already-tested ingestion, retrieval, LLM and QA services; accuracy and offline
guarantees win over frontend sophistication.

Choices:

1. **Django templates plus dependency-free vanilla JS; no build step.** There is
   no Node toolchain, bundler, CDN or vendored framework. Pages are rendered on
   the server so the app works without JavaScript, and small modules
   (`common`, `theme`, `documents`, `chat`, `settings`) progressively enhance
   uploads, polling, streaming and dialogs. User-visible text is built with
   `textContent` and embedded data with `json_script`, keeping autoescaping
   intact. `apps/ui/presentation.py` keeps JSON shaping out of the views.
2. **A reviewed fa/en dictionary instead of compiled gettext.** `apps/ui/i18n.py`
   holds the interface strings and the `t` template tag; `context_processors.py`
   exposes `UI_LANG`, `UI_DIR` and the table to templates and JavaScript. The
   language comes from Django's locale cookie via a validated same-origin POST.
   This avoids adding a message-compilation step to an otherwise plain checkout
   (compiled `.mo` files cannot be reviewed or diffed). Adding a language is a
   documented code change, not a translation-file workflow; Arabic UI text is
   deferred until it is reviewed rather than machine-generated.
3. **A narrow, validated runtime overlay instead of editing settings by hand.**
   The settings page can only change an allow-list in
   `config/runtime_preferences.py`: LLM profile/context/threads, retrieval
   top-k/thresholds/weights, QA strictness/direct-mode/source count, OCR
   switches/languages/DPI/PDF-quality and chunk sizing/overlap/headings. Values
   are range/choice/pattern checked, cross-field rules enforced (chunk ordering,
   payload below context), and the overlay is written atomically with mode `0600`
   to `RUNTIME_SETTINGS_FILE`. Middleware applies it before each request and the
   ingestion worker before each job; reset deletes the file and restores the
   captured baseline. Paths, secrets, hosts and offline switches are not
   editable. Invalid input renders the form with per-field errors and writes
   nothing.
4. **Streaming uses POST + `fetch`/`ReadableStream`, not `EventSource`.** The
   question, scope, conversation id, generation id and CSRF token must travel in
   one request; `EventSource` supports neither a body nor custom headers. The SSE
   contract is `open`, `status`, `sources`, `delta`, `reset`, `result`, `error`;
   the final `result` is authoritative and `reset` discards draft text.
5. **One generation per process with an explicit cancellation registry.**
   llama.cpp contexts are not thread-safe, so a second concurrent stream returns
   HTTP 409 `generation_in_progress` instead of corrupting state. The client
   generates a `generation_id`; `POST /api/chat/stop/` cancels the matching token
   and a stopped turn stores no partial answer. The registry is process-local and
   documented as such.
6. **The source panel renders only the verified final result.** Early `sources`
   events stay in the protocol for future progressive UI, but the panel is built
   from the authoritative result so a failed verification can never leave a
   stable-looking citation list under cleared text. Clicking a source fetches the
   stored chunk and highlights the normalized quote span returned by the server;
   an unmatched quote is shown honestly as unverified rather than force-marked.
7. **Theme correctness beats minimal markup.** A single inline `<head>` script
   resolves `localStorage["offline-rag-theme"]` (light/dark/absent = system) and
   sets `data-theme` and `color-scheme` before the stylesheet loads, eliminating
   the flash of the wrong theme. CSS carries explicit token sets for both themes
   plus a `prefers-color-scheme` fallback. Fonts (Vazirmatn, Noto Naskh Arabic)
   are vendored under OFL with local `@font-face` rules; there are no remote URLs.
8. **Exit signals only the supervisor.** `POST /exit/` is POST-only,
   CSRF-protected and restricted to configured loopback addresses. It reads
   `SUPERVISOR_PID_FILE`, rejects its own/stale PIDs, then sends `SIGTERM` after
   `EXIT_SIGNAL_DELAY_SECONDS` so the Stopped response can flush. The UI never
   hunts child processes; `scripts/run.sh` (M11) owns the tree and must stop the
   web server, worker, LLM and grandchildren. When no PID file exists, the UI
   reports a configuration error pointing at `run.sh`.
9. **Verify through request/response tests, not browser automation.**
   `tests/unit/test_ui_views.py` exercises real Django requests, SSE bodies,
   CSRF/loopback rejection, settings persistence and a real supervisor subprocess
   that kills its child. Static contract tests assert the no-flash ordering and
   absence of remote URLs. A headless browser suite is deferred; the lifecycle
   scripts now provide a stable run target, but no browser suite has been added.
   JavaScript remains dependency-free and manually smoke-tested.

**Rejected:** a Node/React/HTMX build pipeline (extra offline artefact and
maintenance for a local single-user app); compiled gettext in the source tree;
unvalidated direct edits of Django settings; `EventSource` (no body/CSRF);
parallel generations in one process; signalling individual child PIDs from the
web request; and rendering citations from an unverified stream.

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
   hallucinate. M12 did not enable it: the deterministic quote/citation gate met
   its baseline and no real-weight answer corpus was available on this host
   (D-019). It remains a future experiment rather than silently simulated.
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
   and a reliable ChatML template. Real-weight quality/throughput benchmarking
   remains pending because no GGUF is installed on this host; `scripts/eval.py
   --llm auto` is the measurement path and no code is tied to the model.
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

**Dependencies:** `llama-cpp-python==0.3.38` is in `requirements-llm.txt` (MIT)
because it requires a C++ build and is not needed for ingestion/retrieval tests.
The version was raised from 0.3.37 on 2026-11-24: 0.3.38 is the oldest/newest
release with a published CPU wheel for the supported Python, and prebuilt wheels
avoid a source build on low-power hosts. Old x86-64 CPUs without
AVX2/FMA/F16C still need a portable source build (`GGML_AVX2=OFF`), documented
in `docs/en/llm.md` and `docs/fa/llm.md`.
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
   id. Three columns (words, stems, 3–5-grams) are written once so weight
   tuning does not require re-ingestion (D-011). M12 did not change the default
   weights. N-grams are a bounded, down-weighted fallback for OCR/spelling
   damage.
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

## D-004 — Model profile choices (defaults confirmed in M8; real-weight benchmark pending)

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
target. The `LLMBackend` interface keeps model choice configurable; the M12
harness provides `scripts/eval.py --embedding auto --reranker auto --llm auto`,
but final selection and benchmark numbers await a host with the downloaded
weights.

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
meaning. Whether stems are weighted in BM25 was not changed by M12; all three
views are stored now so future tuning does not require re-ingestion.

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

