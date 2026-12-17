#!/usr/bin/env bash
# One-shot installer for the offline-rag Django application.
#
# The installer is deliberately opinionated and architecture-aware:
#   * it recreates .venv (the previous environment is removed);
#   * it installs dependencies and falls back to package-by-package installs so
#     an unavailable optional wheel does not abort the whole installation;
#   * it writes a production .env, migrates, collects static files, creates the
#     administrator account and installs an auto-start systemd service;
#   * it never prints Persian text, so the install log stays readable on any
#     server locale.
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
Usage: scripts/install.sh [options]

Install or reinstall the application for a VPS or a local network (LAN).  The
existing .venv is removed and recreated unless --reuse-venv is given.

Options:
  --host ADDRESS        Bind address (default 0.0.0.0 for LAN/VPS access)
  --lan                 Shortcut for --host 0.0.0.0
  --port PORT           HTTP port (default 8000; persisted in .env)
  --settings MODULE     Django settings module (default config.settings.prod)
  --offline-wheels DIR  Install only from a local wheel directory (air-gapped)
  --offline             Use ./wheels when it exists, otherwise stay online
  --reuse-venv          Keep the current .venv (skip the remove/recreate step)
  --no-migrate          Skip database migrations
  --no-collectstatic    Skip collectstatic
  --no-service          Do not install a systemd service
  --service             Require a systemd service (fail if unsupported)
  --system              Install the unit in /etc/systemd/system (root)
  --user-service        Install a per-user unit in ~/.config/systemd/user
  --service-name NAME   systemd unit base name (default offline-rag)
  --admin-user NAME     Initial administrator username (default admin)
  --admin-password PW   Initial administrator password (default admin+123456)
  --keep-admin-password Do not reset an existing administrator password
  --skip-admin          Do not create or update the administrator
  --no-start            Configure but do not start the service now
  -h, --help            Show this help

Examples:
  sudo scripts/install.sh --lan --port 8080
  scripts/install.sh --host 127.0.0.1 --port 8000 --no-service
  scripts/install.sh --offline-wheels ./wheels --lan
EOF
}

HOST_ARG=""
PORT_ARG=""
SETTINGS_MODULE="config.settings.prod"
SETTINGS_GIVEN=0
HOST_GIVEN=0
PORT_GIVEN=0
OFFLINE_WHEELS=""
OFFLINE_MODE=0
REUSE_VENV=0
DO_MIGRATE=1
DO_COLLECTSTATIC=1
SERVICE_MODE="auto" # auto | yes | no
SERVICE_SCOPE="auto"
SERVICE_NAME_ARG=""
ADMIN_USER="admin"
ADMIN_PASSWORD="admin+123456"
KEEP_ADMIN_PASSWORD=0
SKIP_ADMIN=0
NO_START=0

while [ "$#" -gt 0 ]; do
    case "$1" in
        --host|--bind)
            [ "$#" -ge 2 ] || die "--host needs a value"
            HOST_ARG="$2"; HOST_GIVEN=1; shift ;;
        --host=*|--bind=*) HOST_ARG="${1#*=}"; HOST_GIVEN=1 ;;
        --lan) HOST_ARG="0.0.0.0"; HOST_GIVEN=1 ;;
        --port)
            [ "$#" -ge 2 ] || die "--port needs a value"
            PORT_ARG="$2"; PORT_GIVEN=1; shift ;;
        --port=*) PORT_ARG="${1#*=}"; PORT_GIVEN=1 ;;
        --settings)
            [ "$#" -ge 2 ] || die "--settings needs a value"
            SETTINGS_MODULE="$2"; SETTINGS_GIVEN=1; shift ;;
        --settings=*) SETTINGS_MODULE="${1#*=}"; SETTINGS_GIVEN=1 ;;
        --offline-wheels)
            [ "$#" -ge 2 ] || die "--offline-wheels needs a directory"
            OFFLINE_WHEELS="$2"; shift ;;
        --offline-wheels=*) OFFLINE_WHEELS="${1#*=}" ;;
        --offline) OFFLINE_MODE=1 ;;
        --reuse-venv) REUSE_VENV=1 ;;
        --no-migrate) DO_MIGRATE=0 ;;
        --no-collectstatic) DO_COLLECTSTATIC=0 ;;
        --no-service) SERVICE_MODE="no" ;;
        --service) SERVICE_MODE="yes" ;;
        --system) SERVICE_SCOPE="system" ;;
        --user-service) SERVICE_SCOPE="user" ;;
        --service-name)
            [ "$#" -ge 2 ] || die "--service-name needs a value"
            SERVICE_NAME_ARG="$2"; shift ;;
        --service-name=*) SERVICE_NAME_ARG="${1#*=}" ;;
        --admin-user)
            [ "$#" -ge 2 ] || die "--admin-user needs a value"
            ADMIN_USER="$2"; shift ;;
        --admin-user=*) ADMIN_USER="${1#*=}" ;;
        --admin-password)
            [ "$#" -ge 2 ] || die "--admin-password needs a value"
            ADMIN_PASSWORD="$2"; shift ;;
        --admin-password=*) ADMIN_PASSWORD="${1#*=}" ;;
        --keep-admin-password) KEEP_ADMIN_PASSWORD=1 ;;
        --skip-admin) SKIP_ADMIN=1 ;;
        --no-start) NO_START=1 ;;
        -h|--help) usage; exit 0 ;;
        *) die "unknown option: $1 (try --help)" ;;
    esac
    shift
