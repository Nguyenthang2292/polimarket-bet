#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=common.sh
. "$SCRIPT_DIR/common.sh"

require_root

START_BTC_AUTO="${START_BTC_AUTO:-0}"
ENABLE_BTC_AUTO_CONFIG="${ENABLE_BTC_AUTO_CONFIG:-0}"
START_ORCHESTRATOR="${START_ORCHESTRATOR:-0}"
START_LIVE_TRADING="${START_LIVE_TRADING:-1}"
START_POLIMARKET_AGENT="${START_POLIMARKET_AGENT:-1}"
BTC_ONLY_MODE="${BTC_ONLY_MODE:-0}"
BTC_ORCHESTRATED_MODE="${BTC_ORCHESTRATED_MODE:-0}"

usage() {
  cat <<'EOF'
Usage: sudo bash 05_start_services.sh [options]

Options:
  --all                 Start every installed service.
  --with-btc-auto       Also start btc-auto.service.
  --enable-btc-auto     Persist btc_auto.enabled=true before starting btc-auto.service.
  --btc-only            Start only Hermes support services and btc-auto; stop/disable live/multi-agent/orchestrator.
  --btc-orchestrated    Start Hermes support services, btc-auto, and hermes-orchestrator; stop/disable live/multi-agent.
  --with-orchestrator   Also start hermes-orchestrator.service.
  --no-agent            Do not start polimarket-agent.service.
  --no-live             Do not start live-trading.service.
  -h, --help            Show this help.
EOF
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --all)
      START_BTC_AUTO=1
      START_ORCHESTRATOR=1
      START_LIVE_TRADING=1
      ;;
    --with-btc-auto)
      START_BTC_AUTO=1
      ;;
    --enable-btc-auto)
      START_BTC_AUTO=1
      ENABLE_BTC_AUTO_CONFIG=1
      ;;
    --btc-only)
      BTC_ONLY_MODE=1
      START_BTC_AUTO=1
      ENABLE_BTC_AUTO_CONFIG=1
      START_LIVE_TRADING=0
      START_POLIMARKET_AGENT=0
      START_ORCHESTRATOR=0
      ;;
    --btc-orchestrated)
      BTC_ORCHESTRATED_MODE=1
      START_BTC_AUTO=1
      ENABLE_BTC_AUTO_CONFIG=1
      START_LIVE_TRADING=0
      START_POLIMARKET_AGENT=0
      START_ORCHESTRATOR=1
      ;;
    --with-orchestrator)
      START_ORCHESTRATOR=1
      ;;
    --no-agent)
      START_POLIMARKET_AGENT=0
      ;;
    --no-live)
      START_LIVE_TRADING=0
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      die "unknown option: $1"
      ;;
  esac
  shift
done

enable_btc_auto_config() {
  local python_bin="$APP_DIR/.venv/bin/python"
  local config_path="$APP_DIR/control_config.yaml"
  require_file "$python_bin"
  info "enabling btc_auto.enabled in $config_path"
  APP_DIR="$APP_DIR" "$python_bin" - <<'PY'
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, cast

import yaml

app_dir = Path(os.environ["APP_DIR"])
path = app_dir / "control_config.yaml"
payload: dict[str, Any] = {}
if path.exists():
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    if isinstance(loaded, dict):
        payload = cast(dict[str, Any], loaded)
btc_auto = payload.get("btc_auto")
if not isinstance(btc_auto, dict):
    btc_auto = {}
payload["btc_auto"] = btc_auto
btc_auto["enabled"] = True
path.write_text(
    yaml.safe_dump(payload, default_flow_style=False, allow_unicode=True, sort_keys=False),
    encoding="utf-8",
)
PY
  chown "$POLIMARKET_USER:$POLIMARKET_USER" "$config_path" || true
}

if [ "$ENABLE_BTC_AUTO_CONFIG" = "1" ]; then
  enable_btc_auto_config
fi

if [ "$BTC_ONLY_MODE" = "1" ]; then
  info "stopping and disabling non-btc trading services"
  systemctl stop live-trading.service polimarket-agent.service hermes-orchestrator.service || true
  systemctl disable live-trading.service polimarket-agent.service hermes-orchestrator.service || true
fi

if [ "$BTC_ORCHESTRATED_MODE" = "1" ]; then
  info "stopping and disabling non-btc trading services; enabling btc orchestrator"
  systemctl stop live-trading.service polimarket-agent.service || true
  systemctl disable live-trading.service polimarket-agent.service || true
  systemctl enable hermes.service hermes-log-monitor.service btc-auto.service hermes-orchestrator.service
fi

SERVICES=(hermes.service hermes-log-monitor.service)

if [ "$START_POLIMARKET_AGENT" = "1" ]; then
  SERVICES+=(polimarket-agent.service)
fi
if [ "$START_LIVE_TRADING" = "1" ]; then
  SERVICES+=(live-trading.service)
fi
if [ "$START_BTC_AUTO" = "1" ]; then
  SERVICES+=(btc-auto.service)
fi
if [ "$START_ORCHESTRATOR" = "1" ]; then
  SERVICES+=(hermes-orchestrator.service)
fi

info "starting services: ${SERVICES[*]}"
systemctl start "${SERVICES[@]}"

if [ "$ENABLE_BTC_AUTO_CONFIG" = "1" ]; then
  info "restarting btc-auto.service so btc_auto.enabled is applied"
  systemctl restart btc-auto.service
fi

sleep 5
info "service states"
for service in "${SERVICES[@]}"; do
  printf '\n== %s ==\n' "$service"
  systemctl --no-pager --full status "$service" || true
done

info "start sequence complete"
