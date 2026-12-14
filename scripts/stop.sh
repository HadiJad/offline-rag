#!/usr/bin/env bash
# Stop the supervisor started by scripts/run.sh, then verify that the web server
# and ingestion worker are gone.  Safe to run when nothing is running.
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
Usage: scripts/stop.sh [options]

Read SUPERVISOR_PID_FILE, send SIGTERM to the supervisor, wait for the web
server and ingestion worker to exit, and escalate to SIGKILL after the timeout.
Removes stale PID files.  Exits 0 when nothing is running.

Options:
  --timeout SECONDS     Seconds to wait before SIGKILL (default 30)
  --force               Signal a PID even if its command line does not look like run.sh
  --local               Ignore systemd and stop the run.sh supervisor directly
  --dry-run             Show what would be signalled
  -h, --help            Show this help

Environment: SUPERVISOR_PID_FILE, RUN_DIR
EOF
}

TIMEOUT=30
FORCE=0
DRY_RUN=0
LOCAL=0

while [ "$#" -gt 0 ]; do
    case "$1" in
        --timeout) [ "$#" -ge 2 ] || die "--timeout needs a value"; TIMEOUT="$2"; shift ;;
        --timeout=*) TIMEOUT="${1#*=}" ;;
        --force) FORCE=1 ;;
        --local) LOCAL=1 ;;
        --dry-run) DRY_RUN=1 ;;
        -h|--help) usage; exit 0 ;;
        *) die "unknown option: $1 (try --help)" ;;
    esac
    shift
done

case "$TIMEOUT" in
    *[!0-9]*|"") die "invalid --timeout value" ;;
esac

if [ "$LOCAL" -eq 0 ] && service_exists && systemd_available && service_active; then
    if [ "$DRY_RUN" -eq 1 ]; then
        info "Would stop systemd service $SERVICE_NAME.service"
        exit 0
    fi
    info "Stopping systemd service $SERVICE_NAME.service"
    run_systemctl stop "$SERVICE_NAME.service" || die "systemctl stop failed"
    info "Stopped."
    exit 0
fi

PID_FILE="${SUPERVISOR_PID_FILE:-}"
PY="$(venv_python "$ROOT" || true)"
if [ -z "$PID_FILE" ] && [ -n "$PY" ]; then
    settings_exports="$(load_runtime_settings "$ROOT" "$PY" 2>/dev/null || true)"
    if [ -n "$settings_exports" ]; then
        eval "$settings_exports"
        PID_FILE="$RUNTIME_PID_FILE"
    fi
fi
[ -n "$PID_FILE" ] || PID_FILE="$ROOT/data/run/supervisor.pid"
PID_FILE="$(repo_path "$ROOT" "$PID_FILE")"
RUN_DIR="$(repo_path "$ROOT" "${RUN_DIR:-$(dirname "$PID_FILE")}")"
WEB_PID_FILE="$RUN_DIR/web.pid"
WORKER_PID_FILE="$RUN_DIR/worker.pid"

if [ ! -f "$PID_FILE" ]; then
    info "Not running ($PID_FILE does not exist)."
    rm -f "$WEB_PID_FILE" "$WORKER_PID_FILE"
    exit 0
fi

pid="$(tr -d '[:space:]' < "$PID_FILE" 2>/dev/null || true)"
case "$pid" in
    ""|*[!0-9]*)
        warn "Invalid PID file $PID_FILE; removing it."
        [ "$DRY_RUN" -eq 1 ] || rm -f "$PID_FILE"
        exit 0
        ;;
esac

if ! pid_alive "$pid"; then
    info "Supervisor $pid is not running; cleaning stale PID files."
    if [ "$DRY_RUN" -eq 0 ]; then
        rm -f "$PID_FILE" "$WEB_PID_FILE" "$WORKER_PID_FILE"
    fi
    exit 0
fi

if [ "$FORCE" -eq 0 ] && ! is_supervisor_pid "$ROOT" "$pid"; then
    die "PID $pid does not look like scripts/run.sh; refusing to signal it (use --force if certain)"
fi

if [ "$DRY_RUN" -eq 1 ]; then
    info "Would SIGTERM supervisor $pid from $PID_FILE"
    info "Timeout: ${TIMEOUT}s"
    exit 0
fi

info "Stopping supervisor $pid"
kill -TERM "$pid" 2>/dev/null || true

ticks=$((TIMEOUT * 10))
waited=0
while pid_alive "$pid" && [ "$waited" -lt "$ticks" ]; do
    sleep 0.1
    waited=$((waited + 1))
done

if pid_alive "$pid"; then
    warn "Supervisor $pid did not exit within ${TIMEOUT}s; sending SIGKILL"
    kill -KILL "$pid" 2>/dev/null || true
    sleep 0.3
fi

for child_file in "$WEB_PID_FILE" "$WORKER_PID_FILE"; do
    [ -f "$child_file" ] || continue
    child="$(tr -d '[:space:]' < "$child_file" 2>/dev/null || true)"
    if [ -n "$child" ] && pid_alive "$child"; then
        warn "Child process $child (from $child_file) is still running; stopping it"
        stop_pid_tree "$child" 10 || warn "could not stop child $child"
    fi
done

rm -f "$PID_FILE" "$WEB_PID_FILE" "$WORKER_PID_FILE"

if pid_alive "$pid"; then
    error "Supervisor $pid is still running"
    exit 1
fi

info "Stopped."