done

[ -n "$SERVICE_NAME_ARG" ] && SERVICE_NAME="$SERVICE_NAME_ARG"
OFFLINE_RAG_SERVICE_NAME="$SERVICE_NAME"
export OFFLINE_RAG_SERVICE_NAME
OFFLINE_RAG_SERVICE_SCOPE="$SERVICE_SCOPE"
export OFFLINE_RAG_SERVICE_SCOPE

if [ "$PORT_GIVEN" -eq 1 ]; then
    case "$PORT_ARG" in
        ""|*[!0-9]*) die "invalid port: $PORT_ARG" ;;
    esac
    [ "$PORT_ARG" -ge 1 ] && [ "$PORT_ARG" -le 65535 ] || die "port must be 1-65535"
fi

# ---------------------------------------------------------------------------
# Platform detection (no architecture-specific Python packages are assumed)
# ---------------------------------------------------------------------------
OS_NAME="$(uname -s 2>/dev/null || echo unknown)"
ARCH_RAW="$(uname -m 2>/dev/null || echo unknown)"
case "$ARCH_RAW" in
    x86_64|amd64) ARCH="x86_64" ;;
    aarch64|arm64) ARCH="aarch64" ;;
    armv7l|armv7|armhf) ARCH="armv7l" ;;
    armv6l|armv6) ARCH="armv6l" ;;
    i386|i486|i586|i686) ARCH="i686" ;;
    ppc64le|ppc64) ARCH="ppc64le" ;;
    s390x) ARCH="s390x" ;;
    riscv64) ARCH="riscv64" ;;
    *) ARCH="$ARCH_RAW" ;;
esac
info "Platform: $OS_NAME / $ARCH (uname -m: $ARCH_RAW)"
case "$ARCH" in
    x86_64|aarch64) info "Fast FAISS/OpenCV binary wheels are expected for $ARCH" ;;
    *) warn "Some optional binary packages may have no wheel for $ARCH; the installer will continue without them when possible" ;;
esac

pick_python() {
    local candidate
    if [ -n "${PYTHON:-}" ]; then
        printf '%s\n' "$PYTHON"
        return 0
    fi
    for candidate in python3.12 python3.11 python3.10 python3; do
        if have "$candidate" && \
            "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
            printf '%s\n' "$candidate"
            return 0
        fi
    done
    return 1
}

BASE_PYTHON="$(pick_python || true)"
[ -n "$BASE_PYTHON" ] || die "Python 3.10+ was not found (set PYTHON=/path/to/python3)"
info "Python: $($BASE_PYTHON --version 2>&1)"

# ---------------------------------------------------------------------------
# Virtual environment: remove the old one and create a clean one
# ---------------------------------------------------------------------------
if [ "$REUSE_VENV" -eq 1 ] && [ -x "$ROOT/.venv/bin/python" ]; then
    info "Reusing the existing virtual environment (--reuse-venv)"
