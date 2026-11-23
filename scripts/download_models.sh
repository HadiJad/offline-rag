#!/usr/bin/env bash
# One-time, checksum-verified model download.  This is the only project script
# that needs network access; the application itself never downloads anything.
set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
source "$SCRIPT_DIR/lib/common.sh"

ROOT="$(offline_rag_root)"
cd "$ROOT"

usage() {
    cat <<'EOF'
Usage: scripts/download_models.sh [options]

Download the local models listed in scripts/models.lock and verify every file
with its pinned SHA-256.  Safe to re-run: valid files are skipped, missing or
corrupt files are fetched again.

Options:
  --all                 Download every LLM profile plus embedding, reranker and tessdata
  --llm                 Download the configured LLM profile (LLM_PROFILE, default small)
  --profile PROFILE     Download small, medium, large or all
  --embedding           Download BAAI/bge-m3 files into models/bge-m3
  --reranker            Download BAAI/bge-reranker-v2-m3 files
  --tessdata            Download fas/ara/eng/osd traineddata into models/tessdata
  --verify-only         Verify selected files; never download
  --dry-run             Print the plan and current status without changing files
  --force               Re-download files even when their checksum matches
  --manifest FILE       Use an alternate manifest (default scripts/models.lock)
  -h, --help            Show this help

With no selection flag the configured LLM profile, embedding model, reranker
and Tesseract data are selected.  HTTP(S) proxies are honoured by curl/wget.
EOF
}

WANT_ALL=0
WANT_LLM=0
WANT_EMBEDDING=0
WANT_RERANKER=0
WANT_TESSDATA=0
EXPLICIT=0
PROFILE=""
VERIFY_ONLY=0
DRY_RUN=0
FORCE=0
MANIFEST="${MODELS_LOCK:-$ROOT/scripts/models.lock}"

while [ "$#" -gt 0 ]; do
    case "$1" in
        --all) WANT_ALL=1; WANT_LLM=1; WANT_EMBEDDING=1; WANT_RERANKER=1; WANT_TESSDATA=1; EXPLICIT=1 ;;
        --llm) WANT_LLM=1; EXPLICIT=1 ;;
        --profile)
            [ "$#" -ge 2 ] || die "--profile needs a value"
            PROFILE="$2"; WANT_LLM=1; EXPLICIT=1; shift ;;
        --profile=*) PROFILE="${1#*=}"; WANT_LLM=1; EXPLICIT=1 ;;
        --embedding) WANT_EMBEDDING=1; EXPLICIT=1 ;;
        --reranker) WANT_RERANKER=1; EXPLICIT=1 ;;
        --tessdata) WANT_TESSDATA=1; EXPLICIT=1 ;;
        --verify-only) VERIFY_ONLY=1 ;;
        --dry-run) DRY_RUN=1 ;;
        --force) FORCE=1 ;;
        --manifest)
            [ "$#" -ge 2 ] || die "--manifest needs a path"
            MANIFEST="$2"; shift ;;
        --manifest=*) MANIFEST="${1#*=}" ;;
        -h|--help) usage; exit 0 ;;
        *) die "unknown option: $1 (try --help)" ;;
    esac
    shift
done

PYTHON="${PYTHON:-}"
if [ -z "$PYTHON" ]; then
    PYTHON="$(venv_python "$ROOT" || true)"
fi
if [ -z "$PYTHON" ]; then
    PYTHON="$(command -v python3 || true)"
fi
[ -n "$PYTHON" ] || die "Python 3 is required to read .env defaults"

if [ -z "$PROFILE" ]; then
    PROFILE="$(read_env_value "$ROOT" "$PYTHON" LLM_PROFILE small)"
fi
PROFILE="$(printf '%s' "$PROFILE" | tr '[:upper:]' '[:lower:]')"
case "$PROFILE" in
    small|medium|large|all) ;;
    *) die "unknown LLM profile '$PROFILE' (expected small, medium, large or all)" ;;
esac

if [ "$EXPLICIT" -eq 0 ]; then
    WANT_LLM=1
    WANT_EMBEDDING=1
    WANT_RERANKER=1
    WANT_TESSDATA=1
fi

LLM_SMALL=0
LLM_MEDIUM=0
LLM_LARGE=0
case "$PROFILE" in
    small) LLM_SMALL=1 ;;
    medium) LLM_MEDIUM=1 ;;
    large) LLM_LARGE=1 ;;
    all) LLM_SMALL=1; LLM_MEDIUM=1; LLM_LARGE=1 ;;
esac
if [ "$WANT_ALL" -eq 1 ]; then
    LLM_SMALL=1
    LLM_MEDIUM=1
    LLM_LARGE=1
fi

MODELS_SETTING="$(read_env_value "$ROOT" "$PYTHON" MODELS_DIR "$ROOT/models")"
MODELS_DIR="$(repo_path "$ROOT" "$MODELS_SETTING")"

MANIFEST="$(repo_path "$ROOT" "$MANIFEST")"
[ -f "$MANIFEST" ] || die "manifest not found: $MANIFEST"

want_kind() {
    case "$1" in
        llm-small) [ "$WANT_LLM" -eq 1 ] && [ "$LLM_SMALL" -eq 1 ] ;;
        llm-medium) [ "$WANT_LLM" -eq 1 ] && [ "$LLM_MEDIUM" -eq 1 ] ;;
        llm-large) [ "$WANT_LLM" -eq 1 ] && [ "$LLM_LARGE" -eq 1 ] ;;
        embedding) [ "$WANT_EMBEDDING" -eq 1 ] ;;
        reranker) [ "$WANT_RERANKER" -eq 1 ] ;;
        tessdata) [ "$WANT_TESSDATA" -eq 1 ] ;;
        *) return 1 ;;
    esac
}

