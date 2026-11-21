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

Install `tesseract-ocr-ara` or download `ara.traineddata` from
`tessdata_best` into the system tessdata directory. Full setup script: M11.

## Models not found

Models are intentionally not committed. Run `scripts/download_models.sh` on a
connected machine (M11), or copy a prepared `models/` directory. At runtime the
app never downloads models.

## Production refuses to start

`config.settings.prod` requires `DJANGO_SECRET_KEY` in `.env`:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

## Logs

Application logs are written to `logs/app.log` (rotating) and the console.
Raise verbosity with `LOG_LEVEL=DEBUG`.
