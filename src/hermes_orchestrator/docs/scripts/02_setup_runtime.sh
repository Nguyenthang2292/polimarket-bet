#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"

require_root
require_dir "$APP_DIR"
require_file "$APP_DIR/pyproject.toml"

UV_BIN="$(find_uv)"
PY_BIN="$(ensure_python)"
EC2_MINIMAL_DEPS="${EC2_MINIMAL_DEPS:-1}"
INSTALL_PLAYWRIGHT_BROWSERS="${INSTALL_PLAYWRIGHT_BROWSERS:-0}"

info "setting permissions for $APP_DIR"
chown -R "$POLIMARKET_USER:$POLIMARKET_USER" "$APP_DIR"
chmod 755 /opt "$APP_DIR" "$APP_DIR/src"
if [ -d "$APP_DIR/src/hermes_skill" ]; then
  chmod -R a+rX "$APP_DIR/src/hermes_skill"
fi

if [ ! -f "$APP_DIR/.env" ]; then
  info "creating empty runtime .env; fill secrets before starting services"
  install -o "$POLIMARKET_USER" -g "$POLIMARKET_USER" -m 600 /dev/null "$APP_DIR/.env"
else
  chown "$POLIMARKET_USER:$POLIMARKET_USER" "$APP_DIR/.env"
  chmod 600 "$APP_DIR/.env"
fi

install -d -o "$POLIMARKET_USER" -g "$POLIMARKET_USER" -m 755 "$APP_DIR/runtime"

info "creating/updating runtime venv"
if [ ! -x "$APP_DIR/.venv/bin/python" ]; then
  run_as_user "$POLIMARKET_USER" "$UV_BIN" venv --clear --seed --python "$PY_BIN" "$APP_DIR/.venv"
else
  info "runtime venv already exists"
fi

if [ "$EC2_MINIMAL_DEPS" = "1" ]; then
  info "installing minimal EC2 runtime dependencies"
  run_as_user_shell "$POLIMARKET_USER" "cd '$APP_DIR' && '$APP_DIR/.venv/bin/python' -m pip install --no-cache-dir --upgrade pip setuptools wheel"
  run_as_user_shell "$POLIMARKET_USER" "cd '$APP_DIR' && '$APP_DIR/.venv/bin/python' -m pip install --no-cache-dir --no-deps -e '$APP_DIR'"
  run_as_user_shell "$POLIMARKET_USER" "cd '$APP_DIR' && '$APP_DIR/.venv/bin/python' -m pip install --no-cache-dir \
    aiohttp \
    beautifulsoup4 \
    boto3 \
    cairosvg \
    ccxt \
    chardet \
    cryptography \
    eacal \
    eth-account \
    feedparser \
    google \
    google-genai \
    google-generativeai \
    httpx \
    numpy \
    openai \
    pandas \
    pillow \
    playwright \
    py-clob-client-v2 \
    pydantic \
    pydantic-settings \
    pyarrow \
    pymupdf \
    pypdf \
    PyYAML \
    requests \
    rich \
    selenium \
    structlog \
    tenacity \
    webdriver-manager \
    websockets"
else
  run_as_user_shell "$POLIMARKET_USER" "cd '$APP_DIR' && '$UV_BIN' sync"
fi

if [ "$INSTALL_PLAYWRIGHT_BROWSERS" = "1" ]; then
  info "installing Playwright Chromium browser runtime"
  if [ -f /etc/os-release ]; then
    # shellcheck disable=SC1091
    . /etc/os-release
    case "${ID:-}" in
      amzn|fedora|rhel|centos|rocky|almalinux)
        dnf install -y \
          alsa-lib \
          atk \
          cups-libs \
          gtk3 \
          libXcomposite \
          libXdamage \
          libXrandr \
          libgbm \
          pango \
          xorg-x11-server-Xvfb || warn "browser OS dependency install reported warnings"
        ;;
    esac
  fi
  run_as_user_shell "$POLIMARKET_USER" "cd '$APP_DIR' && HOME='/home/$POLIMARKET_USER' '$APP_DIR/.venv/bin/python' -m playwright install chromium"
fi

info "verifying critical Python imports"
if ! run_as_user_shell "$POLIMARKET_USER" "cd '$APP_DIR' && '$APP_DIR/.venv/bin/python' - <<'PY'
from py_clob_client_v2.client import ClobClient
from google import genai
import boto3
import httpx
from dotenv import load_dotenv
print('runtime dependencies ok')
PY"; then
  warn "critical imports failed; installing fallback packages with pip"
  run_as_user "$POLIMARKET_USER" "$APP_DIR/.venv/bin/python" -m pip install \
    py-clob-client-v2 google-genai httpx boto3 python-dotenv
fi

run_as_user_shell "$POLIMARKET_USER" "cd '$APP_DIR' && '$APP_DIR/.venv/bin/python' - <<'PY'
from py_clob_client_v2.client import ClobClient
from google import genai
import httpx
print('runtime import verification passed')
PY"

info "runtime setup complete"