else
    if [ -e "$ROOT/.venv" ] || [ -L "$ROOT/.venv" ]; then
        info "Removing the existing virtual environment: $ROOT/.venv"
        rm -rf "$ROOT/.venv"
    fi
    info "Creating a fresh virtual environment with $BASE_PYTHON"
    "$BASE_PYTHON" -m venv "$ROOT/.venv" || die "Could not create the virtual environment (install python3-venv)"
fi

PY="$ROOT/.venv/bin/python"
[ -x "$PY" ] || die "The virtual environment is incomplete: $PY is missing"
"$PY" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' \
    || die "The virtual environment uses Python older than 3.10"

if ! "$PY" -m pip --version >/dev/null 2>&1; then
    info "Bootstrapping pip"
    "$PY" -m ensurepip --upgrade >/dev/null 2>&1 || true
fi
"$PY" -m pip --version >/dev/null 2>&1 || die "pip is not available in .venv"

# ---------------------------------------------------------------------------
# Dependencies (online, or air-gapped wheels)
# ---------------------------------------------------------------------------
PIP_ARGS=(--disable-pip-version-check --prefer-binary)
if [ -n "$OFFLINE_WHEELS" ]; then
    OFFLINE_WHEELS="$(repo_path "$ROOT" "$OFFLINE_WHEELS")"
    [ -d "$OFFLINE_WHEELS" ] || die "wheel directory not found: $OFFLINE_WHEELS"
    PIP_ARGS+=(--no-index --find-links "$OFFLINE_WHEELS")
    info "Air-gapped install: $OFFLINE_WHEELS"
elif [ "$OFFLINE_MODE" -eq 1 ] && [ -d "$ROOT/wheels" ]; then
    PIP_ARGS+=(--no-index --find-links "$ROOT/wheels")
    info "Air-gapped install from ./wheels"
fi

if [ "${#PIP_ARGS[@]}" -eq 2 ]; then
    info "Upgrading pip, setuptools and wheel"
    "$PY" -m pip install "${PIP_ARGS[@]}" --upgrade pip setuptools wheel || \
        warn "Could not upgrade pip; continuing with the bundled version"
fi

info "Installing requirements.txt"
if "$PY" -m pip install "${PIP_ARGS[@]}" -r "$ROOT/requirements.txt"; then
    info "All requirements installed"
else
    warn "Batch install failed on $ARCH; retrying package by package"
    failed=""
    while IFS= read -r raw || [ -n "$raw" ]; do
        line="${raw%%#*}"
        line="$(printf '%s' "$line" | tr -d '[:space:]')"
        [ -n "$line" ] || continue
        name="${line%%[<=>!~]*}"
        case "$name" in
            faiss-cpu)
                case "$ARCH" in
                    x86_64|aarch64) ;;
                    *) warn "Skipping faiss-cpu (no known wheel for $ARCH)"; failed="$failed $name"; continue ;;
                esac
                ;;
        esac
        if ! "$PY" -m pip install "${PIP_ARGS[@]}" "$line"; then
            warn "Package failed: $line"
            failed="$failed $name"
        fi
    done < "$ROOT/requirements.txt"
    for critical in Django gunicorn whitenoise PyMuPDF; do
        case " $failed " in
            *" $critical "*) die "Critical package failed to install: $critical" ;;
        esac
    done
    if [ -n "$failed" ]; then
        warn "Optional packages unavailable on $ARCH:$failed"
        warn "The application still starts; PDF/OCR/FAISS features may be degraded."
    fi
fi

info "Installing llama-cpp-python (local LLM runtime)"
if ! install_llm_runtime "$PY" "$ROOT" "${PIP_ARGS[@]}"; then
    warn "Local GGUF models will show as disconnected until llama-cpp-python is installed"
fi

"$PY" -c 'import django, gunicorn, whitenoise' \
    || die "Critical imports failed (Django, gunicorn or whitenoise)"

# ---------------------------------------------------------------------------
# .env (created once, then safely updated)
# ---------------------------------------------------------------------------
if [ ! -f "$ROOT/.env" ]; then
    info "Creating .env from .env.example"
    cp "$ROOT/.env.example" "$ROOT/.env"
fi

