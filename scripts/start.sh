#!/usr/bin/env bash
# Start the application: through systemd when a unit exists, otherwise as a
# background supervisor (or in the foreground with --foreground).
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
Usage: scripts/start.sh [options] [run.sh options]

Start the web server and ingestion worker.  If an installed systemd unit is
present it is started; otherwise run.sh is launched in the background.  Use
--foreground to keep it attached to the terminal instead.

Options:
  --foreground          Run run.sh in the foreground (Ctrl+C stops it)
  --background          Force background mode even without systemd
  --local               Ignore the systemd unit and use run.sh
  -h, --help            Show this help

Any other option (--port, --host, --no-worker, ...) is passed to run.sh in
background/foreground mode.  To change the port permanently update .env or run
scripts/install.sh --port PORT.

Examples:
  scripts/start.sh --background
  scripts/start.sh --foreground --port 8080
EOF
}

MODE="auto"
PASSTHROUGH=()
while [ "$#" -gt 0 ]; do
    case "$1" in
        --foreground) MODE="foreground" ;;
        --background) MODE="background" ;;
        --local) MODE="local" ;;
        -h|--help) usage; exit 0 ;;
        *) PASSTHROUGH+=("$1") ;;
    esac
    shift
done

run_foreground() {
    exec "$ROOT/scripts/run.sh" ${PASSTHROUGH[@]+"${PASSTHROUGH[@]}"}
}

start_background() {
    local pid_file log_file supervisor_pid waited
    pid_file="$ROOT/data/run/supervisor.pid"
    log_file="$ROOT/logs/start.log"
    mkdir -p "$(dirname "$pid_file")" "$(dirname "$log_file")"

    if [ -f "$pid_file" ]; then
        supervisor_pid="$(tr -d '[:space:]' < "$pid_file" 2>/dev/null || true)"
        if [ -n "$supervisor_pid" ] && pid_alive "$supervisor_pid"; then
            info "Already running (supervisor pid $supervisor_pid)."
            return 0
        fi
        rm -f "$pid_file"
    fi

    info "Starting in the background; log: $log_file"
    nohup "$ROOT/scripts/run.sh" ${PASSTHROUGH[@]+"${PASSTHROUGH[@]}"} >> "$log_file" 2>&1 &
    waited=0
    while [ "$waited" -lt 100 ]; do
        if [ -f "$pid_file" ]; then
            supervisor_pid="$(tr -d '[:space:]' < "$pid_file" 2>/dev/null || true)"
            if [ -n "$supervisor_pid" ] && pid_alive "$supervisor_pid"; then
                info "Started (supervisor pid $supervisor_pid)."
                local host port
                host="$(read_app_env "$ROOT" APP_HOST "127.0.0.1")"
                port="$(read_app_env "$ROOT" APP_PORT "8000")"
                case "$host" in 0.0.0.0|"::"|"*") host="127.0.0.1" ;; esac
                info "Web UI: http://$host:$port/"
                return 0
            fi
        fi
        sleep 0.1
        waited=$((waited + 1))
    done
    error "Background start did not produce a live supervisor; see $log_file"
    tail -n 40 "$log_file" >&2 || true
    return 1
}

if [ "$MODE" = "foreground" ]; then
    run_foreground
fi

if [ "$MODE" != "local" ] && service_exists && systemd_available; then
    if service_active; then
        info "Service $SERVICE_NAME.service is already running."
    else
        info "Starting $SERVICE_NAME.service"
        run_systemctl start "$SERVICE_NAME.service" || {
            error "systemctl could not start the service"
            exit 1
        }
    fi
    host="$(read_app_env "$ROOT" APP_HOST "127.0.0.1")"
    port="$(read_app_env "$ROOT" APP_PORT "8000")"
    case "$host" in 0.0.0.0|"::"|"*") host="127.0.0.1" ;; esac
    info "Web UI: http://$host:$port/"
    info "Service logs: journalctl -u $SERVICE_NAME.service -f"
    exit 0
fi

start_background
