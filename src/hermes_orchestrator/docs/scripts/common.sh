#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../../../.." && pwd)"

APP_DIR="${APP_DIR:-$REPO_ROOT}"
POLIMARKET_USER="${POLIMARKET_USER:-polimarket}"
HERMES_USER="${HERMES_USER:-hermes}"
HERMES_HOME="${HERMES_HOME:-/home/hermes}"
HERMES_AGENT_DIR="${HERMES_AGENT_DIR:-$HERMES_HOME/hermes-agent}"
PYTHON_BIN="${PYTHON_BIN:-python3.12}"
PYTHON_VERSION="${PYTHON_VERSION:-3.12}"

info() {
  printf '[INFO] %s\n' "$*"
}

warn() {
  printf '[WARN] %s\n' "$*" >&2
}

die() {
  printf '[ERROR] %s\n' "$*" >&2
  exit 1
}

require_root() {
  if [ "${EUID:-$(id -u)}" -ne 0 ]; then
    die "run this script with sudo/root"
  fi
}

require_file() {
  local path="$1"
  [ -f "$path" ] || die "missing required file: $path"
}

require_dir() {
  local path="$1"
  [ -d "$path" ] || die "missing required directory: $path"
}

read_env_value() {
  local file="$1"
  local key="$2"
  [ -f "$file" ] || return 0
  awk -F= -v key="$key" '
    $0 !~ /^[[:space:]]*#/ && $1 == key {
      sub(/^[^=]*=/, "")
      gsub(/^[[:space:]]+|[[:space:]]+$/, "")
      gsub(/^"|"$/, "")
      gsub(/^'\''|'\''$/, "")
      print
      exit
    }
  ' "$file"
}

find_uv() {
  if command -v uv >/dev/null 2>&1; then
    command -v uv
    return
  fi
  if [ -x /usr/local/bin/uv ]; then
    printf '/usr/local/bin/uv\n'
    return
  fi
  if [ -x "$HOME/.local/bin/uv" ]; then
    printf '%s/.local/bin/uv\n' "$HOME"
    return
  fi
  die "uv is not installed or not on PATH"
}

ensure_python() {
  if command -v "$PYTHON_BIN" >/dev/null 2>&1; then
    command -v "$PYTHON_BIN"
    return
  fi

  local uv_bin
  uv_bin="$(find_uv)"
  warn "$PYTHON_BIN not found; installing managed Python $PYTHON_VERSION with uv"
  "$uv_bin" python install "$PYTHON_VERSION"
  "$uv_bin" python find "$PYTHON_VERSION"
}

run_as_user() {
  local user="$1"
  shift
  sudo -H -u "$user" "$@"
}

run_as_user_shell() {
  local user="$1"
  local command="$2"
  sudo -H -u "$user" bash -lc "$command"
}
