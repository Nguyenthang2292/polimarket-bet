#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"

require_root

install_packages() {
  if [ -f /etc/os-release ]; then
    # shellcheck disable=SC1091
    source /etc/os-release
  else
    die "/etc/os-release not found; unsupported OS"
  fi

  case "${ID:-}" in
    ubuntu|debian)
      apt-get update
      apt-get install -y git curl build-essential pkg-config ca-certificates
      if apt-cache show python3.12 >/dev/null 2>&1; then
        apt-get install -y python3.12 python3.12-venv python3.12-dev
      else
        warn "python3.12 apt package not available; uv will install managed Python $PYTHON_VERSION"
      fi
      ;;
    amzn|fedora|rhel|centos|rocky|almalinux)
      dnf update -y
      dnf install -y git gcc gcc-c++ make pkgconfig ca-certificates
      command -v curl >/dev/null 2>&1 || dnf install -y curl-minimal
      dnf install -y python3.12 python3.12-devel || warn "python3.12 rpm package not available; uv will install managed Python $PYTHON_VERSION"
      ;;
    *)
      die "unsupported OS ID=${ID:-unknown}; install git/curl/build tools/python3.12 manually"
      ;;
  esac
}

install_uv() {
  if command -v uv >/dev/null 2>&1 || [ -x /usr/local/bin/uv ]; then
    info "uv already installed"
    return
  fi

  info "installing uv"
  curl -LsSf https://astral.sh/uv/install.sh | sh
  if [ -x "$HOME/.local/bin/uv" ]; then
    install -m 0755 "$HOME/.local/bin/uv" /usr/local/bin/uv
  fi
  command -v uv >/dev/null 2>&1 || [ -x /usr/local/bin/uv ] || die "uv install failed"
}

ensure_users() {
  useradd --system --create-home --home-dir "$HERMES_HOME" --shell /bin/bash "$HERMES_USER" 2>/dev/null || true
  useradd --system --create-home --home-dir /home/"$POLIMARKET_USER" --shell /bin/bash "$POLIMARKET_USER" 2>/dev/null || true
  usermod -aG systemd-journal "$HERMES_USER" 2>/dev/null || true
  usermod -aG "$HERMES_USER" "$POLIMARKET_USER" 2>/dev/null || true
}

ensure_directories() {
  mkdir -p /opt
  chmod 755 /opt

  if [ -d "$APP_DIR" ]; then
    chown -R "$POLIMARKET_USER:$POLIMARKET_USER" "$APP_DIR"
    chmod 755 "$APP_DIR" || true
    [ -d "$APP_DIR/src" ] && chmod 755 "$APP_DIR/src" || true
    [ -d "$APP_DIR/src/hermes_skill" ] && chmod -R a+rX "$APP_DIR/src/hermes_skill" || true
  else
    warn "APP_DIR does not exist yet: $APP_DIR"
    warn "clone or sync the repo there, then run 02_setup_runtime.sh"
  fi
}

install_packages
install_uv
ensure_users
ensure_directories

PY_BIN="$(ensure_python)"
"$PY_BIN" --version
"$(find_uv)" --version
info "host bootstrap complete"