SECRET="$("$BASE_PYTHON" -c 'import secrets; print(secrets.token_urlsafe(48))')"
"$BASE_PYTHON" - "$ROOT/.env" "$SETTINGS_MODULE" "$HOST_ARG" "$PORT_ARG" \
    "$HOST_GIVEN" "$PORT_GIVEN" "$SECRET" <<'PY'
import sys
from pathlib import Path

path = Path(sys.argv[1])
settings_module, host_arg, port_arg, host_given, port_given, secret = sys.argv[2:8]
host_given = host_given == "1"
port_given = port_given == "1"

lines = path.read_text(encoding="utf-8").splitlines()
values = {}

def key_of(line: str) -> str:
    stripped = line.strip()
    if not stripped or stripped.startswith("#") or "=" not in stripped:
        return ""
    return stripped.split("=", 1)[0].strip()

def current(key: str, default: str = "") -> str:
    if key in values:
        return values[key]
    for line in lines:
        if key_of(line) == key:
            return line.split("=", 1)[1].strip()
    return default

for line in lines:
    key = key_of(line)
    if key:
        values[key] = line.split("=", 1)[1].strip()

existing_secret = current("DJANGO_SECRET_KEY")
if not existing_secret or "replace-with" in existing_secret or existing_secret == "dev-only-insecure-key-change-me":
    values["DJANGO_SECRET_KEY"] = secret

values["DJANGO_SETTINGS_MODULE"] = settings_module
values["DJANGO_DEBUG"] = "0"
values["LOGIN_REQUIRED"] = "1"
values["IDLE_SESSION_TIMEOUT_SECONDS"] = "900"

existing_host = current("APP_HOST", "0.0.0.0")
effective_host = host_arg if host_given else existing_host
values["APP_HOST"] = effective_host or "0.0.0.0"

existing_port = current("APP_PORT", "8000")
values["APP_PORT"] = port_arg if port_given else (existing_port or "8000")

if effective_host in {"0.0.0.0", "::", "*"}:
    values["DJANGO_ALLOWED_HOSTS"] = "*"
elif effective_host in {"127.0.0.1", "localhost", "::1"}:
    values["DJANGO_ALLOWED_HOSTS"] = "127.0.0.1,localhost,[::1]"
else:
    values["DJANGO_ALLOWED_HOSTS"] = "127.0.0.1,localhost,[::1]," + effective_host

for key, value in (
    ("IP_LANGUAGE_DETECTION", "1"),
    ("LANGUAGE_DEFAULT_FOR_LOCAL_IP", "fa"),
    ("LANGUAGE_DEFAULT_FOR_UNKNOWN_IP", "en"),
):
    if not current(key):
        values[key] = value

out = []
seen = set()
for line in lines:
    key = key_of(line)
    if key and key in values:
        out.append(f"{key}={values[key]}")
        seen.add(key)
    else:
        out.append(line)
for key in sorted(values):
    if key not in seen:
        out.append(f"{key}={values[key]}")
path.write_text("\n".join(out) + "\n", encoding="utf-8")
PY
chmod 600 "$ROOT/.env" 2>/dev/null || true

SETTINGS_MODULE="$(read_env_value "$ROOT" "$BASE_PYTHON" DJANGO_SETTINGS_MODULE "$SETTINGS_MODULE")"
APP_HOST="$(read_env_value "$ROOT" "$BASE_PYTHON" APP_HOST "0.0.0.0")"
APP_PORT="$(read_env_value "$ROOT" "$BASE_PYTHON" APP_PORT "8000")"
export DJANGO_SETTINGS_MODULE="$SETTINGS_MODULE"

info "Settings: $SETTINGS_MODULE"
info "Bind:     $APP_HOST:$APP_PORT"

mkdir -p "$ROOT/data" "$ROOT/models" "$ROOT/logs" "$ROOT/staticfiles"

if [ "$DO_MIGRATE" -eq 1 ]; then
    info "Applying database migrations"
    "$PY" "$ROOT/manage.py" migrate --noinput
fi
if [ "$DO_COLLECTSTATIC" -eq 1 ]; then
    info "Collecting static files"
    "$PY" "$ROOT/manage.py" collectstatic --noinput >/dev/null
fi

