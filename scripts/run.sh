#!/usr/bin/env bash
# Supervisor for the local deployment.  It owns SUPERVISOR_PID_FILE, starts the
# web server and the ingestion worker, records their PIDs, and stops the whole
# tree on SIGINT/SIGTERM (including the signal sent by the UI Exit button).
set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
source "$SCRIPT_DIR/lib/common.sh"

ROOT="$(offline_rag_root)"
cd "$ROOT"

usage() {
    cat <<'EOF'
Usage: scripts/run.sh [options]

Run the local application in the foreground: apply migrations, collect static
files, start gunicorn (web UI) and the durable ingestion worker, then supervise
both.  SIGINT/SIGTERM stop the web server, its workers, the ingestion worker and
their children, and remove the PID files.

Options:
  --host ADDRESS        Bind address (default settings.HOST / APP_HOST)
  --port PORT           Bind port (default settings.PORT / APP_PORT)
  --settings MODULE     Django settings module (default from .env, then prod)
  --workers N           Gunicorn worker processes (default 1; >1 is discouraged)
  --threads N           Gunicorn threads per worker (default 8)
  --no-worker           Do not start the ingestion worker
  --no-migrate          Skip `manage.py migrate`
  --no-collectstatic    Skip `manage.py collectstatic`
  --require-models      Fail when the configured LLM is not usable
  --dry-run             Print the resolved plan; start nothing
  -h, --help            Show this help

Environment overrides:
  SUPERVISOR_PID_FILE, RUN_DIR, RUN_LOG_DIR
  WEB_COMMAND, WORKER_COMMAND        Custom child commands (advanced/testing)
  STOP_TIMEOUT_SECONDS               Grace period before SIGKILL (default 20)
  RUN_WEB_TIMEOUT, RUN_WEB_GRACEFUL_TIMEOUT, RUN_WEB_THREADS

Logs: logs/web.log and logs/worker.log (or LOG_DIR from .env).
EOF
}

HOST_ARG=""
PORT_ARG=""
SETTINGS_ARG=""
WORKERS="${RUN_WEB_WORKERS:-1}"
THREADS="${RUN_WEB_THREADS:-8}"
START_WORKER=1
DO_MIGRATE=1
DO_COLLECTSTATIC=1
REQUIRE_MODELS=0
DRY_RUN=0

while [ "$#" -gt 0 ]; do
    case "$1" in
        --host) [ "$#" -ge 2 ] || die "--host needs a value"; HOST_ARG="$2"; shift ;;
        --host=*) HOST_ARG="${1#*=}" ;;
        --port) [ "$#" -ge 2 ] || die "--port needs a value"; PORT_ARG="$2"; shift ;;
        --port=*) PORT_ARG="${1#*=}" ;;
        --settings) [ "$#" -ge 2 ] || die "--settings needs a value"; SETTINGS_ARG="$2"; shift ;;
        --settings=*) SETTINGS_ARG="${1#*=}" ;;
        --workers) [ "$#" -ge 2 ] || die "--workers needs a value"; WORKERS="$2"; shift ;;
        --workers=*) WORKERS="${1#*=}" ;;
        --threads) [ "$#" -ge 2 ] || die "--threads needs a value"; THREADS="$2"; shift ;;
        --threads=*) THREADS="${1#*=}" ;;
        --no-worker) START_WORKER=0 ;;
        --no-migrate) DO_MIGRATE=0 ;;
        --no-collectstatic) DO_COLLECTSTATIC=0 ;;
        --require-models) REQUIRE_MODELS=1 ;;
        --dry-run) DRY_RUN=1 ;;
        -h|--help) usage; exit 0 ;;
        *) die "unknown option: $1 (try --help)" ;;
    esac
    shift
done

PY="$(require_venv "$ROOT")"
"$PY" -c 'import django' >/dev/null 2>&1 || die "Django is not installed in .venv; run scripts/setup.sh"

ENV_PID_FILE="${SUPERVISOR_PID_FILE:-}"
ENV_RUN_DIR="${RUN_DIR:-}"
ENV_LOG_DIR="${RUN_LOG_DIR:-}"
WEB_COMMAND="${WEB_COMMAND:-}"
WORKER_COMMAND="${WORKER_COMMAND:-}"
STOP_TIMEOUT="${STOP_TIMEOUT_SECONDS:-20}"

[ -n "$SETTINGS_ARG" ] && export DJANGO_SETTINGS_MODULE="$SETTINGS_ARG"

settings_exports="$(load_runtime_settings "$ROOT" "$PY")" \
    || die "could not load Django settings; check .env and DJANGO_SETTINGS_MODULE"
eval "$settings_exports"

