#!/usr/bin/env bash
# Remove the application, its virtual environment, data, logs and systemd unit.
set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
source "$SCRIPT_DIR/lib/common.sh"
# shellcheck source=lib/service.sh
source "$SCRIPT_DIR/lib/service.sh"

ROOT="$(offline_rag_root)"
cd "$ROOT"

usage() {
    cat <<'EOF'
Usage: scripts/uninstall.sh [options]

Stop the running application, remove the systemd auto-start service (both the
system and per-user unit), then delete the project directory and all local data.
The command is destructive and asks for confirmation unless --yes is supplied.

Options:
  --yes                 Do not prompt for confirmation
  --keep-data           Keep the data/ directory (database, uploads, indexes)
  --keep-models         Keep the models/ directory (large GGUF/model files)
  --keep-venv           Keep the .venv directory
  --keep-service        Do not remove the systemd unit
  --service-name NAME   systemd unit base name (default offline-rag)
  -h, --help            Show this help

Environment:
  OFFLINE_RAG_ASSUME_YES=1  Same as --yes (for automation)
EOF
}

ASSUME_YES=0
KEEP_DATA=0
KEEP_MODELS=0
KEEP_VENV=0
KEEP_SERVICE=0
SERVICE_NAME_ARG=""

while [ "$#" -gt 0 ]; do
    case "$1" in
        --yes|-y) ASSUME_YES=1 ;;
        --keep-data) KEEP_DATA=1 ;;
        --keep-models) KEEP_MODELS=1 ;;
        --keep-venv) KEEP_VENV=1 ;;
        --keep-service) KEEP_SERVICE=1 ;;
        --service-name)
            [ "$#" -ge 2 ] || die "--service-name needs a value"
            SERVICE_NAME_ARG="$2"; shift ;;
        --service-name=*) SERVICE_NAME_ARG="${1#*=}" ;;
        -h|--help) usage; exit 0 ;;
        *) die "unknown option: $1 (try --help)" ;;
    esac
    shift
done

[ -n "$SERVICE_NAME_ARG" ] && SERVICE_NAME="$SERVICE_NAME_ARG"
OFFLINE_RAG_SERVICE_NAME="$SERVICE_NAME"
export OFFLINE_RAG_SERVICE_NAME
[ "${OFFLINE_RAG_ASSUME_YES:-0}" = "1" ] && ASSUME_YES=1

info "Project directory: $ROOT"
if [ "$ASSUME_YES" -ne 1 ]; then
    printf 'This will delete the application and its local data. Continue? [y/N] '
    read -r answer || answer=""
    case "$answer" in
        y|Y|yes|YES) ;;
        *) info "Cancelled."; exit 0 ;;
    esac
fi

# 1. Stop any running instance (service and/or local supervisor).
if [ "$KEEP_SERVICE" -eq 0 ]; then
    remove_systemd_service || warn "Could not fully remove the systemd service"
else
    info "Keeping systemd service (--keep-service)"
fi
if [ -x "$ROOT/scripts/stop.sh" ]; then
    "$ROOT/scripts/stop.sh" --local --timeout 20 >/dev/null 2>&1 || true
fi
if [ -f "$ROOT/data/run/supervisor.pid" ]; then
    pid="$(tr -d '[:space:]' < "$ROOT/data/run/supervisor.pid" 2>/dev/null || true)"
    if [ -n "$pid" ] && pid_alive "$pid"; then
        stop_pid_tree "$pid" 10 >/dev/null 2>&1 || true
    fi
    rm -f "$ROOT/data/run/supervisor.pid" "$ROOT/data/run/web.pid" "$ROOT/data/run/worker.pid"
fi

# 2. Remove parts of the project while keeping the script alive.
cd /
if [ "$KEEP_VENV" -eq 0 ]; then
    rm -rf "$ROOT/.venv"
fi
rm -rf "$ROOT/staticfiles" "$ROOT/.pytest_cache" "$ROOT/.ruff_cache"
if [ "$KEEP_DATA" -eq 0 ]; then
    rm -rf "$ROOT/data" "$ROOT/logs"
else
    info "Keeping data directory: $ROOT/data"
    rm -rf "$ROOT/logs"
fi
if [ "$KEEP_MODELS" -eq 0 ]; then
    rm -rf "$ROOT/models"
else
    info "Keeping models directory: $ROOT/models"
fi

# Remove remaining project files (the script itself is already loaded in memory).
find "$ROOT" -mindepth 1 -maxdepth 1 \
    ! -name data ! -name models \
    -exec rm -rf {} + 2>/dev/null || true
if [ "$KEEP_DATA" -eq 0 ] && [ -d "$ROOT/data" ]; then rm -rf "$ROOT/data"; fi
if [ "$KEEP_MODELS" -eq 0 ] && [ -d "$ROOT/models" ]; then rm -rf "$ROOT/models"; fi
rmdir "$ROOT" 2>/dev/null || true

info "Uninstall complete."