info "Checking local LLM readiness"
if ! "$PY" "$ROOT/manage.py" llm_status 2>/dev/null; then
    warn "Local LLM is not ready yet; check models/llm and requirements-llm.txt"
fi

# ---------------------------------------------------------------------------
# Administrator account
# ---------------------------------------------------------------------------
if [ "$SKIP_ADMIN" -eq 0 ]; then
    info "Ensuring administrator account: $ADMIN_USER"
    RESET_ADMIN=1
    [ "$KEEP_ADMIN_PASSWORD" -eq 1 ] && RESET_ADMIN=0
    OFFLINE_RAG_ADMIN_USER="$ADMIN_USER" \
    OFFLINE_RAG_ADMIN_PASSWORD="$ADMIN_PASSWORD" \
    OFFLINE_RAG_RESET_ADMIN="$RESET_ADMIN" \
    "$PY" - <<'PY'
import os
import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.prod")
django.setup()
from django.contrib.auth import get_user_model

User = get_user_model()
username = os.environ["OFFLINE_RAG_ADMIN_USER"]
password = os.environ["OFFLINE_RAG_ADMIN_PASSWORD"]
reset = os.environ.get("OFFLINE_RAG_RESET_ADMIN") == "1"
user, created = User.objects.get_or_create(username=username)
user.is_staff = True
user.is_superuser = True
user.is_active = True
if created or reset:
    user.set_password(password)
user.save()
print("admin_created" if created else "admin_updated")
PY
fi

# ---------------------------------------------------------------------------
# systemd auto-start service
# ---------------------------------------------------------------------------
SERVICE_RESULT=0
if [ "$SERVICE_MODE" = "no" ]; then
    info "Skipping systemd service (--no-service)"
    SERVICE_RESULT=3
elif ! systemd_available; then
    if [ "$SERVICE_MODE" = "yes" ]; then
        die "systemd is not available; rerun without --service"
    fi
    warn "systemd is not available; no auto-start service was installed"
    SERVICE_RESULT=2
else
    OFFLINE_RAG_SERVICE_SCOPE="$SERVICE_SCOPE"
    export OFFLINE_RAG_SERVICE_SCOPE
    if [ "$NO_START" -eq 1 ]; then
        if write_systemd_unit "$ROOT" "$APP_HOST" "$APP_PORT" "$SETTINGS_MODULE" "$(id -un)" "$(id -gn)"; then
            if service_is_user; then
                systemctl --user daemon-reload 2>/dev/null || true
                systemctl --user enable "$SERVICE_NAME.service" 2>/dev/null || true
            else
                systemctl daemon-reload 2>/dev/null || true
                systemctl enable "$SERVICE_NAME.service" 2>/dev/null || true
            fi
            info "Service configured but not started (--no-start)"
            SERVICE_RESULT=0
        else
            SERVICE_RESULT=1
        fi
    else
        install_systemd_service "$ROOT" "$APP_HOST" "$APP_PORT" "$SETTINGS_MODULE" "$(id -un)" "$(id -gn)" || SERVICE_RESULT=$?
    fi
fi

# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------
URL_HOST="$APP_HOST"
case "$URL_HOST" in
    0.0.0.0|"::"|"*") URL_HOST="127.0.0.1" ;;
esac
printf '\n'
info "Installation complete."
info "Web UI:    http://$URL_HOST:$APP_PORT/"
info "Admin user: $ADMIN_USER"
if [ "$SKIP_ADMIN" -eq 0 ]; then
    info "Admin password: ${ADMIN_PASSWORD}  (change it after the first login)"
fi
info "Logs:      $ROOT/logs/"
if [ "$SERVICE_RESULT" -eq 0 ]; then
    info "Auto-start service: $SERVICE_NAME.service"
    info "Stop/restart: systemctl stop|restart $SERVICE_NAME.service"
elif [ "$SERVICE_RESULT" -eq 2 ]; then
    info "No systemd service on this machine."
    info "Start manually: $ROOT/scripts/start.sh --background"
    info "Stop manually:  $ROOT/scripts/stop.sh"
else
    info "Start manually: $ROOT/scripts/start.sh --background"
    info "Stop manually:  $ROOT/scripts/stop.sh"
fi
info "Health:    http://$URL_HOST:$APP_PORT/health/"
