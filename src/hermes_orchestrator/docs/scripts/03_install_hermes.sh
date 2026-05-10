#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=common.sh
. "$SCRIPT_DIR/common.sh"

require_root
require_dir "$APP_DIR"
require_file "$APP_DIR/src/hermes_skill/polymarket_bot_manager/SKILL.md"
require_file "$APP_DIR/src/hermes_plugin/polimarket_live/plugin.yaml"
require_file "$APP_DIR/src/hermes_plugin/polimarket_live/__init__.py"

HERMES_REPO_URL="${HERMES_REPO_URL:-https://github.com/nousresearch/hermes-agent}"
HERMES_REF="${HERMES_REF:-}"
UV_BIN="$(find_uv)"
PY_BIN="$(ensure_python)"

if ! id "$HERMES_USER" >/dev/null 2>&1; then
  info "creating user $HERMES_USER"
  useradd --system --create-home --shell /bin/bash "$HERMES_USER"
fi

install -d -o "$HERMES_USER" -g "$HERMES_USER" -m 755 "$HERMES_HOME"

if [ ! -d "$HERMES_AGENT_DIR/.git" ]; then
  info "cloning Hermes agent into $HERMES_AGENT_DIR"
  run_as_user "$HERMES_USER" git clone "$HERMES_REPO_URL" "$HERMES_AGENT_DIR"
else
  info "updating existing Hermes agent checkout"
  run_as_user_shell "$HERMES_USER" "cd '$HERMES_AGENT_DIR' && git fetch --all --tags --prune"
fi

if [ -n "$HERMES_REF" ]; then
  info "checking out Hermes ref $HERMES_REF"
  run_as_user_shell "$HERMES_USER" "cd '$HERMES_AGENT_DIR' && git checkout '$HERMES_REF'"
fi

info "installing Hermes runtime"
run_as_user_shell "$HERMES_USER" "cd '$HERMES_AGENT_DIR' && if [ ! -d .venv ]; then '$UV_BIN' venv --python '$PY_BIN' .venv; fi && '$UV_BIN' sync"
run_as_user_shell "$HERMES_USER" "cd '$HERMES_AGENT_DIR' && '$UV_BIN' pip install 'python-telegram-bot>=21,<23'"

info "patching Hermes gateway status labels"
run_as_user_shell "$HERMES_USER" "cd '$HERMES_AGENT_DIR' && '$HERMES_AGENT_DIR/.venv/bin/python' - <<'PY'
from pathlib import Path

path = Path('gateway/run.py')
text = path.read_text(encoding='utf-8')
old = '            f\"**Agent Running:** {\\'Yes ⚡\\' if is_running else \\'No\\'}\",'
new = '            f\"**Active LLM Turn:** {\\'Yes ⚡\\' if is_running else \\'No (idle)\\'}\",'
if old in text:
    path.write_text(text.replace(old, new), encoding='utf-8')
elif new not in text:
    raise SystemExit('Hermes status label pattern not found')
print('Hermes gateway status label patched')
PY"

info "installing Hermes config"
install -d -o "$HERMES_USER" -g "$HERMES_USER" -m 700 "$HERMES_HOME/.hermes"
install -d -o "$HERMES_USER" -g "$HERMES_USER" -m 755 "$HERMES_HOME/.hermes/plugins/polimarket-live"
install -o "$HERMES_USER" -g "$HERMES_USER" -m 644 \
  "$APP_DIR/src/hermes_plugin/polimarket_live/plugin.yaml" \
  "$HERMES_HOME/.hermes/plugins/polimarket-live/plugin.yaml"
install -o "$HERMES_USER" -g "$HERMES_USER" -m 644 \
  "$APP_DIR/src/hermes_plugin/polimarket_live/__init__.py" \
  "$HERMES_HOME/.hermes/plugins/polimarket-live/__init__.py"
