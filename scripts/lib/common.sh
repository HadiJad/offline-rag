#!/usr/bin/env bash
# Shared helpers for the lifecycle scripts.  This file is sourced, never run.
#
# The scripts aim to work with bash 3.2 (the default on macOS) as well as bash
# 5 on Linux, so they avoid associative arrays and `wait -n`.  Every helper is
# deliberately small and side-effect free unless its name says otherwise.

set -o pipefail

info() { printf '[offline-rag] %s\n' "$*"; }
warn() { printf '[offline-rag] warning: %s\n' "$*" >&2; }
error() { printf '[offline-rag] error: %s\n' "$*" >&2; }
die() { error "$*"; exit 1; }

have() { command -v "$1" >/dev/null 2>&1; }

# Absolute path of the repository root, independent of the caller's cwd.
offline_rag_root() {
    local here
    here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
    cd "$here/../.." && pwd
}

# Path relative to the repository root becomes absolute; absolute stays as is.
repo_path() {
    local root="$1" value="$2"
    case "$value" in
        /*) printf '%s\n' "$value" ;;
        "~"*) printf '%s\n' "${value/#\~/$HOME}" ;;
        *) printf '%s/%s\n' "$root" "$value" ;;
    esac
}

venv_python() {
    local root="$1"
    if [ -x "$root/.venv/bin/python" ]; then
        printf '%s\n' "$root/.venv/bin/python"
        return 0
    fi
    return 1
}

require_venv() {
    local root="$1" python
    python="$(venv_python "$root" || true)"
    [ -n "$python" ] || die "No virtual environment at $root/.venv. Run scripts/setup.sh first."
    printf '%s\n' "$python"
}

llm_runtime_installed() {
    local python="$1"
    "$python" -c 'import importlib.util, sys; sys.exit(0 if importlib.util.find_spec("llama_cpp") else 1)' \
        >/dev/null 2>&1
}

# Install llama-cpp-python.  Networked installs try the prebuilt CPU wheel
# first (no C++ toolchain needed); offline installs use the supplied wheels or
# fall back to a local build when possible.  Returns non-zero when the runtime
# is still missing so callers can warn without aborting the whole installation.
install_llm_runtime() {
    local python="$1" root="$2"
    shift 2
    if llm_runtime_installed "$python"; then
        info "llama.cpp runtime already installed"
        return 0
    fi
    local offline=0 arg
    for arg in "$@"; do
        case "$arg" in
            --no-index) offline=1 ;;
        esac
    done
    if [ "$offline" -eq 0 ]; then
        if "$python" -m pip install "$@" \
            --only-binary=:all: \
            --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cpu \
            -r "$root/requirements-llm.txt"; then
            info "llama.cpp runtime installed (prebuilt CPU wheel)"
            return 0
        fi
        warn "Prebuilt llama-cpp-python wheel was not available; trying a local build"
    fi
    if "$python" -m pip install "$@" -r "$root/requirements-llm.txt"; then
        info "llama.cpp runtime installed"
        return 0
    fi
    warn "Could not install llama-cpp-python; local models cannot generate answers yet"
    warn "Install requirements-llm.txt manually or supply a matching wheel with --offline-wheels"
    return 1
}

file_size() {
    local path="$1"
    if stat -c%s -- "$path" >/dev/null 2>&1; then
        stat -c%s -- "$path"
    else
        stat -f%z "$path"
    fi
}

sha256_file() {
    local path="$1" value
    if have sha256sum; then
        value="$(sha256sum "$path" | awk '{print $1}')"
    elif have shasum; then
        value="$(shasum -a 256 "$path" | awk '{print $1}')"
    elif have openssl; then
        value="$(openssl dgst -sha256 "$path" | awk '{print $NF}')"
    else
        die "No SHA-256 tool found (install sha256sum, shasum or openssl)"
    fi
    printf '%s\n' "$value"
}

human_bytes() {
    awk -v n="${1:-0}" 'BEGIN {
        split("B KiB MiB GiB TiB", unit, " ")
        i = 1
        while (n >= 1024 && i < 5) { n = n / 1024; i++ }
        if (i == 1) printf "%d %s", n, unit[i]
        else printf "%.1f %s", n, unit[i]
    }'
}

pid_alive() {
    local pid="${1:-}" state
    [ -n "$pid" ] || return 1
    kill -0 "$pid" 2>/dev/null || return 1
    # A zombie still answers kill -0 but is already stopped.  Lifecycle checks
    # (notably stop.sh) must not wait forever for a PID its parent has not
    # reaped yet.
    if have ps; then
        state="$(ps -p "$pid" -o stat= 2>/dev/null | tr -d '[:space:]')"
        case "$state" in
            ""|Z*) return 1 ;;
        esac
    fi
    return 0
}

# Print descendants of a PID (depth first), one per line.
list_descendants() {
    local parent="$1" child
    for child in $(pgrep -P "$parent" 2>/dev/null || true); do
        printf '%s\n' "$child"
        list_descendants "$child"
    done
}

# Terminate a PID and its descendants: TERM first, KILL after the grace period.
stop_pid_tree() {
    local root_pid="$1" timeout="${2:-15}" pids="" pid alive waited ticks
    [ -n "$root_pid" ] || return 0
    pids="$root_pid $(list_descendants "$root_pid" | tr '\n' ' ')"
    for pid in $pids; do
        kill -TERM "$pid" 2>/dev/null || true
    done
    ticks=$((timeout * 10))
    waited=0
    while [ "$waited" -lt "$ticks" ]; do
        alive=0
        for pid in $pids; do
            if pid_alive "$pid"; then
                alive=1
                break
            fi
        done
        [ "$alive" -eq 0 ] && return 0
        sleep 0.1
        waited=$((waited + 1))
    done
    for pid in $pids; do
        kill -KILL "$pid" 2>/dev/null || true
    done
    sleep 0.2
    alive=0
    for pid in $pids; do
        pid_alive "$pid" && alive=1
    done
    [ "$alive" -eq 0 ]
}

# Load .env through the project's own dependency-free parser and print shell
# assignments for the values the lifecycle scripts need.  The caller evals this.
load_runtime_settings() {
    local root="$1" python="$2"
    (
        cd "$root" || exit 1
        "$python" - <<'PY'
import os
import shlex

from config.env import load_env

load_env(".env")
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.prod")
try:
    import django

    django.setup()
    from django.conf import settings

    values = {
        "DJANGO_SETTINGS_MODULE": os.environ["DJANGO_SETTINGS_MODULE"],
        "RUNTIME_HOST": getattr(settings, "HOST", "127.0.0.1"),
        "RUNTIME_PORT": getattr(settings, "PORT", 8000),
        "RUNTIME_PID_FILE": getattr(settings, "SUPERVISOR_PID_FILE", ""),
        "RUNTIME_LOG_DIR": getattr(settings, "LOG_DIR", ""),
        "RUNTIME_MODELS_DIR": getattr(settings, "MODELS_DIR", ""),
        "RUNTIME_DATA_DIR": getattr(settings, "DATA_DIR", ""),
    }
except Exception as exc:  # pragma: no cover - reported by the shell wrapper
    raise SystemExit(f"could not load Django settings: {exc}")

for key, value in values.items():
    print("export %s=%s" % (key, shlex.quote(str(value))))
PY
    )
}

# Value of a key in .env (or the process environment), without importing Django.
read_env_value() {
    local root="$1" python="$2" key="$3" default="${4:-}"
    (
        cd "$root" || exit 1
        "$python" - "$key" "$default" <<'PY'
import os
import sys

from config.env import load_env

load_env(".env")
print(os.environ.get(sys.argv[1], sys.argv[2]))
PY
    )
}

# True when a TCP port can be bound on the requested host.
port_available() {
    local python="$1" host="$2" port="$3"
    "$python" - "$host" "$port" <<'PY'
import socket
import sys

host, port = sys.argv[1], int(sys.argv[2])
try:
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
except OSError:
    sys.exit(2)
for family, socktype, proto, _, sockaddr in infos:
    sock = None
    try:
        sock = socket.socket(family, socktype, proto)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(sockaddr)
    except OSError:
        sys.exit(1)
    finally:
        if sock is not None:
            sock.close()
sys.exit(0)
PY
}

# Confirm that a PID still belongs to this project's supervisor before signalling.
is_supervisor_pid() {
    local root="$1" pid="$2" command
    [ -n "$pid" ] || return 1
    command="$(ps -p "$pid" -o command= 2>/dev/null || true)"
    [ -n "$command" ] || return 1
    case "$command" in
        *"$root/scripts/run.sh"*|*"scripts/run.sh"*) return 0 ;;
    esac
    return 1
}