download_file() {
    local url="$1" target="$2"
    if have curl; then
        curl -fL --retry 3 --retry-delay 2 --connect-timeout 30 \
            ${CURL_PROGRESS:---progress-bar} --output "$target" "$url"
    elif have wget; then
        wget --tries=3 --timeout=30 -O "$target" "$url"
    else
        die "curl or wget is required for downloads"
    fi
}

[ -f "$MANIFEST" ] || die "manifest not found: $MANIFEST"
if [ ! -t 2 ]; then
    CURL_PROGRESS="--silent --show-error"
else
    CURL_PROGRESS="--progress-bar"
fi

info "Manifest: $MANIFEST"
info "Models:   $MODELS_DIR"
if [ "$VERIFY_ONLY" -eq 1 ]; then
    info "Mode:     verify only"
elif [ "$DRY_RUN" -eq 1 ]; then
    info "Mode:     dry run"
fi

selected=0
valid=0
downloaded=0
failures=0
current_part=""

cleanup_part() {
    if [ -n "$current_part" ]; then
        rm -f "$current_part"
    fi
    return 0
}
trap cleanup_part EXIT

while IFS='|' read -r kind dest size sha url || [ -n "${kind:-}" ]; do
    case "$kind" in
        ""|\#*) continue ;;
    esac
    [ -n "${dest:-}" ] && [ -n "${size:-}" ] && [ -n "${sha:-}" ] && [ -n "${url:-}" ] \
        || die "malformed manifest line for kind '$kind'"
    case "$dest" in
        /*|*..*) die "unsafe destination in manifest: $dest" ;;
    esac
    case "$size" in
        *[!0-9]*) die "non-numeric size in manifest: $size" ;;
    esac
    case "$sha" in
        *[!0-9a-fA-F]*|"") die "invalid sha256 in manifest: $sha" ;;
    esac
    [ "${#sha}" -eq 64 ] || die "sha256 must be 64 hex characters: $sha"
    case "$url" in
        https://*) ;;
        *) die "manifest URLs must use HTTPS: $url" ;;
    esac

    want_kind "$kind" || continue
    selected=$((selected + 1))
    target="$MODELS_DIR/$dest"
    label="$kind: $dest"

    if [ -f "$target" ] && [ "$FORCE" -eq 0 ]; then
        actual_size="$(file_size "$target")"
        if [ "$actual_size" = "$size" ]; then
            actual_sha="$(sha256_file "$target")"
            if [ "$actual_sha" = "$sha" ]; then
                valid=$((valid + 1))
                info "ok       $label ($(human_bytes "$size"))"
                continue
            fi
            warn "checksum mismatch: $target"
        else
            warn "size mismatch: $target ($actual_size != $size bytes)"
        fi
        if [ "$VERIFY_ONLY" -eq 1 ]; then
            failures=$((failures + 1))
            error "FAILED   $label"
            continue
        fi
        [ "$DRY_RUN" -eq 1 ] || warn "re-downloading $label"
    elif [ ! -f "$target" ]; then
        if [ "$VERIFY_ONLY" -eq 1 ]; then
            failures=$((failures + 1))
            error "MISSING  $label"
            continue
        fi
    fi

    if [ "$DRY_RUN" -eq 1 ]; then
        if [ -f "$target" ]; then
            info "replace  $label ($(human_bytes "$size"))"
        else
            info "download $label ($(human_bytes "$size"))"
        fi
        continue
    fi

    mkdir -p "$(dirname "$target")"
    current_part="$target.part.$$"
    info "fetch    $label ($(human_bytes "$size"))"
    if ! download_file "$url" "$current_part"; then
        rm -f "$current_part"
        current_part=""
        failures=$((failures + 1))
        error "download failed: $label"
        continue
    fi
    actual_size="$(file_size "$current_part")"
    actual_sha="$(sha256_file "$current_part")"
    if [ "$actual_size" != "$size" ] || [ "$actual_sha" != "$sha" ]; then
        rm -f "$current_part"
        current_part=""
        failures=$((failures + 1))
        error "verification failed: $label (size $actual_size, sha256 $actual_sha)"
        continue
    fi
    mv -f "$current_part" "$target"
    current_part=""
    downloaded=$((downloaded + 1))
    info "saved    $label"
done < "$MANIFEST"

if [ "$selected" -eq 0 ]; then
    die "no manifest rows matched the requested selection"
fi

if [ "$VERIFY_ONLY" -eq 1 ] || [ "$DRY_RUN" -eq 1 ]; then
    info "Summary: $valid valid, $failures missing/corrupt, $selected selected"
else
    info "Summary: $valid already valid, $downloaded downloaded, $failures failed, $selected selected"
fi

if [ "$WANT_TESSDATA" -eq 1 ] && [ "$failures" -eq 0 ] && [ -d "$MODELS_DIR/tessdata" ]; then
    info "Tesseract data: $MODELS_DIR/tessdata (scripts/run.sh exports TESSDATA_PREFIX)"
fi

[ "$failures" -eq 0 ] || exit 1
info "All selected model files are present and verified."
