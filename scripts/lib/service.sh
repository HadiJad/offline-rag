#!/usr/bin/env bash
# Shared systemd helpers.  Sourced by lifecycle scripts, never executed directly.
# shellcheck shell=bash

SERVICE_NAME="${OFFLINE_RAG_SERVICE_NAME:-offline-rag}"
SYSTEMD_UNIT_DIR="${SYSTEMD_UNIT_DIR:-/etc/systemd/system}"
USER_SYSTEMD_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"

systemd_available() {
    [ -d /run/systemd/system ] || return 1
    have systemctl || return 1
    return 0
}

system_unit_path() {
    printf '%s/%s.service\n' "$SYSTEMD_UNIT_DIR" "$SERVICE_NAME"
}

user_unit_path() {
    printf '%s/%s.service\n' "$USER_SYSTEMD_DIR" "$SERVICE_NAME"
}

service_unit_file() {
    local system user
    system="$(system_unit_path)"
    user="$(user_unit_path)"
    if [ -f "$system" ]; then
        printf '%s\n' "$system"
        return 0
    fi
    if [ -f "$user" ]; then
        printf '%s\n' "$user"
        return 0
    fi
    return 1
}

service_is_user() {
    local system user
    system="$(system_unit_path)"
    user="$(user_unit_path)"
    [ ! -f "$system" ] && [ -f "$user" ]
}

service_exists() {
    service_unit_file >/dev/null 2>&1
}

run_systemctl() {
    if service_is_user; then
        systemctl --user "$@"
    else
        systemctl "$@"
    fi
}

service_active() {
    service_exists || return 1
    run_systemctl is-active --quiet "$SERVICE_NAME.service" 2>/dev/null
}

write_systemd_unit() {
    local root="$1" host="$2" port="$3" settings="$4" run_user="$5" run_group="$6"
    local target mode unit_path scope
    if [ "$(id -u)" -eq 0 ] && [ ! -d "$USER_SYSTEMD_DIR" ]; then
        scope="system"
        unit_path="$(system_unit_path)"
        target="multi-user.target"
    elif [ "${OFFLINE_RAG_SERVICE_SCOPE:-auto}" = "user" ] || [ "$(id -u)" -ne 0 ]; then
        scope="user"
        unit_path="$(user_unit_path)"
        target="default.target"
    else
        scope="system"
        unit_path="$(system_unit_path)"
        target="multi-user.target"
    fi

    mkdir -p "$(dirname "$unit_path")" || return 1
    local tmp
    tmp="$(mktemp "${TMPDIR:-/tmp}/offline-rag-unit.XXXXXX")" || return 1
    {
        printf '[Unit]\n'
        printf 'Description=Offline RAG Django application\n'
        printf 'After=network-online.target\n'
        printf 'Wants=network-online.target\n'
        printf '\n[Service]\n'
        printf 'Type=simple\n'
        if [ "$scope" = "system" ]; then
            printf 'User=%s\n' "${run_user:-$(id -un)}"
            printf 'Group=%s\n' "${run_group:-$(id -gn)}"
        fi
        printf 'WorkingDirectory=%s\n' "$root"
        printf 'Environment=PYTHONUNBUFFERED=1\n'
        printf 'Environment=DJANGO_SETTINGS_MODULE=%s\n' "$settings"
        printf 'Environment=APP_HOST=%s\n' "$host"
        printf 'Environment=APP_PORT=%s\n' "$port"
        printf 'ExecStart=%s/scripts/run.sh --host %s --port %s --settings %s\n' \
            "$root" "$host" "$port" "$settings"
        printf 'Restart=on-failure\n'
        printf 'RestartSec=3\n'
        printf 'KillMode=mixed\n'
        printf 'TimeoutStopSec=30\n'
        printf 'StandardOutput=journal\n'
        printf 'StandardError=journal\n'
        printf '\n[Install]\n'
        printf 'WantedBy=%s\n' "$target"
    } > "$tmp" || { rm -f "$tmp"; return 1; }
    chmod 644 "$tmp"
    if ! mv "$tmp" "$unit_path" 2>/dev/null; then
        rm -f "$tmp"
        error "Could not write $unit_path (run install.sh as root or use a user service)"
        return 1
    fi
    OFFLINE_RAG_SERVICE_SCOPE="$scope"
    export OFFLINE_RAG_SERVICE_SCOPE
    info "Wrote systemd unit: $unit_path"
    return 0
}

install_systemd_service() {
    local root="$1" host="$2" port="$3" settings="$4" run_user="$5" run_group="$6"
    systemd_available || {
        warn "systemd is not available on this machine; skipping auto-start service"
        return 2
    }
    write_systemd_unit "$root" "$host" "$port" "$settings" "$run_user" "$run_group" || return 1
    if service_is_user; then
        systemctl --user daemon-reload || return 1
        systemctl --user enable "$SERVICE_NAME.service" || return 1
        if systemctl --user start "$SERVICE_NAME.service" 2>/dev/null; then
            info "User service enabled and started: $SERVICE_NAME.service"
            info "To keep it running after logout: loginctl enable-linger $(id -un)"
        else
            warn "Service was enabled but could not be started now"
        fi
    else
        systemctl daemon-reload || return 1
        systemctl enable "$SERVICE_NAME.service" || return 1
        systemctl restart "$SERVICE_NAME.service" || {
            warn "Service was enabled but could not be started now"
            return 1
        }
        info "Service enabled and started: $SERVICE_NAME.service"
    fi
    return 0
}

stop_systemd_service() {
    service_exists || return 1
    run_systemctl stop "$SERVICE_NAME.service" 2>/dev/null || true
    return 0
}

remove_systemd_service() {
    local removed=0
    if service_exists; then
        run_systemctl stop "$SERVICE_NAME.service" 2>/dev/null || true
        run_systemctl disable "$SERVICE_NAME.service" 2>/dev/null || true
        local unit
        unit="$(service_unit_file || true)"
        if [ -n "$unit" ] && [ -f "$unit" ]; then
            rm -f "$unit" && removed=1
            info "Removed systemd unit: $unit"
        fi
        run_systemctl daemon-reload 2>/dev/null || true
        run_systemctl reset-failed "$SERVICE_NAME.service" 2>/dev/null || true
    else
        # Clean up a disabled unit file left behind after a manual disable.
        for unit in "$(system_unit_path)" "$(user_unit_path)"; do
            if [ -f "$unit" ]; then
                rm -f "$unit" && removed=1
                info "Removed systemd unit: $unit"
            fi
        done
        if [ "$removed" -eq 1 ] && systemd_available; then
            systemctl daemon-reload 2>/dev/null || true
            systemctl --user daemon-reload 2>/dev/null || true
        fi
    fi
    return 0
}

read_app_env() {
    local root="$1" key="$2" default="${3:-}"
    local py value=""
    if [ -x "$root/.venv/bin/python" ]; then
        py="$root/.venv/bin/python"
    else
        py="$(command -v python3 || true)"
    fi
    if [ -n "$py" ]; then
        value="$(cd "$root" && "$py" - "$key" "$default" <<'PY' 2>/dev/null || true
import os
import sys
from config.env import load_env
load_env(".env")
print(os.environ.get(sys.argv[1], sys.argv[2]))
PY
)"
    fi
    if [ -z "$value" ] && [ -f "$root/.env" ]; then
        value="$(grep -E "^${key}=" "$root/.env" | tail -n 1 | cut -d= -f2- | tr -d '"' || true)"
    fi
    [ -n "$value" ] || value="$default"
    printf '%s\n' "$value"
}
