#!/usr/bin/env bash
# Build a portable, air-gapped bundle: application source + wheels + verified
# models + Tesseract data + an offline installer.  Needs network once (unless
# the wheel cache and models already exist).
set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
source "$SCRIPT_DIR/lib/common.sh"

ROOT="$(offline_rag_root)"
cd "$ROOT"

usage() {
    cat <<'EOF'
Usage: scripts/build_offline_bundle.sh [options]

Create dist/offline-bundle containing:
  app/            source tree with models/ inside
  wheels/         every Python wheel needed for --no-index installation
  install.sh      offline installer (venv + pip --no-index + migrate)
  README-OFFLINE.md
  SHA256SUMS      checksums for every bundled file
and dist/offline-bundle.tar.gz unless --no-archive is used.

Options:
  --output DIR          Bundle directory (default dist/offline-bundle)
  --skip-wheels         Do not download/build wheels
  --skip-models         Do not copy or verify models
  --skip-app            Do not copy the application source
  --no-llm              Do not build the llama-cpp-python wheel
  --no-ml               Do not download torch/sentence-transformers wheels
  --with-dev            Include pytest/ruff wheels
  --no-verify-models    Copy models without verifying the manifest
  --no-archive          Keep only the directory, do not create the .tar.gz
  --force               Replace an existing bundle directory/archive
  --dry-run             Print the plan without writing anything
  -h, --help            Show this help

Run this on the target platform (same OS/CPU/Python version) so the llama.cpp
wheel is usable.  Set CMAKE_ARGS/LLM_CUDA to build a CUDA wheel and
PIP_EXTRA_INDEX_URL for a CPU-only torch index.
EOF
}

OUTPUT="dist/offline-bundle"
SKIP_WHEELS=0
SKIP_MODELS=0
SKIP_APP=0
WITH_LLM=1
WITH_ML=1
WITH_DEV=0
VERIFY_MODELS=1
MAKE_ARCHIVE=1
FORCE=0
DRY_RUN=0

while [ "$#" -gt 0 ]; do
    case "$1" in
        --output) [ "$#" -ge 2 ] || die "--output needs a path"; OUTPUT="$2"; shift ;;
        --output=*) OUTPUT="${1#*=}" ;;
        --skip-wheels) SKIP_WHEELS=1 ;;
        --skip-models) SKIP_MODELS=1 ;;
        --skip-app) SKIP_APP=1 ;;
        --no-llm) WITH_LLM=0 ;;
        --no-ml) WITH_ML=0 ;;
        --with-dev) WITH_DEV=1 ;;
        --no-verify-models) VERIFY_MODELS=0 ;;
        --no-archive) MAKE_ARCHIVE=0 ;;
        --force) FORCE=1 ;;
        --dry-run) DRY_RUN=1 ;;
        -h|--help) usage; exit 0 ;;
        *) die "unknown option: $1 (try --help)" ;;
    esac
    shift
done

PY="$(require_venv "$ROOT")"
"$PY" -c 'import django' >/dev/null 2>&1 || die "Django is not installed in .venv; run scripts/setup.sh --dev first"

settings_exports="$(load_runtime_settings "$ROOT" "$PY")" \
    || die "could not load Django settings; check .env"
eval "$settings_exports"
MODELS_DIR="$(repo_path "$ROOT" "$RUNTIME_MODELS_DIR")"

OUTPUT="$(repo_path "$ROOT" "$OUTPUT")"
ARCHIVE="$OUTPUT.tar.gz"

if [ "$SKIP_MODELS" -eq 0 ]; then
    [ -d "$MODELS_DIR" ] || die "models directory not found: $MODELS_DIR (run scripts/download_models.sh)"
    if [ -z "$(find "$MODELS_DIR" -mindepth 1 -maxdepth 1 -print -quit 2>/dev/null)" ]; then
        die "models directory is empty: $MODELS_DIR (run scripts/download_models.sh)"
    fi
fi

if [ "$DRY_RUN" -eq 1 ]; then
    info "Dry run; nothing will be written."
    info "Bundle:  $OUTPUT"
    info "Models:  $MODELS_DIR"
    info "App:     $([ "$SKIP_APP" -eq 1 ] && echo skip || echo copy)"
    info "Wheels:  $([ "$SKIP_WHEELS" -eq 1 ] && echo skip || echo base$( [ "$WITH_LLM" -eq 1 ] && echo ', llama.cpp' )$( [ "$WITH_ML" -eq 1 ] && echo ', ML' )$( [ "$WITH_DEV" -eq 1 ] && echo ', dev' ))"
    info "Models:  $([ "$SKIP_MODELS" -eq 1 ] && echo skip || echo 'verify + copy')"
    info "Archive: $([ "$MAKE_ARCHIVE" -eq 1 ] && echo "$ARCHIVE" || echo none)"
    exit 0
