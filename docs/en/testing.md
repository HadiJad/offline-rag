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

Full suite: **432 tests pass** (Python 3.10 venv), lint clean. Coverage now
includes every M1–M9 area: normalization/detection/tokenization/variants,
documents and dedup, extraction/OCR, chunking/question grouping, the durable job
queue, hybrid retrieval (FAISS/FTS5/RRF/reranking, scope filters, refusal,
context expansion, index cleanup on delete/replace/re-chunk), the local LLM
(profiles, streaming, cancellation, context accounting, status/health/CLI) and
grounded QA (prompt safety, evidence budgets, citation/quote verification, all
exam formats, direct-mode confirmation, conversation rewriting, persistence,
streaming and cancellation). Details per milestone are in
[`../PROGRESS.md`](../PROGRESS.md).

## Retrieval tests

```bash
.venv/bin/python -m pytest tests/unit/test_retrieval_*.py -q
```

These use the explicit `hash` embedding backend and `heuristic` reranker so the
full hybrid path runs without downloading models. The production local backends
are import-guarded; tests also assert that `auto` never silently selects the
hash backend. Real-model quality is measured by the M12 evaluation harness.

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

## Offline test

A dedicated test installs a socket guard (`socket.socket.connect` raising for
non-loopback addresses) and exercises the app. It is added with the full
runtime stack in Milestone 13; loopback connections (LLM subprocess) remain
allowed.
