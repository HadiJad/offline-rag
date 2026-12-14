#!/usr/bin/env bash
# Restart the application (systemd service when installed, otherwise run.sh).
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
Usage: scripts/restart.sh [options]

Restart the installed systemd service, or stop and start the local run.sh
supervisor when no service is installed.

Options:
  --foreground          Restart as a foreground run.sh process (local only)
  --background          Restart in the background
  --timeout SECONDS     Stop timeout (default 30)
  -h, --help            Show this help
EOF
}

MODE="auto"
TIMEOUT=30
while [ "$#" -gt 0 ]; do
    case "$1" in
        --foreground) MODE="foreground" ;;
        --background) MODE="background" ;;
        --timeout) [ "$#" -ge 2 ] || die "--timeout needs a value"; TIMEOUT="$2"; shift ;;
        --timeout=*) TIMEOUT="${1#*=}" ;;
        -h|--help) usage; exit 0 ;;
        *) die "unknown option: $1 (try --help)" ;;
    esac
    shift
done

if [ "$MODE" = "foreground" ]; then
    "$ROOT/scripts/stop.sh" --local --timeout "$TIMEOUT" || true
    exec "$ROOT/scripts/run.sh"
fi

if service_exists && systemd_available; then
    info "Restarting systemd service $SERVICE_NAME.service"
    run_systemctl restart "$SERVICE_NAME.service" || die "systemctl restart failed"
    info "Restarted."
    exit 0
fi

"$ROOT/scripts/stop.sh" --local --timeout "$TIMEOUT" || true
"$ROOT/scripts/start.sh" --background
