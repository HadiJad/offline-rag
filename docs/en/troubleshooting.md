# Troubleshooting

## `Django` is not installed

Activate the project venv and install dev requirements:

```bash
source .venv/bin/activate
pip install -r requirements-dev.txt
```

## Python version error

Django 5.2 supports Python 3.10–3.13. If `python3` is 3.14+, create the venv
with `python3.10 -m venv .venv` (or install Python 3.11/3.12).

## Port 8000 already in use

```bash
APP_PORT=8001 python manage.py runserver 127.0.0.1:8001
```

## Tesseract missing Arabic data

```bash
tesseract --list-langs   # must include fas, ara, eng
```

Install `tesseract-ocr-ara` or run `scripts/download_models.sh --tessdata` to
place `ara.traineddata` in `models/tessdata`; `run.sh` exports that directory as
`TESSDATA_PREFIX`.

## Models not found

Models are intentionally not committed. Run `scripts/download_models.sh` on a
connected machine, or copy a prepared `models/` directory. At runtime the app
never downloads models.

## Production refuses to start

`config.settings.prod` requires `DJANGO_SECRET_KEY` in `.env`:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

## The system says “not found” / “insufficient evidence”

1. Check the scope indicator: `None` means all READY documents, `()` means none.
2. Open the document list and confirm the document status is `ready` and its
   chunk count is non-zero.
3. Inspect the extraction report: a scanned page with failed OCR has little
   searchable text. Install the OCR language data and re-index.
4. Try query variants (with/without harakat, `ي`/`ی`, `ك`/`ک`, Persian digits).
5. `RETRIEVAL_MIN_COVERAGE`/`RETRIEVAL_CONFIDENCE_THRESHOLD` are conservative.
   Do not lower them just to force an answer; measure changes with the M12
   evaluation harness.

## “Could not be verified” / `verification_failed`

This is intentional: the model cited a source that does not exist, quoted text
that is not in the evidence, or cited a source without a verified quote. Inspect
`result.verification.issues` and the stored `QATurn.verification`. For debugging
only, `QA_STRICT_VERIFICATION=0` returns the answer marked `verified=false`;
never ship that setting as the default.

## `context_overflow`

The evidence plus the requested answer does not fit `LLM_CONTEXT_SIZE`. Lower
`QA_MAX_CONTEXT_SOURCES` or `LLM_MAX_TOKENS`, or raise `LLM_CONTEXT_SIZE` if the
machine has RAM. The pipeline never truncates silently.

## `confirmation_required`

No document is selected. Choose documents, or confirm direct-model mode in the
UI. A direct answer is ungrounded, has no citations and must be labelled as such.

## Exam question returns `needs_review`

The stored answer key could not be mapped to an option label or a true/false
value. Fix the key line in the source document (for example `پاسخ: ب` or
`Answer: B`) and re-index. The system refuses instead of guessing.

## Logs

Application logs are written to `logs/app.log` (rotating) and the console.
Raise verbosity with `LOG_LEVEL=DEBUG`.
