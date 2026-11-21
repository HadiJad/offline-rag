# Progress Ledger

**Project:** Offline Multilingual (Persian / Arabic / English) Document-Grounded QA
**Status:** Active development — Milestone 2 (NLP) in progress
**Last updated:** 2026-11-21 (session 1)
**Repository root:** `/home/itman/offline-rag` (fresh repository; the pre-existing
FastAPI prototype at `/home/itman/offline-ai` is intentionally untouched)

## Milestone table

| ID | Milestone | Status | Key files | Verification evidence | Notes |
|---|---|---|---|---|---|
| M1 | Repo skeleton, settings, docs scaffolding, PROGRESS.md | **DONE** | `config/settings/*`, `manage.py`, `apps/*/apps.py`, `templates/base.html`, `static/css/app.css`, `tests/test_m1_smoke.py`, `docs/PROGRESS.md`, `docs/DECISIONS.md` | `.venv/bin/python manage.py check` → no issues; `pytest -q` → 5 passed; `makemigrations --check` → no changes | Python 3.10 venv; Django 5.2.19 |
| M2 | `apps/nlp`: normalization, offsets, language detection, tokenization, variants + tests | **IN_PROGRESS** | `apps/nlp/` | — | Next action below |
| M3 | Document models, upload, dedup/overwrite | TODO | — | — | |
| M4 | Extraction (all formats) + OCR + quality scorer | TODO | — | — | |
| M5 | Chunking + question-aware chunks | TODO | — | — | |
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
are forced at settings import. No models or migrations exist yet beyond Django
contrib apps. The existing `offline-ai` FastAPI prototype was inspected for
context only; no code was copied.

## NEXT ACTION

Implement Milestone 2 in `apps/nlp`: `normalize.py` (display + loose/strict
search forms with offset mapping, ZWNJ handling, Arabic presentation forms,
diacritics, letter/digit/punctuation unification), `language.py` (fa/ar/en/mixed
detection), `tokenize.py` (script-aware words, char n-grams, conservative light
stemming), `variants.py` (query variants), and a comprehensive pytest suite
covering every character class in the master prompt. Then update this ledger,
write bilingual NLP docs, and commit.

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
  configuration and installation overviews; they will be expanded per milestone.