HOST="${HOST_ARG:-$RUNTIME_HOST}"
PORT="${PORT_ARG:-$RUNTIME_PORT}"
PID_FILE="${ENV_PID_FILE:-$RUNTIME_PID_FILE}"
[ -n "$PID_FILE" ] || PID_FILE="$ROOT/data/run/supervisor.pid"
PID_FILE="$(repo_path "$ROOT" "$PID_FILE")"
RUN_DIR="${ENV_RUN_DIR:-$(dirname "$PID_FILE")}"
RUN_DIR="$(repo_path "$ROOT" "$RUN_DIR")"
LOG_DIR="${ENV_LOG_DIR:-$RUNTIME_LOG_DIR}"
[ -n "$LOG_DIR" ] || LOG_DIR="$ROOT/logs"
LOG_DIR="$(repo_path "$ROOT" "$LOG_DIR")"
MODELS_DIR="$(repo_path "$ROOT" "$RUNTIME_MODELS_DIR")"

WEB_PID_FILE="$RUN_DIR/web.pid"
WORKER_PID_FILE="$RUN_DIR/worker.pid"
WEB_LOG="$LOG_DIR/web.log"
WORKER_LOG="$LOG_DIR/worker.log"
LOCK_FILE="$RUN_DIR/supervisor.lock"

case "$PORT" in
    *[!0-9]*) die "invalid port: $PORT" ;;
esac
case "$WORKERS" in
    *[!0-9]*|"") die "invalid --workers value" ;;
esac
case "$THREADS" in
    *[!0-9]*|"") die "invalid --threads value" ;;
esac
[ "$WORKERS" -ge 1 ] || die "--workers must be at least 1"
[ "$THREADS" -ge 1 ] || die "--threads must be at least 1"
if [ "$WORKERS" -gt 1 ]; then
    warn "More than one gunicorn worker is not recommended: each process has its"
    warn "own LLM context and generation lock, and only one ingestion worker is"
    warn "supported. Use threads for concurrency instead."
fi

if [ -d "$MODELS_DIR/tessdata" ] && \
    [ -n "$(find "$MODELS_DIR/tessdata" -maxdepth 1 -name '*.traineddata' -print -quit 2>/dev/null)" ]; then
    export TESSDATA_PREFIX="$MODELS_DIR/tessdata"
fi
export PYTHONUNBUFFERED=1

BIND="$HOST:$PORT"
case "$HOST" in
    *:*) BIND="[$HOST]:$PORT" ;;
esac
case "$HOST" in
    127.*|localhost|::1|\[::1\]) ;;
    *)
        warn "Binding to $HOST is not loopback: the UI, documents and Exit button"
        warn "will be reachable from other machines. Use 127.0.0.1 unless you"
        warn "understand the risk (Exit itself remains loopback-only)."
        ;;
esac

if [ -n "$WEB_COMMAND" ]; then
    WEB_CMD=(bash -c "$WEB_COMMAND")
else
    WEB_CMD=(
        "$PY" -m gunicorn config.wsgi:application
        --bind "$BIND"
        --workers "$WORKERS"
        --worker-class gthread
        --threads "$THREADS"
        --timeout "${RUN_WEB_TIMEOUT:-300}"
        --graceful-timeout "${RUN_WEB_GRACEFUL_TIMEOUT:-15}"
        --capture-output
        --access-logfile -
        --error-logfile -
    )
fi
if [ -n "$WORKER_COMMAND" ]; then
    WORKER_CMD=(bash -c "$WORKER_COMMAND")
else
    WORKER_CMD=("$PY" "$ROOT/manage.py" run_worker)
fi

print_command() {
    local item
    printf '  '
    for item in "$@"; do
        printf '%s ' "$item"
    done
    printf '\n'
}

if [ "$DRY_RUN" -eq 1 ]; then
    info "Dry run; nothing will be started."
    info "Settings:   $DJANGO_SETTINGS_MODULE"
    info "Bind:       $BIND"
    info "PID file:   $PID_FILE"
    info "Run dir:    $RUN_DIR"
    info "Logs:       $LOG_DIR"
    info "Models:     $MODELS_DIR"
    info "Web command:"
    print_command "${WEB_CMD[@]}"
    if [ "$START_WORKER" -eq 1 ]; then
        info "Worker command:"
        print_command "${WORKER_CMD[@]}"
    fi
    if [ -n "${TESSDATA_PREFIX:-}" ]; then
        info "TESSDATA_PREFIX=$TESSDATA_PREFIX"
    fi
    exit 0
fi

if [ -z "$WEB_COMMAND" ]; then
    "$PY" -c 'import gunicorn' >/dev/null 2>&1 \
        || die "gunicorn is not installed; run scripts/setup.sh"
    status=0
    port_available "$PY" "$HOST" "$PORT" || status=$?
    if [ "$status" -eq 1 ]; then
        die "$BIND is already in use (is the app already running?)"
    elif [ "$status" -eq 2 ]; then
        warn "Could not resolve $HOST to check the port; continuing"
    fi
fi

model_json="$("$PY" "$ROOT/manage.py" llm_status --json 2>/dev/null || true)"
if printf '%s' "$model_json" | grep -q '"available": true'; then
    info "LLM model is available"
