#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=common.sh
. "$SCRIPT_DIR/common.sh"

require_root

APP_ENV="$APP_DIR/.env"
HERMES_ENV="$HERMES_HOME/.hermes/.env"

info "clearing Telegram bot command menus from configured bot tokens"

APP_ENV="$APP_ENV" HERMES_ENV="$HERMES_ENV" python3 - <<'PY'
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip().strip('"').strip("'")
        values[key.strip()] = value
    return values


def post_api(token: str, method: str, payload: dict[str, Any]) -> dict[str, Any]:
    data = urllib.parse.urlencode(
        {
            key: json.dumps(value) if isinstance(value, (dict, list)) else str(value)
            for key, value in payload.items()
        }
    ).encode("utf-8")
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/{method}",
        data=data,
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.loads(response.read().decode("utf-8"))


def get_api(token: str, method: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    query = ""
    if payload:
        query = "?" + urllib.parse.urlencode(
            {
                key: json.dumps(value) if isinstance(value, (dict, list)) else str(value)
                for key, value in payload.items()
            }
        )
    with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/{method}{query}", timeout=20) as response:
        return json.loads(response.read().decode("utf-8"))


app_env = read_env(Path(os.environ["APP_ENV"]))
hermes_env = read_env(Path(os.environ["HERMES_ENV"]))

token_candidates = [
    hermes_env.get("TELEGRAM_BOT_TOKEN", ""),
    app_env.get("HERMES_TELEGRAM_BOT_TOKEN", ""),
    app_env.get("TELEGRAM_BOT_TOKEN", ""),
]
tokens: list[str] = []
for token in token_candidates:
    token = token.strip()
    if token and token not in tokens:
        tokens.append(token)

chat_candidates = [
    hermes_env.get("TELEGRAM_ALLOWED_USERS", ""),
    app_env.get("TELEGRAM_ALLOWED_USERS", ""),
    app_env.get("TELEGRAM_CHAT_ID", ""),
]
chat_ids: list[int] = []
for value in chat_candidates:
    for part in str(value or "").replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            chat_id = int(part)
        except ValueError:
            continue
        if chat_id not in chat_ids:
            chat_ids.append(chat_id)

if not tokens:
    raise SystemExit("no TELEGRAM_BOT_TOKEN/HERMES_TELEGRAM_BOT_TOKEN found")

base_scopes: list[dict[str, Any] | None] = [
    None,
    {"type": "all_private_chats"},
    {"type": "all_group_chats"},
    {"type": "all_chat_administrators"},
]
scopes = base_scopes + [{"type": "chat", "chat_id": chat_id} for chat_id in chat_ids]

for token in tokens:
    try:
        me = get_api(token, "getMe")
        username = me.get("result", {}).get("username", "unknown")
    except Exception as exc:
        print(f"[WARN] getMe failed for one configured token: {exc}")
        continue

    print(f"[INFO] clearing commands for bot @{username}")
    for scope in scopes:
        payload: dict[str, Any] = {}
        label = "default"
        if scope is not None:
            payload["scope"] = scope
            label = str(scope)
        try:
            result = post_api(token, "deleteMyCommands", payload)
            ok = bool(result.get("ok"))
            print(f"[INFO] deleteMyCommands scope={label} ok={ok}")
        except Exception as exc:
            print(f"[WARN] deleteMyCommands scope={label} failed: {exc}")

    for scope in scopes:
        payload = {}
        label = "default"
        if scope is not None:
            payload = {"scope": scope}
            label = str(scope)
        try:
            remaining = get_api(token, "getMyCommands", payload).get("result", [])
            print(f"[INFO] remaining commands for @{username} scope={label}: {len(remaining)}")
        except Exception as exc:
            print(f"[WARN] getMyCommands failed for @{username} scope={label}: {exc}")
PY

info "Telegram bot command menu cleanup complete"
