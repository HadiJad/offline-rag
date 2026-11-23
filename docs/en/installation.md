# Installation

## Requirements

- Linux or macOS (Windows via WSL2), x86_64 or arm64.
- Python 3.10+ (3.11+ recommended), `python3-venv`.
- Tesseract 5 with `fas`, `ara`, `eng` traineddata.
- 4 GB RAM minimum for the small LLM profile; 8–16 GB recommended.
- ~10 GB disk for models and indexes.

## Development install (internet available)

```bash
git clone <repo> offline-rag
cd offline-rag
python3.10 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
# Optional but recommended for dense retrieval/reranking (large download: torch):
pip install -r requirements-ml.txt
cp .env.example .env
python manage.py migrate
python manage.py runserver 127.0.0.1:8000
```

Without `requirements-ml.txt` (or without the local model directories) the app
runs in an explicit lexical-only retrieval mode. The complete `scripts/setup.sh`
and `scripts/download_models.sh` arrive in Milestone 11; until then the Django
app, ingestion and lexical retrieval are runnable. `requirements.txt` includes
`faiss-cpu`; the ML runtime is isolated in `requirements-ml.txt` because it is
large and optional.

## Air-gapped install

On a connected machine with the same OS/architecture:

```bash
./scripts/download_models.sh
./scripts/build_offline_bundle.sh
```

Copy `offline_bundle/` to the target, then:

```bash
tar -xzf offline_bundle.tar.gz
cd offline-rag
./scripts/setup.sh --offline
```

The bundle contains pinned wheels, model directories, tessdata and vendored
fonts. No network access is used after the bundle is created.

## Configuration

Copy `.env.example` to `.env`. See [configuration.md](configuration.md) for every
variable. Keep `.env` out of version control.

## Verify

```bash
python manage.py check
python -m pytest
curl -s http://127.0.0.1:8000/health/
```
