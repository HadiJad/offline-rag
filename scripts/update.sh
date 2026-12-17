#!/usr/bin/env bash
# Update an existing checkout to the latest GitHub revision while keeping all
# local data and configuration (.env, data/, models/, logs/) intact, then
# install dependencies, migrate, collect static files and restart the service.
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

Update the application in place from the origin remote. Local data and project
configuration (.env, data/, models/, logs/, runtime settings and the existing
administrator account) are preserved.

Options:
  --no-pull             Do not run git fetch/update
  --branch NAME         Git branch to install (default: current branch)
  --rebuild-venv        Recreate .venv instead of reusing it
  --offline-wheels DIR  Install requirements from a local wheel directory
  --no-service          Do not configure or restart the service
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

ENV_BACKUP=""
ENV_HAD=0

restore_env_file() {
    if [ -z "$ENV_BACKUP" ] || [ ! -f "$ENV_BACKUP" ]; then
        return 0
    fi
    if [ "$ENV_HAD" -eq 1 ]; then
        cp -p "$ENV_BACKUP" "$ROOT/.env" || {
            error "Could not restore $ROOT/.env from $ENV_BACKUP"
            return 1
        }
    else
        rm -f "$ROOT/.env"
    fi
    rm -f "$ENV_BACKUP"
    ENV_BACKUP=""
    return 0
}

cleanup() {
    local status=$?
    trap - EXIT
    restore_env_file || true
    exit "$status"
}
trap cleanup EXIT

sync_checkout() {
    local target_branch current_branch origin_head
    if ! git -C "$ROOT" remote get-url origin >/dev/null 2>&1; then
        info "No git remote configured; skipping update"
        return 0
    fi

    target_branch="$BRANCH"
    if [ -z "$target_branch" ]; then
        target_branch="$(git -C "$ROOT" branch --show-current 2>/dev/null || true)"
    fi
    if [ -z "$target_branch" ]; then
        origin_head="$(git -C "$ROOT" symbolic-ref --quiet --short refs/remotes/origin/HEAD 2>/dev/null || true)"
        target_branch="${origin_head#origin/}"
    fi
    if [ -z "$target_branch" ]; then
        target_branch="master"
    fi

    info "Fetching the latest changes from origin ($target_branch)"
    if ! git -C "$ROOT" fetch --prune origin; then
        warn "git fetch failed; keeping the current working tree"
        return 0
    fi
    if ! git -C "$ROOT" show-ref --verify --quiet "refs/remotes/origin/$target_branch"; then
        warn "origin/$target_branch was not found; keeping the current working tree"
        return 0
    fi

    current_branch="$(git -C "$ROOT" branch --show-current 2>/dev/null || true)"
    if [ "$current_branch" != "$target_branch" ]; then
        if ! git -C "$ROOT" checkout "$target_branch" >/dev/null 2>&1; then
            if ! git -C "$ROOT" checkout -b "$target_branch" --track "origin/$target_branch" >/dev/null 2>&1; then
                warn "Could not switch to branch $target_branch; keeping the current working tree"
                return 0
            fi
        fi
    fi

    if [ -z "$(git -C "$ROOT" status --porcelain --untracked-files=no)" ]; then
        info "Updating to origin/$target_branch"
        if ! git -C "$ROOT" reset --hard "origin/$target_branch" >/dev/null; then
            warn "Could not update to origin/$target_branch; keeping the current working tree"
        fi
    else
        warn "Local tracked changes detected; trying a fast-forward without overwriting them"
        if ! git -C "$ROOT" merge --ff-only "origin/$target_branch"; then
            warn "Could not fast-forward cleanly; keeping the current working tree (local changes preserved)"
        fi
    fi
}

if [ "$DO_PULL" -eq 1 ] && [ -d "$ROOT/.git" ] && have git; then
    sync_checkout
else
    info "Skipping git update"
fi

EXISTING_SETTINGS="$(read_app_env "$ROOT" DJANGO_SETTINGS_MODULE "config.settings.prod")"
EXISTING_HOST="$(read_app_env "$ROOT" APP_HOST "0.0.0.0")"
EXISTING_PORT="$(read_app_env "$ROOT" APP_PORT "8000")"

# install.sh keeps .env as the source of truth for local configuration and
# would rewrite some keys. Snapshot it byte-for-byte and restore it even if the
# installer fails part-way through.
if [ -f "$ROOT/.env" ]; then
    ENV_BACKUP="$(mktemp "${TMPDIR:-/tmp}/offline-rag-env.XXXXXX")"
    chmod 600 "$ENV_BACKUP" 2>/dev/null || true
    cp -p "$ROOT/.env" "$ENV_BACKUP"
    ENV_HAD=1
fi

INSTALL_ARGS=(
    --settings "$EXISTING_SETTINGS"
    --host "$EXISTING_HOST"
    --port "$EXISTING_PORT"
    --skip-admin
    --keep-admin-password
    --no-migrate
    --no-collectstatic
    --no-service
)
if [ "$REBUILD_VENV" -eq 0 ]; then
    INSTALL_ARGS+=(--reuse-venv)
fi
if [ -n "$OFFLINE_WHEELS" ]; then
    INSTALL_ARGS+=(--offline-wheels "$OFFLINE_WHEELS")
fi

info "Re-running installer (preserving .env and the existing administrator account)"
if ! "$ROOT/scripts/install.sh" "${INSTALL_ARGS[@]}"; then
    restore_env_file || true
    die "Installer failed; existing configuration and data were preserved"
fi
restore_env_file || die "Could not restore the original .env file"

PY="$(venv_python "$ROOT" || true)"
[ -n "$PY" ] || die "No virtual environment at $ROOT/.venv"

export DJANGO_SETTINGS_MODULE="$EXISTING_SETTINGS"

info "Applying database migrations"
"$PY" "$ROOT/manage.py" migrate --noinput

info "Collecting static files"
"$PY" "$ROOT/manage.py" collectstatic --noinput >/dev/null

if [ "$SERVICE_MODE" = "no" ]; then
    info "Skipping service restart (--no-service)"
elif service_exists && systemd_available; then
    info "Restarting $SERVICE_NAME.service"
    run_systemctl restart "$SERVICE_NAME.service" || warn "Could not restart the service"
else
    info "Restarting local supervisor"
    "$ROOT/scripts/restart.sh" --background || warn "Could not restart the local supervisor"
fi

info "Update complete."