cat >"$HERMES_HOME/.hermes/config.yaml" <<EOF
database:
  url: sqlite:///$HERMES_HOME/.hermes/hermes.db
logging:
  level: INFO
plugins:
  enabled:
    - polimarket-live
skills:
  external_dirs:
    - $APP_DIR/src/hermes_skill
  platform_disabled:
    telegram: []
telegram:
  enabled: true
EOF
chown "$HERMES_USER:$HERMES_USER" "$HERMES_HOME/.hermes/config.yaml"
chmod 600 "$HERMES_HOME/.hermes/config.yaml"

if [ ! -f "$HERMES_HOME/.hermes/.env" ]; then
  info "creating Hermes env template at $HERMES_HOME/.hermes/.env"
  HERMES_TOKEN="${HERMES_TELEGRAM_BOT_TOKEN:-$(read_env_value "$APP_DIR/.env" HERMES_TELEGRAM_BOT_TOKEN)}"
  HERMES_TOKEN="${HERMES_TOKEN:-$(read_env_value "$APP_DIR/.env" TELEGRAM_BOT_TOKEN)}"
  HERMES_ALLOWED_USERS="${TELEGRAM_ALLOWED_USERS:-$(read_env_value "$APP_DIR/.env" TELEGRAM_ALLOWED_USERS)}"
  HERMES_ALLOWED_USERS="${HERMES_ALLOWED_USERS:-$(read_env_value "$APP_DIR/.env" TELEGRAM_CHAT_ID)}"
  cat >"$HERMES_HOME/.hermes/.env" <<EOF
TELEGRAM_BOT_TOKEN=${HERMES_TOKEN:-<set-hermes-telegram-bot-token>}
TELEGRAM_ALLOWED_USERS=${HERMES_ALLOWED_USERS:-<set-operator-telegram-user-id>}
HERMES_SUMMARY_INTERVAL_MIN=${HERMES_SUMMARY_INTERVAL_MIN:-15}
LOG_LEVEL=${HERMES_LOG_LEVEL:-INFO}
EOF
else
  info "Hermes env already exists; preserving existing secrets"
fi

ensure_env_value() {
  local file="$1"
  local key="$2"
  local value="$3"
  if ! grep -qE "^${key}=" "$file"; then
    printf '%s=%s\n' "$key" "$value" >>"$file"
  fi
}

ensure_env_value "$HERMES_HOME/.hermes/.env" "POLIMARKET_APP_DIR" "$APP_DIR"
ensure_env_value "$HERMES_HOME/.hermes/.env" "POLIMARKET_APP_PYTHON" "$APP_DIR/.venv/bin/python"
ensure_env_value "$HERMES_HOME/.hermes/.env" "CONTROL_CONFIG_PATH" "$APP_DIR/control_config.yaml"
ensure_env_value "$HERMES_HOME/.hermes/.env" "LIVE_TRADING_CONTROL_SOCKET_PATH" "/run/polimarket/live-trading-control.sock"
chown "$HERMES_USER:$HERMES_USER" "$HERMES_HOME/.hermes/.env"
chmod 600 "$HERMES_HOME/.hermes/.env"

info "ensuring Hermes can read bot-manager skill files"
chmod o+rx \
  "$APP_DIR" \
  "$APP_DIR/src" \
  "$APP_DIR/src/hermes_skill" \
  "$APP_DIR/src/hermes_skill/polymarket_bot_manager" \
  "$APP_DIR/src/hermes_skill/polymarket_bot_manager/scripts" || true
chmod o+r "$APP_DIR/src/hermes_skill/polymarket_bot_manager/SKILL.md" "$APP_DIR/src/hermes_skill/polymarket_bot_manager/scripts/"*.py || true

