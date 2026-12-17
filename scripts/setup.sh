#!/usr/bin/env bash
# Idempotent local installation: virtualenv, Python dependencies, .env, system
# checks, directories and migrations.  Model files are downloaded separately by
# scripts/download_models.sh because that is the only step needing network.
set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
source "$SCRIPT_DIR/lib/common.sh"

ROOT="$(offline_rag_root)"
cd "$ROOT"

usage() {
    cat <<'EOF'
Usage: scripts/setup.sh [options]

Create (or reuse) .venv, install pinned dependencies, create .env with a random
secret key, check system tools, create directories and migrate the database.
Re-running is safe.

Options:
  --dev                 Also install requirements-dev.txt (pytest, ruff)
  --llm                 Install the llama-cpp-python runtime (needs a C++ toolchain)
  --ml                  Install torch/sentence-transformers for dense retrieval
  --all                 Install everything above
  --no-migrate          Skip `manage.py migrate`
  --no-upgrade-pip      Do not upgrade pip before installing
  --offline-wheels DIR  Install only from a wheel directory (air-gapped install)
  -h, --help            Show this help

System tools are checked, not installed automatically.  Tesseract with
fas/ara/eng traineddata and a C++ toolchain for llama-cpp-python are documented
prerequisites (see docs/en/installation.md).
EOF
}

WITH_DEV=0
WITH_LLM=0
WITH_ML=0
DO_MIGRATE=1
UPGRADE_PIP=1
OFFLINE_WHEELS=""

while [ "$#" -gt 0 ]; do
    case "$1" in
        --dev) WITH_DEV=1 ;;
        --llm) WITH_LLM=1 ;;
        --ml) WITH_ML=1 ;;
        --all) WITH_DEV=1; WITH_LLM=1; WITH_ML=1 ;;
        --no-migrate) DO_MIGRATE=0 ;;
        --no-upgrade-pip) UPGRADE_PIP=0 ;;
        --offline-wheels)
            [ "$#" -ge 2 ] || die "--offline-wheels needs a directory"
            OFFLINE_WHEELS="$2"; shift ;;
        --offline-wheels=*) OFFLINE_WHEELS="${1#*=}" ;;
        -h|--help) usage; exit 0 ;;
        *) die "unknown option: $1 (try --help)" ;;
    esac
    shift
done

pick_python() {
    local candidate
    if [ -n "${PYTHON:-}" ]; then
        printf '%s\n' "$PYTHON"
        return 0
    fi
    for candidate in python3.12 python3.11 python3.10 python3; do
        if have "$candidate" && \
            "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
            printf '%s\n' "$candidate"
            return 0
        fi
    done
    return 1
}

BASE_PYTHON="$(pick_python || true)"
[ -n "$BASE_PYTHON" ] || die "Python 3.10 or newer was not found (set PYTHON=/path/to/python)"

if [ -x "$ROOT/.venv/bin/python" ]; then
    info "Reusing existing virtual environment: $ROOT/.venv"
else
    if [ -d "$ROOT/.venv" ]; then
        die "$ROOT/.venv exists but has no bin/python; remove it and re-run"
    fi
    info "Creating virtual environment with $BASE_PYTHON"
    "$BASE_PYTHON" -m venv "$ROOT/.venv"
fi

PY="$ROOT/.venv/bin/python"
[ -x "$PY" ] || die "virtual environment is incomplete: $PY is missing"
"$PY" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' \
    || die "the virtual environment uses Python older than 3.10"

PIP_FLAGS=()
if [ -n "$OFFLINE_WHEELS" ]; then
    OFFLINE_WHEELS="$(repo_path "$ROOT" "$OFFLINE_WHEELS")"
    [ -d "$OFFLINE_WHEELS" ] || die "wheel directory not found: $OFFLINE_WHEELS"
    info "Installing from local wheels only: $OFFLINE_WHEELS"
    PIP_FLAGS=(--no-index --find-links "$OFFLINE_WHEELS")
    UPGRADE_PIP=0
fi