else
    warning_reason="$(printf '%s' "$model_json" | sed -n 's/.*"reason": "\([^"]*\)".*/\1/p')"
    warn "LLM is not usable: ${warning_reason:-model status unavailable}"
    warn "The app still ingests and retrieves; answers require a GGUF model."
    if [ "$REQUIRE_MODELS" -eq 1 ]; then
        die "models are required (--require-models); run scripts/download_models.sh"
    fi
fi
for optional in bge-m3 bge-reranker-v2-m3; do
    if [ ! -d "$MODELS_DIR/$optional" ]; then
        warn "Optional model missing: $MODELS_DIR/$optional (dense retrieval/reranking will fall back)"
    fi
done

mkdir -p "$RUN_DIR" "$LOG_DIR" "$(dirname "$PID_FILE")"

# Serialise supervisors.  flock exists on Linux and recent macOS; otherwise the
# PID-file liveness check below still prevents the common double start.
exec 9>"$LOCK_FILE"
if have flock; then
    flock -n 9 || die "another supervisor holds $LOCK_FILE"
fi

if [ -f "$PID_FILE" ]; then
    old_pid="$(tr -d '[:space:]' < "$PID_FILE" 2>/dev/null || true)"
    if [ -n "$old_pid" ] && pid_alive "$old_pid"; then
        die "supervisor already running (pid $old_pid, $PID_FILE)"
    fi
    warn "Removing stale PID file $PID_FILE"
    rm -f "$PID_FILE"
fi

if [ "$DO_MIGRATE" -eq 1 ]; then
    info "Applying database migrations"
    "$PY" "$ROOT/manage.py" migrate --noinput
fi
if [ "$DO_COLLECTSTATIC" -eq 1 ]; then
    info "Collecting static files"
    "$PY" "$ROOT/manage.py" collectstatic --noinput >/dev/null
fi

WEB_PID=""
WORKER_PID=""
CLEANED=0

tail_log() {
    local file="$1"
    [ -f "$file" ] || return 0
    printf '\n--- %s (last 40 lines) ---\n' "$file" >&2
    tail -n 40 "$file" >&2 || true
    printf '%s\n' "---" >&2
}

cleanup() {
    local code="${1:-0}"
    if [ "$CLEANED" -eq 1 ]; then
        return 0
    fi
    CLEANED=1
    trap - EXIT INT TERM HUP
    if [ -n "$WEB_PID" ] && pid_alive "$WEB_PID"; then
        info "Stopping web server (pid $WEB_PID)"
        stop_pid_tree "$WEB_PID" "$STOP_TIMEOUT" || warn "web server did not stop cleanly"
    fi
    if [ -n "$WORKER_PID" ] && pid_alive "$WORKER_PID"; then
        info "Stopping ingestion worker (pid $WORKER_PID)"
        stop_pid_tree "$WORKER_PID" "$STOP_TIMEOUT" || warn "worker did not stop cleanly"
    fi
    rm -f "$PID_FILE" "$WEB_PID_FILE" "$WORKER_PID_FILE"
    info "Stopped."
    exit "$code"
}

on_signal() {
    cleanup 0
}

trap 'cleanup $?' EXIT
trap on_signal INT TERM HUP

printf '%s\n' "$$" > "$PID_FILE"
chmod 600 "$PID_FILE" 2>/dev/null || true
printf '\n===== run.sh started %s =====\n' "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" >> "$WEB_LOG"

info "Starting web server on http://$BIND"
"${WEB_CMD[@]}" >> "$WEB_LOG" 2>&1 &
WEB_PID=$!
printf '%s\n' "$WEB_PID" > "$WEB_PID_FILE"

if [ "$START_WORKER" -eq 1 ]; then
    printf '\n===== run.sh started %s =====\n' "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" >> "$WORKER_LOG"
    info "Starting ingestion worker"
    "${WORKER_CMD[@]}" >> "$WORKER_LOG" 2>&1 &
    WORKER_PID=$!
    printf '%s\n' "$WORKER_PID" > "$WORKER_PID_FILE"
fi

sleep "${RUN_START_DELAY_SECONDS:-1}"
if ! pid_alive "$WEB_PID"; then
    error "web server exited during startup"
    tail_log "$WEB_LOG"
    cleanup 1
fi
if [ -n "$WORKER_PID" ] && ! pid_alive "$WORKER_PID"; then
    error "ingestion worker exited during startup"
    tail_log "$WORKER_LOG"
    cleanup 1
fi

info "Web UI: http://$BIND/ (bound to $HOST)"
info "Supervisor PID: $$ ($PID_FILE)"
info "Logs: $WEB_LOG"
[ -n "$WORKER_PID" ] && info "      $WORKER_LOG"
info "Stop with Ctrl+C, the Exit button, or scripts/stop.sh"

unexpected=0
while :; do
    if ! pid_alive "$WEB_PID"; then
        warn "web server exited unexpectedly"
        tail_log "$WEB_LOG"
        unexpected=1
        break
    fi
    if [ -n "$WORKER_PID" ] && ! pid_alive "$WORKER_PID"; then
        warn "ingestion worker exited unexpectedly"
        tail_log "$WORKER_LOG"
        unexpected=1
        break
    fi
    sleep 1
done

cleanup "$unexpected"