if [ -x "$HERMES_AGENT_DIR/.venv/bin/python" ]; then
  info "pruning Telegram skill menu to project commands"
  HERMES_TELEGRAM_ALLOWED_SKILLS="${HERMES_TELEGRAM_ALLOWED_SKILLS:-polymarket-bot-manager}"
  run_as_user_shell "$HERMES_USER" "cd '$HERMES_AGENT_DIR' && HERMES_HOME='$HERMES_HOME/.hermes' HERMES_TELEGRAM_ALLOWED_SKILLS='$HERMES_TELEGRAM_ALLOWED_SKILLS' '$HERMES_AGENT_DIR/.venv/bin/python' - <<'PY'
from pathlib import Path
import os

import yaml

from agent.skill_commands import scan_skill_commands

config_path = Path(os.environ['HERMES_HOME']) / 'config.yaml'
cfg = yaml.safe_load(config_path.read_text(encoding='utf-8')) or {}
if not isinstance(cfg, dict):
    cfg = {}
skills_cfg = cfg.setdefault('skills', {})
if not isinstance(skills_cfg, dict):
    skills_cfg = {}
    cfg['skills'] = skills_cfg
platform_disabled = skills_cfg.setdefault('platform_disabled', {})
if not isinstance(platform_disabled, dict):
    platform_disabled = {}
    skills_cfg['platform_disabled'] = platform_disabled

allowed = {
    item.strip()
    for item in os.environ.get('HERMES_TELEGRAM_ALLOWED_SKILLS', '').split(',')
    if item.strip()
}
skill_cmds = scan_skill_commands()
skill_names = {
    str(info.get('name') or '').strip()
    for info in skill_cmds.values()
    if str(info.get('name') or '').strip()
}
platform_disabled['telegram'] = sorted(name for name in skill_names if name not in allowed)
config_path.write_text(
    yaml.safe_dump(cfg, default_flow_style=False, allow_unicode=True, sort_keys=False),
    encoding='utf-8',
)
print(
    'Telegram skill menu allowed='
    + ','.join(sorted(allowed))
    + f' disabled_count={len(platform_disabled[\"telegram\"])}'
)
PY"
fi

if [ -x "$HERMES_AGENT_DIR/.venv/bin/hermes" ]; then
  run_as_user "$HERMES_USER" "$HERMES_AGENT_DIR/.venv/bin/hermes" --help >/dev/null || warn "Hermes CLI help check failed"
  info "checking Hermes skill and native /live discovery"
  run_as_user_shell "$HERMES_USER" "cd '$HERMES_AGENT_DIR' && HERMES_HOME='$HERMES_HOME/.hermes' POLIMARKET_APP_DIR='$APP_DIR' POLIMARKET_APP_PYTHON='$APP_DIR/.venv/bin/python' '$HERMES_AGENT_DIR/.venv/bin/python' - <<'PY'
from pathlib import Path

from agent.skill_commands import get_skill_commands, resolve_skill_command_key
from hermes_cli.config import load_config
from hermes_cli.plugins import get_plugin_commands

app_skill_dir = Path('$APP_DIR/src/hermes_skill').resolve()
cfg = load_config()
external_dirs = cfg.get('skills', {}).get('external_dirs', [])
resolved_external_dirs = {str(Path(item).expanduser().resolve()) for item in external_dirs}
if str(app_skill_dir) not in resolved_external_dirs:
    raise SystemExit(f'missing skills.external_dirs entry: {app_skill_dir}')

skill_cmds = get_skill_commands()
if resolve_skill_command_key('polymarket-bot-manager') is None:
    raise SystemExit(f'polymarket-bot-manager skill not discoverable; commands={sorted(skill_cmds)}')

plugin_commands = get_plugin_commands()
if 'live' not in plugin_commands:
    raise SystemExit(f'native /live plugin command not discoverable; commands={sorted(plugin_commands)}')

print('Hermes skill/native command discovery ok')
PY"
else
  warn "Hermes CLI not found at $HERMES_AGENT_DIR/.venv/bin/hermes"
fi

info "Hermes install complete"
