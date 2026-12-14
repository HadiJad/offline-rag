#!/usr/bin/env bash
# Update an existing checkout: pull (when a git remote exists), reinstall
# dependencies, migrate, collect static files and restart the service.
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
Usage: scripts/update.sh [options]

Update the application in place.  Data (.env, data/, models/, logs/) is kept.

Options:
  --no-pull             Do not run git fetch/pull
  --branch NAME         Git branch to pull (default: current branch)
  --rebuild-venv        Recreate .venv instead of reusing it
  --offline-wheels DIR  Install requirements from a local wheel directory
  --no-service          Do not touch the systemd service
  -h, --help            Show this help
EOF
}

DO_PULL=1
BRANCH=""
REBUILD_VENV=0
OFFLINE_WHEELS=""
SERVICE_MODE="keep"

while [ "$#" -gt 0 ]; do
    case "$1" in
        --no-pull) DO_PULL=0 ;;
        --branch) [ "$#" -ge 2 ] || die "--branch needs a value"; BRANCH="$2"; shift ;;
        --branch=*) BRANCH="${1#*=}" ;;
        --rebuild-venv) REBUILD_VENV=1 ;;
        --offline-wheels)
            [ "$#" -ge 2 ] || die "--offline-wheels needs a directory"
            OFFLINE_WHEELS="$2"; shift ;;
        --offline-wheels=*) OFFLINE_WHEELS="${1#*=}" ;;
        --no-service) SERVICE_MODE="no" ;;
        -h|--help) usage; exit 0 ;;
        *) die "unknown option: $1 (try --help)" ;;
    esac
    shift
done

if [ "$DO_PULL" -eq 1 ] && [ -d "$ROOT/.git" ] && have git; then
    if git -C "$ROOT" remote get-url origin >/dev/null 2>&1; then
        info "Pulling the latest changes"
        if [ -n "$BRANCH" ]; then
            git -C "$ROOT" fetch --all --prune
            git -C "$ROOT" checkout "$BRANCH"
        fi
        if ! git -C "$ROOT" pull --ff-only; then
            warn "git pull --ff-only failed; keeping the current working tree"
        fi
    else
        info "No git remote configured; skipping pull"
    fi
else
    info "Skipping git pull"
fi

EXISTING_SETTINGS="$(read_app_env "$ROOT" DJANGO_SETTINGS_MODULE "config.settings.prod")"
EXISTING_HOST="$(read_app_env "$ROOT" APP_HOST "0.0.0.0")"
EXISTING_PORT="$(read_app_env "$ROOT" APP_PORT "8000")"

INSTALL_ARGS=(
    --settings "$EXISTING_SETTINGS"
    --host "$EXISTING_HOST"
    --port "$EXISTING_PORT"
)
if [ "$REBUILD_VENV" -eq 0 ]; then
    INSTALL_ARGS+=(--reuse-venv)
fi
if [ -n "$OFFLINE_WHEELS" ]; then
    INSTALL_ARGS+=(--offline-wheels "$OFFLINE_WHEELS")
fi
if [ "$SERVICE_MODE" = "no" ]; then
    INSTALL_ARGS+=(--no-service)
elif ! service_exists; then
    INSTALL_ARGS+=(--no-service)
fi

info "Re-running installer"
"$ROOT/scripts/install.sh" "${INSTALL_ARGS[@]}"

if service_exists && systemd_available; then
    info "Restarting $SERVICE_NAME.service"
    run_systemctl restart "$SERVICE_NAME.service" || warn "Could not restart the service"
else
    info "Restarting local supervisor"
    "$ROOT/scripts/restart.sh" --background || warn "Could not restart the local supervisor"
fi

info "Update complete."