fi

if [ -e "$OUTPUT" ]; then
    if [ "$FORCE" -eq 0 ]; then
        die "$OUTPUT already exists; use --force to replace it"
    fi
    info "Removing existing $OUTPUT"
    rm -rf "$OUTPUT"
fi
if [ "$MAKE_ARCHIVE" -eq 1 ] && [ -e "$ARCHIVE" ] && [ "$FORCE" -eq 0 ]; then
    die "$ARCHIVE already exists; use --force to replace it"
fi

mkdir -p "$OUTPUT"
if [ "$SKIP_APP" -eq 0 ]; then
    info "Copying application source"
    mkdir -p "$OUTPUT/app"
    tar -C "$ROOT" \
        --exclude='./.git' \
        --exclude='./.venv' \
        --exclude='./data' \
        --exclude='./logs' \
        --exclude='./models' \
        --exclude='./staticfiles' \
        --exclude='./dist' \
        --exclude='./.env' \
        --exclude='__pycache__' \
        --exclude='*.pyc' \
        --exclude='.pytest_cache' \
        --exclude='.ruff_cache' \
        -cf - . | tar -C "$OUTPUT/app" -xf -
fi

if [ "$SKIP_WHEELS" -eq 0 ]; then
    mkdir -p "$OUTPUT/wheels"
    info "Downloading base wheels"
    "$PY" -m pip download --dest "$OUTPUT/wheels" -r "$ROOT/requirements.txt"
    if [ "$WITH_DEV" -eq 1 ]; then
        info "Downloading development wheels"
        "$PY" -m pip download --dest "$OUTPUT/wheels" -r "$ROOT/requirements-dev.txt"
    fi
    if [ "$WITH_LLM" -eq 1 ]; then
        info "Building llama-cpp-python wheel (this can take several minutes)"
        info "Set CMAKE_ARGS/LLM_CUDA before running for a GPU build"
        "$PY" -m pip wheel --wheel-dir "$OUTPUT/wheels" -r "$ROOT/requirements-llm.txt"
    fi
    if [ "$WITH_ML" -eq 1 ]; then
        info "Downloading ML wheels (torch is large)"
        info "Tip: PIP_EXTRA_INDEX_URL=https://download.pytorch.org/whl/cpu for CPU wheels"
        "$PY" -m pip download --dest "$OUTPUT/wheels" -r "$ROOT/requirements-ml.txt"
    fi
fi

if [ "$SKIP_MODELS" -eq 0 ]; then
    if [ "$VERIFY_MODELS" -eq 1 ]; then
        info "Verifying model manifest before copying"
        profile="$(read_env_value "$ROOT" "$PY" LLM_PROFILE small)"
        "$ROOT/scripts/download_models.sh" --verify-only --profile "$profile" \
            --embedding --reranker --tessdata
    fi
    info "Copying models"
    mkdir -p "$OUTPUT/app/models"
    cp -R "$MODELS_DIR/." "$OUTPUT/app/models/"
fi

if [ "$SKIP_APP" -eq 0 ] && [ -f "$OUTPUT/app/.env.example" ]; then
    cat > "$OUTPUT/install.sh" <<'INSTALL_EOF'
#!/usr/bin/env bash
# Offline installer for the bundled application.  Uses only wheels supplied in
# ../wheels (relative to this file) and bundled models/Tesseract data.
set -Eeuo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP="$HERE/app"
WHEELS="$HERE/wheels"
[ -d "$APP" ] || { echo "missing app/ directory" >&2; exit 1; }
[ -d "$WHEELS" ] || { echo "missing wheels/ directory" >&2; exit 1; }

EXTRA=()
for flag in "$@"; do
    case "$flag" in
        --llm) EXTRA+=(--llm) ;;
        --ml) EXTRA+=(--ml) ;;
        --dev) EXTRA+=(--dev) ;;
        -h|--help)
            echo "Usage: ./install.sh [--llm] [--ml] [--dev]"
            echo "  --llm  install llama-cpp-python from the bundled wheel"
            echo "  --ml   install torch/sentence-transformers from the bundled wheels"
            exit 0 ;;
        *) echo "unknown option: $flag" >&2; exit 2 ;;
    esac
