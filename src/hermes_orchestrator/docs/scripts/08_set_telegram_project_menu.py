#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


PROJECT_COMMANDS = [
    {"command": "live", "description": "Live trading control"},
    {"command": "polymarket_bot_manager", "description": "Manage Polymarket services"},
    {"command": "status", "description": "Hermes status"},
    {"command": "help", "description": "Hermes help"},
]


def _read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except PermissionError:
        return values
    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def _post_api(token: str, method: str, payload: dict[str, Any]) -> dict[str, Any]:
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


def _get_token() -> str:
    env_paths = [
        Path(os.getenv("HERMES_HOME", "/home/hermes/.hermes")) / ".env",
        Path(os.getenv("POLIMARKET_APP_DIR", "/opt/polimarket-bet")) / ".env",
    ]
    merged: dict[str, str] = {}
    for path in env_paths:
        merged.update(_read_env_file(path))
    return (
        os.getenv("TELEGRAM_BOT_TOKEN")
        or merged.get("TELEGRAM_BOT_TOKEN")
        or merged.get("HERMES_TELEGRAM_BOT_TOKEN")
        or ""
    ).strip()


def _chat_scopes() -> list[dict[str, Any]]:
    raw = os.getenv("TELEGRAM_ALLOWED_USERS", "")
    if not raw:
        env_values = _read_env_file(Path(os.getenv("HERMES_HOME", "/home/hermes/.hermes")) / ".env")
        raw = env_values.get("TELEGRAM_ALLOWED_USERS", "")

    scopes: list[dict[str, Any]] = []
    for part in raw.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            scopes.append({"type": "chat", "chat_id": int(part)})
        except ValueError:
            continue
    return scopes


def main() -> None:
    token = _get_token()
    if not token:
        raise SystemExit("TELEGRAM_BOT_TOKEN is not configured")

    # Remove higher-priority stale scopes so Telegram falls back to the curated
    # default project menu.
    stale_scopes: list[dict[str, Any]] = [
        {"type": "all_private_chats"},
        {"type": "all_group_chats"},
        {"type": "all_chat_administrators"},
        *_chat_scopes(),
    ]
    for scope in stale_scopes:
        _post_api(token, "deleteMyCommands", {"scope": scope})

    result = _post_api(token, "setMyCommands", {"commands": PROJECT_COMMANDS})
    if not result.get("ok"):
        raise SystemExit(f"setMyCommands failed: {result}")
    print(f"Telegram project command menu set: {', '.join(item['command'] for item in PROJECT_COMMANDS)}")


if __name__ == "__main__":
    main()