pip_install() {
    if [ "${#PIP_FLAGS[@]}" -gt 0 ]; then
        "$PY" -m pip install "${PIP_FLAGS[@]}" "$@"
    else
        "$PY" -m pip install "$@"
    fi
}

if [ "$UPGRADE_PIP" -eq 1 ]; then
    "$PY" -m pip install --upgrade pip
fi

info "Installing base requirements"
pip_install -r "$ROOT/requirements.txt"

if [ "$WITH_DEV" -eq 1 ]; then
    info "Installing development requirements"
    pip_install -r "$ROOT/requirements-dev.txt"
fi
if [ "$WITH_LLM" -eq 1 ]; then
    info "Installing llama-cpp-python (prebuilt CPU wheel when available)"
    if [ "${#PIP_FLAGS[@]}" -gt 0 ]; then
        install_llm_runtime "$PY" "$ROOT" "${PIP_FLAGS[@]}" || true
    else
        install_llm_runtime "$PY" "$ROOT" || true
    fi
fi
if [ "$WITH_ML" -eq 1 ]; then
    info "Installing sentence-transformers/torch (large download)"
    pip_install -r "$ROOT/requirements-ml.txt"
fi

if [ ! -f "$ROOT/.env" ]; then
    info "Creating .env from .env.example with a generated secret key"
    cp "$ROOT/.env.example" "$ROOT/.env"
    secret="$("$PY" -c 'import secrets; print(secrets.token_urlsafe(48))')"
    "$PY" - "$ROOT/.env" "$secret" <<'PY'
from pathlib import Path
import sys

path = Path(sys.argv[1])
secret = sys.argv[2]
text = path.read_text(encoding="utf-8")
text = text.replace(
    "DJANGO_SECRET_KEY=replace-with-a-long-random-string",
    "DJANGO_SECRET_KEY=" + secret,
)
path.write_text(text, encoding="utf-8")
PY
    chmod 600 "$ROOT/.env" 2>/dev/null || true
else
    info "Keeping existing .env"
fi

mkdir -p "$ROOT/data" "$ROOT/models" "$ROOT/logs" "$ROOT/staticfiles"

TESSDATA_DIR=""
if [ -d "$ROOT/models/tessdata" ] && [ -n "$(find "$ROOT/models/tessdata" -maxdepth 1 -name '*.traineddata' -print -quit 2>/dev/null)" ]; then
    TESSDATA_DIR="$ROOT/models/tessdata"
    export TESSDATA_PREFIX="$TESSDATA_DIR"
fi

if have tesseract; then
    version="$(tesseract --version 2>&1 | head -n 1)"
    info "Tesseract: $version"
    if [ -n "$TESSDATA_DIR" ]; then
        langs="$(tesseract --list-langs 2>/dev/null | tail -n +2 | tr '\n' ' ')"
        info "Tesseract data: $TESSDATA_DIR"
    else
        langs="$(tesseract --list-langs 2>/dev/null | tail -n +2 | tr '\n' ' ')"
    fi
    missing=""
    for language in fas ara eng; do
        case " $langs " in
            *" $language "*) ;;
            *) missing="$missing $language" ;;
        esac
    done
    if [ -n "$missing" ]; then
        warn "Tesseract lacks:$missing. Run scripts/download_models.sh --tessdata"
        warn "or install the system packages; OCR of those scripts will fail."
    fi
else
    warn "Tesseract was not found. PDFs with a text layer still work; scanned"
    warn "pages and images need Tesseract 5 with fas/ara/eng traineddata."
fi

"$PY" -c 'import django, gunicorn, whitenoise' \
    || die "base imports failed (Django, gunicorn or whitenoise is missing)"

if [ "$DO_MIGRATE" -eq 1 ]; then
    info "Applying database migrations"
    "$PY" "$ROOT/manage.py" migrate --noinput
fi

info "Python: $("$PY" --version 2>&1)"
info "Next: scripts/download_models.sh   (one-time, needs network)"
info "Then: scripts/run.sh"