done

if [ "${#EXTRA[@]}" -eq 0 ]; then
    if find "$WHEELS" -maxdepth 1 -name 'llama_cpp_python*.whl' -print -quit | grep -q .; then
        EXTRA+=(--llm)
    fi
    if find "$WHEELS" -maxdepth 1 -name 'sentence_transformers*.whl' -print -quit | grep -q .; then
        EXTRA+=(--ml)
    fi
fi

cd "$APP"
# setup.sh is idempotent and handles venv, .env, directories and migrations.
if [ "${#EXTRA[@]}" -gt 0 ]; then
    "$APP/scripts/setup.sh" --offline-wheels "$WHEELS" "${EXTRA[@]}"
else
    "$APP/scripts/setup.sh" --offline-wheels "$WHEELS"
fi

if [ -d "$APP/models/tessdata" ] && ! grep -q '^TESSDATA_PREFIX=' "$APP/.env"; then
    printf '\n# Bundled Tesseract data\nTESSDATA_PREFIX=./models/tessdata\n' >> "$APP/.env"
fi

cat <<MSG

Offline installation complete.
  Start:  $APP/scripts/run.sh
  Stop:   $APP/scripts/stop.sh
  UI:     http://127.0.0.1:8000/
MSG
INSTALL_EOF
    chmod +x "$OUTPUT/install.sh"
else
    warn "No app/.env.example in bundle; skipped install.sh generation"
fi

cat > "$OUTPUT/README-OFFLINE.md" <<'BUNDLE_EOF'
# Offline bundle

This directory contains everything needed to install the document QA app on an
air-gapped machine with the same OS/CPU/Python version used to build it.

## Contents

- `app/` — the complete source tree, with `models/` inside it.
- `wheels/` — Python distributions for `pip install --no-index`.
- `install.sh` — creates `app/.venv`, installs from `wheels/`, writes `.env`,
  applies migrations and checks system tools.
- `SHA256SUMS` — verify with `sha256sum -c SHA256SUMS` (or `shasum -a 256 -c`).

## Prerequisites on the target machine

1. Python 3.10 or newer (`python3 --version`).
2. Tesseract 5 (`tesseract --version`) with the bundled `app/models/tessdata`
   directory used through `TESSDATA_PREFIX` (the installer adds it to `.env`).
   The OCR binary still has to be installed by the OS package manager; model
   data is bundled.
3. A C++ toolchain is only needed if `llama-cpp-python` was supplied as a source
   build rather than a wheel.  Building the bundle on the target platform
   avoids this.

## Install and run

```bash
sha256sum -c SHA256SUMS
./install.sh [--llm] [--ml]
app/scripts/run.sh
```

Open <http://127.0.0.1:8000/>.  `--llm` installs the bundled llama.cpp wheel and
`--ml` installs torch/sentence-transformers for dense retrieval.  Stop with the
Exit button, Ctrl+C, or `app/scripts/stop.sh`.

The application makes no network calls at runtime.  Model files are pinned and
verified by `app/scripts/models.lock`; re-run
`app/scripts/download_models.sh --verify-only` after copying the bundle.
BUNDLE_EOF

info "Writing SHA256SUMS (large model files take a while)"
(
    cd "$OUTPUT"
    : > SHA256SUMS
    find . -type f ! -name SHA256SUMS -print | LC_ALL=C sort | while IFS= read -r file; do
        printf '%s  %s\n' "$(sha256_file "$file")" "${file#./}" >> SHA256SUMS
    done
)

if [ "$MAKE_ARCHIVE" -eq 1 ]; then
    info "Creating $ARCHIVE"
    rm -f "$ARCHIVE"
    tar -czf "$ARCHIVE" -C "$(dirname "$OUTPUT")" "$(basename "$OUTPUT")"
fi

info "Bundle ready: $OUTPUT ($(du -sh "$OUTPUT" 2>/dev/null | awk '{print $1}'))"
[ "$MAKE_ARCHIVE" -eq 1 ] && info "Archive: $ARCHIVE ($(du -h "$ARCHIVE" 2>/dev/null | awk '{print $1}'))"
info "Copy the whole directory (or archive) to the air-gapped machine and run ./install.sh"
