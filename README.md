# Offline Document QA (Persian / Arabic / English)

A production-oriented, **fully offline** document-grounded question-answering
system built with Django. Upload PDF, DOCX, PPTX, XLSX, CSV, HTML, Markdown,
TXT and image files; the system extracts text (including OCR), normalizes
Persian/Arabic/English text, chunks and indexes it, and answers questions with
citations to the original passages.

> **Status:** Milestones 1–12 complete (skeleton through grounded QA, verification,
> exam handling, the bilingual web UI, lifecycle/offline-delivery scripts, and the
> evaluation/tuning harness). See [`docs/PROGRESS.md`](docs/PROGRESS.md) for the
> live ledger.

## Principles

- **Accuracy first.** Answers are grounded in retrieved evidence, with quotes
  and citations; unsupported questions return “not found”.
- **100% offline at runtime.** No cloud APIs, no telemetry, no CDN assets.
- **Local models.** `llama-cpp-python` + GGUF LLM, local `bge-m3` embeddings
  and `bge-reranker-v2-m3`, Tesseract OCR.
- **Persian/Arabic aware.** Diacritics, ZWNJ, Arabic/Persian letter variants and
  digit variants are normalized for search while original text is preserved.

## Quick start (online)

```bash
./scripts/setup.sh --dev --llm   # add --ml for dense retrieval/reranking
./scripts/download_models.sh     # one-time, checksum-verified
./scripts/run.sh                 # gunicorn + ingestion worker
```

Open <http://127.0.0.1:8000/>. Stop with the Exit button, `Ctrl+C`, or
`./scripts/stop.sh`. `make help` lists the same steps as Make targets.

Uploads show live progress only while the ingestion worker is running; `run.sh`
starts it. Without model files the app still ingests and retrieves lexically and
`/health/` explains what is missing. See [installation](docs/en/installation.md),
[run and stop](docs/en/run.md) and the [air-gapped bundle](docs/en/installation.md#air-gapped-install)
instructions.

### Manual development setup

```bash
python3.10 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
pip install -r requirements-llm.txt   # local GGUF generation
pip install -r requirements-ml.txt    # optional dense retrieval/reranking
cp .env.example .env
DJANGO_SETTINGS_MODULE=config.settings.dev python manage.py migrate
DJANGO_SETTINGS_MODULE=config.settings.dev python manage.py runserver 127.0.0.1:8000
DJANGO_SETTINGS_MODULE=config.settings.dev python manage.py run_worker  # second terminal
python manage.py llm_status           # verify a local model, if installed
```

The Exit button requires the supervisor PID written by `scripts/run.sh`.

## Documentation

- English: [`docs/en/`](docs/en/)
- فارسی: [`docs/fa/`](docs/fa/)
- Decisions: [`docs/DECISIONS.md`](docs/DECISIONS.md)
- Progress ledger: [`docs/PROGRESS.md`](docs/PROGRESS.md)

## License

MIT. Model and font licenses are listed in
[`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md).
