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

Milestone 1: 5 smoke tests pass. Milestone 2 adds an extensive NLP suite
covering every character/diacritic/ZWNJ/digit case in the specification.
Milestone 3 adds model, content-sniffing, dedup, replace and orphan tests.
Full suite: **209 tests pass**, lint clean.

## Offline test

A dedicated test installs a socket guard (`socket.socket.connect` raising for
non-loopback addresses) and exercises the app. It is added with the full
runtime stack in Milestone 13; loopback connections (LLM subprocess) remain
allowed.
