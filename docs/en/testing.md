# Testing

## Running the suite

```bash
.venv/bin/python -m pytest            # all tests
.venv/bin/python -m pytest tests/unit # fast unit tests
.venv/bin/python -m ruff check .      # lint
```

Tests use `config.settings.test` (in-memory SQLite, temporary data dirs, fast
password hashing). Markers `slow` and `integration` identify tests that need
local models, OCR binaries or generated fixtures.

## Layers

| Layer | Location | Purpose |
|---|---|---|
| Unit | `tests/unit/` | NLP normalization, language detection, chunking, offsets, dedup |
| Integration | `tests/integration/` | Ingest fa/ar/en samples, ask questions, verify citations |
| Evaluation | `tests/eval/` + `scripts/eval.py` | Recall@k, MRR, MCQ/TF accuracy, not-found correctness |

## Current status

Full suite: **507 tests pass** (Python 3.10 venv), lint clean. Coverage includes
every M1–M12 area: normalization/detection/tokenization/variants, documents and
dedup, extraction/OCR, chunking/question grouping, the durable job queue, hybrid
retrieval (FAISS/FTS5/RRF/reranking, scope filters, refusal, context expansion,
index cleanup on delete/replace/re-chunk), the local LLM (profiles, streaming,
cancellation, context accounting, status/health/CLI), grounded QA (prompt
safety, evidence budgets, citation/quote verification, all exam formats,
direct-mode confirmation, conversation rewriting, persistence, streaming and
cancellation), the bilingual UI (SSE, settings overlay, Exit contract), the
lifecycle scripts/manifest and the M12 evaluation harness (gold-set validation,
pure metrics, end-to-end baseline and CLI gates). Details per milestone are in
[`../PROGRESS.md`](../PROGRESS.md).

## Retrieval tests

```bash
.venv/bin/python -m pytest tests/unit/test_retrieval_*.py -q
```

These use the explicit `hash` embedding backend and `heuristic` reranker so the
full hybrid path runs without downloading models. The production local backends
are import-guarded; tests also assert that `auto` never silently selects the
hash backend. Real-model quality is measured by the M12 evaluation harness.

## Evaluation harness (M12)

```bash
.venv/bin/python scripts/eval.py --tune
.venv/bin/python scripts/eval.py --json data/eval-report.json \
    --markdown data/eval-report.md
.venv/bin/python scripts/eval.py --embedding auto --reranker auto --llm auto
.venv/bin/python scripts/eval.py --check   # non-zero on a baseline regression
```

`tests/eval/gold_set.json` is a small, original CC0 corpus and question set
covering Persian, Arabic with and without harakat, English, mixed text, Arabic
yeh/kaf and Persian/ASCII digits, ZWNJ, cross-lingual probes, every exam format
and questions whose answers are absent. The harness builds it in memory with the
normal normalization and indexing path, so it needs no upload, OCR, network or
model weights.

The default run uses `HashingEmbeddingBackend`, `HeuristicReranker` and an oracle
LLM that only repeats gold evidence found in the supplied context. That measures
the retrieval, refusal, citation and quote-verification machinery
deterministically; it is **not** a measure of bge-m3 or GGUF quality.
`requires_dense` cross-lingual probes are reported as skipped under these
backends. `--embedding auto --reranker auto --llm auto` swaps in the real local
models (download them first) and is the number to quote for model-dependent
quality.

Baseline on 2026-11-23 with the deterministic backends (4 documents, 19 chunks):

| Metric | Value |
|---|---|
| Recall@1 | 92.86% |
| Recall@3 / @5 / @10 | 100% / 100% / 100% |
| MRR | 0.9524 |
| Answerable sufficient | 100% (14/14) |
| Unanswerable refusal | 100% (6/6) |
| Exam accuracy | 100% (7 matched questions) |
| Unmatched exam rejection | 100% (2 probes) |
| Answer-term accuracy | 100% |
| Citation / quote-in-source validity | 100% / 100% |
| Missing-evidence refusal | 100% (6 probes) |

`--tune` also prints the refusal and exam-threshold sweeps. The refusal defaults
(`RETRIEVAL_CONFIDENCE_THRESHOLD=0.35`, `RETRIEVAL_MIN_COVERAGE=0.30`) are kept:
all answerable probes score at least `0.4842` confidence and `0.50` coverage,
while the closest unanswerable probe is `0.3487` confidence and `0.3333`
coverage. A set this small produces broad tie plateaus, so the sweep prefers the
current defaults rather than loosening a knob just because another pair also
reaches 100%.

The exam fuzzy-match default was raised from `0.82` to `0.90`: the false-match
probe (`exam-fa-mcq-unmatched`) scored `0.8727`, while every real match scored
`1.0`. Exact normalized matches still bypass the threshold, and a rejected fuzzy
match safely falls back to ordinary grounded QA instead of answering from a
nearby question.

`scripts/eval.py --check` enforces the regression gates used in this table
(Recall@5, sufficient rate, unanswerable refusal, exam accuracy, quote validity
and missing-evidence refusal). The gold set is a regression gate, not a public
benchmark; extend it before trusting small changes near a threshold.

## LLM tests

```bash
.venv/bin/python -m pytest tests/unit/test_llm_*.py -q
```

An injected fake runtime receives the same keyword arguments as the real
`llama_cpp.Llama`, so model path, context, threads, GPU layers, ChatML/plain
prompts, streaming, temperature 0, stop sequences, cancellation, context
overflow, tokenizer accounting and failure wrapping are tested without a model
or the compiled runtime. Profile/URL/GGUF-header, registry cache, `/health/` and
`manage.py llm_status` behaviour are covered too.

## QA tests

```bash
.venv/bin/python -m pytest tests/unit/test_qa_*.py -q
```

A scripted `LLMBackend` and retrieval responses shaped like the production
contract exercise grounded success, refusals, regeneration, Persian/Arabic quote
parity, every exam type, direct-mode confirmation, follow-up rewriting,
persistence, streaming and cancellation without model weights.

## Lifecycle script tests

```bash
.venv/bin/python -m pytest tests/unit/test_scripts.py -q
```

These execute the real scripts: bash syntax and executable bits, `--help`,
manifest format/pinning for every model kind, `download_models.sh --verify-only`
accepting a matching file and rejecting size/checksum corruption, `run.sh
--dry-run`, the bundle dry-run, and a real `run.sh` supervisor with two `sleep`
children that `stop.sh` must terminate while removing `supervisor.pid`,
`web.pid` and `worker.pid`. The suite never downloads a model.

## Offline test

A dedicated socket guard (outbound `connect` raises, loopback allowed) is part of
the M13 hardening pass. At runtime the offline flags in
`config/settings/base.py` and the script/model design already prevent hub,
telemetry and CDN access; the automated guard will make that a regression test.
