from __future__ import annotations

from typing import Any


def build_runtime_bot_commands() -> list[dict[str, str]]:
    return [
        {"command": "help", "description": "Full command help"},
        {"command": "status", "description": "Wallet copy status"},
        {"command": "pause", "description": "Pause wallet copy"},
        {"command": "resume", "description": "Resume wallet copy"},
        {"command": "mode", "description": "Set mode: balanced or aggressive"},
        {"command": "kill", "description": "Close open positions and pause"},
        {"command": "restart", "description": "Restart runtime"},
        {"command": "live", "description": "Live trading runtime controls"},
        {"command": "agents", "description": "Multi-agent commands"},
        {"command": "ensemble", "description": "Ensemble status and history"},
    ]


def build_sidecar_bot_commands() -> list[dict[str, str]]:
    return [
        {"command": "help", "description": "Read-only command help"},
        {"command": "status", "description": "Sidecar status"},
        {"command": "agents", "description": "Multi-agent status"},
        {"command": "ensemble", "description": "Ensemble status"},
    ]


def build_set_my_commands_payload(
    commands: list[dict[str, str]],
    *,
    scope_chat_id: int | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {"commands": list(commands)}
    if scope_chat_id is not None:
        payload["scope"] = {"type": "chat", "chat_id": int(scope_chat_id)}
    return payload
