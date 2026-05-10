#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=common.sh
. "$SCRIPT_DIR/common.sh"

require_root
require_dir "$APP_DIR"
require_file "$APP_DIR/.env"
require_file "$APP_DIR/src/hermes_skill/polymarket_bot_manager/SKILL.md"

APP_PYTHON="$APP_DIR/.venv/bin/python"
if [ ! -x "$APP_PYTHON" ]; then
  die "missing app Python at $APP_PYTHON; run 02_setup_runtime.sh first"
fi

info "checking application imports"
run_as_user_shell "$POLIMARKET_USER" "cd '$APP_DIR' && '$APP_PYTHON' - <<'PY'
from py_clob_client_v2.client import ClobClient
from google import genai
from dotenv import load_dotenv

from src.hermes_orchestrator.data_collector import build_dynamo_reader_from_env
from src.hermes_orchestrator import HermesOrchestrator

load_dotenv('$APP_DIR/.env')
print('python imports ok')
PY"

info "checking Hermes skill status command"
if id "$HERMES_USER" >/dev/null 2>&1; then
  if [ -x "$HERMES_AGENT_DIR/.venv/bin/python" ]; then
    run_as_user_shell "$HERMES_USER" "cd '$HERMES_AGENT_DIR' && HERMES_HOME='$HERMES_HOME/.hermes' POLIMARKET_APP_DIR='$APP_DIR' POLIMARKET_APP_PYTHON='$APP_PYTHON' '$HERMES_AGENT_DIR/.venv/bin/python' - <<'PY'
from pathlib import Path

from agent.skill_commands import get_skill_commands, resolve_skill_command_key
from hermes_cli.config import load_config
from hermes_cli.commands import telegram_menu_commands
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

handler = plugin_commands['live']['handler']
help_text = handler('help')
if '/live status' not in str(help_text):
    raise SystemExit('native /live handler did not return expected help text')

menu_commands, hidden_count = telegram_menu_commands(max_commands=100)
menu_names = {name for name, _description in menu_commands}
required_menu_names = {'live', 'polymarket_bot_manager'}
missing_menu_names = sorted(required_menu_names - menu_names)
if missing_menu_names:
    raise SystemExit(f'Telegram menu missing project commands: {missing_menu_names}')
forbidden_prefixes = ('github',)
forbidden_names = {'godmode'}
unexpected = sorted(
    name
    for name in menu_names
    if name in forbidden_names or any(name.startswith(prefix) for prefix in forbidden_prefixes)
)
if unexpected:
    raise SystemExit(f'Telegram menu still contains non-project commands: {unexpected}')

print('Hermes skill/native /live discovery ok')
print(f'Telegram project menu ok commands={len(menu_commands)} hidden={hidden_count}')
PY"
  else
    warn "Hermes Python not found at $HERMES_AGENT_DIR/.venv/bin/python"
  fi
  run_as_user "$HERMES_USER" "$APP_PYTHON" "$APP_DIR/src/hermes_skill/polymarket_bot_manager/scripts/botctl.py" status || warn "botctl status failed"
  if [ -S /run/polimarket/live-trading-control.sock ]; then
    run_as_user_shell "$HERMES_USER" "cd '$HERMES_AGENT_DIR' && HERMES_HOME='$HERMES_HOME/.hermes' POLIMARKET_APP_DIR='$APP_DIR' POLIMARKET_APP_PYTHON='$APP_PYTHON' '$HERMES_AGENT_DIR/.venv/bin/python' - <<'PY'
from hermes_cli.plugins import get_plugin_commands

handler = get_plugin_commands()['live']['handler']
print(handler('status'))
PY" || warn "native /live status failed"
    run_as_user "$HERMES_USER" "$APP_PYTHON" "$APP_DIR/src/hermes_skill/polymarket_bot_manager/scripts/livectl.py" status || warn "livectl status failed"
  else
    warn "live trading control socket is not present"
  fi
else
  warn "Hermes user does not exist"
fi

info "checking btc_auto config"
run_as_user_shell "$POLIMARKET_USER" "cd '$APP_DIR' && '$APP_PYTHON' - <<'PY'
from pathlib import Path

import yaml

path = Path('control_config.yaml')
payload = yaml.safe_load(path.read_text(encoding='utf-8')) if path.exists() else {}
btc_auto = payload.get('btc_auto') if isinstance(payload, dict) else None
enabled = bool(btc_auto.get('enabled')) if isinstance(btc_auto, dict) else False
print(f'btc_auto.enabled={enabled}')
PY"

info "checking sudoers syntax"
visudo -c

info "checking service install state"
SERVICES=(
  hermes.service
  hermes-log-monitor.service
  btc-auto.service
  live-trading.service
  polimarket-agent.service
  hermes-orchestrator.service
)

for service in "${SERVICES[@]}"; do
  printf '\n== %s ==\n' "$service"
  systemctl is-enabled "$service" || true
  systemctl is-active "$service" || true
done

printf '\n== failed units ==\n'
systemctl --failed --no-pager || true

printf '\n== disk ==\n'
df -h "$APP_DIR" /

info "deploy verification complete"
