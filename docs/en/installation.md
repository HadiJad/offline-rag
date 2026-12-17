# Installation

## Requirements

- Linux or macOS (Windows via WSL2), x86_64 or arm64.
- Python 3.10+ (3.11+ recommended), `python3-venv`.
- Tesseract 5 with `fas`, `ara`, `eng` traineddata.
- A C++ toolchain only when `llama-cpp-python` has to be compiled locally.
- 4 GB RAM minimum for the small LLM profile; 8–16 GB recommended.
- ~10 GB disk for models and indexes (more for the medium/large profiles).

## Online install (recommended)

From a fresh checkout:

```bash
./scripts/setup.sh --dev --llm
# add --ml for local bge-m3 embeddings and reranking (large torch download)
./scripts/download_models.sh
./scripts/run.sh
```

`scripts/install.sh` installs the base requirements plus the
`llama-cpp-python` runtime automatically (preferring the prebuilt CPU wheel
from the llama-cpp-python index), so local GGUF models under `models/llm`
become answer-capable without a compiler on supported platforms. Use
`--offline-wheels DIR` with a matching wheel for air-gapped installs.

`scripts/setup.sh` is idempotent: it creates or reuses `.venv`, installs
`requirements.txt` (Django, gunicorn, WhiteNoise, parsers, FAISS), optionally
`requirements-dev.txt`, `requirements-llm.txt` and `requirements-ml.txt`,
creates `.env` from `.env.example` with a random `DJANGO_SECRET_KEY`, creates
the data/model/log directories, checks Tesseract languages and applies
migrations. It does not install OS packages.

`scripts/download_models.sh` is the only step that needs network access. It
downloads the GGUF profile selected by `LLM_PROFILE`, the `bge-m3` and
`bge-reranker-v2-m3` directories, and Tesseract `fas`/`ara`/`eng`/`osd` data
into `MODELS_DIR`, verifying every pinned SHA-256. Re-running it is safe; use
`--verify-only` to check an existing installation without downloading.

`scripts/run.sh` applies migrations, collects static files, checks the port and
models, starts gunicorn and the ingestion worker, and writes the supervisor PID
used by the Exit button. See [run.md](run.md) for options, logging, cleanup and
troubleshooting.

Without `requirements-ml.txt` (or without the local model directories) the app
runs in an explicit lexical-only retrieval mode. Without
`requirements-llm.txt` or a GGUF file, ingestion/retrieval still work and
`/health/` reports why generation is unavailable. The ML and LLM runtimes are
isolated because they are large/compiled and are not needed for ingestion tests.

### Manual development setup

The equivalent manual flow is useful when debugging the scripts:

```bash
python3.10 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
pip install -r requirements-llm.txt
pip install -r requirements-ml.txt
cp .env.example .env
# For autoreload/runserver, use the dev profile and set a real secret:
#   DJANGO_SETTINGS_MODULE=config.settings.dev
python manage.py migrate
DJANGO_SETTINGS_MODULE=config.settings.dev python manage.py runserver 127.0.0.1:8000
DJANGO_SETTINGS_MODULE=config.settings.dev python manage.py run_worker
```

The Exit button only works when the app is supervised by `scripts/run.sh`,
because that is what writes `SUPERVISOR_PID_FILE`.

## Air-gapped install

Build the bundle on a connected machine with the **same OS, CPU architecture and
Python version** as the target (the llama.cpp wheel is platform-specific):

```bash
./scripts/setup.sh --dev
./scripts/download_models.sh
./scripts/build_offline_bundle.sh
```

The default output is `dist/offline-bundle/` plus
`dist/offline-bundle.tar.gz`, containing:

- `app/` — application source with `models/` inside;
- `wheels/` — every wheel needed for `pip install --no-index`, including a
  locally built `llama-cpp-python` wheel and optionally torch;
- `install.sh` — creates `app/.venv`, installs from `wheels/`, writes `.env`,
  adds bundled `TESSDATA_PREFIX`, migrates and checks system tools;
- `README-OFFLINE.md` and `SHA256SUMS`.

Copy the archive, then:

```bash
sha256sum -c SHA256SUMS          # inside the extracted directory
./install.sh --llm               # add --ml when ML wheels are bundled
app/scripts/run.sh
```

The target still needs the Tesseract **binary** (install it with the OS package
manager); the traineddata is bundled. No network access is used after the bundle
is created. Use `--no-llm`, `--no-ml`, `--skip-models`, `--skip-wheels` or
`--no-archive` to tailor the bundle; `--dry-run` prints the plan.

## First-run order

1. `./scripts/setup.sh ...`
2. `./scripts/download_models.sh`
3. `./scripts/run.sh`
4. Open <http://127.0.0.1:8000/>, upload documents and watch progress.

## Configuration

Copy `.env.example` to `.env` (the setup script does this). See
[configuration.md](configuration.md) for every variable. Keep `.env` out of
version control. `DJANGO_SETTINGS_MODULE=config.settings.prod` is the safe
default; use `config.settings.dev` for autoreload.

## Verify

```bash
.venv/bin/python manage.py check
.venv/bin/python -m pytest -q
curl -s http://127.0.0.1:8000/health/
.venv/bin/python manage.py llm_status
./scripts/download_models.sh --verify-only
```
