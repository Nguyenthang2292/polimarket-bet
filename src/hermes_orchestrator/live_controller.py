from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any

from src.multi_agent.live_control_client import (
    LiveControlClient,
    LiveControlResult,
    DEFAULT_CONTROL_SOCKET,
)


@dataclass(frozen=True)
class LiveApplyResult:
    ok: bool
    messages: list[str] = field(default_factory=list)
    failed_actions: list[str] = field(default_factory=list)


class LiveTradingController:
    def __init__(self, *, socket_path: str | None = None, timeout_sec: float = 5.0) -> None:
        socket_path_value: str | None = (
            socket_path if socket_path is not None else os.getenv("LIVE_TRADING_CONTROL_SOCKET_PATH")
        )
        if socket_path_value is None or not str(socket_path_value).strip():
            socket_path_value = DEFAULT_CONTROL_SOCKET

        self._client = LiveControlClient(
            socket_path=socket_path_value,
            timeout_sec=timeout_sec,
        )

    def status(self) -> LiveControlResult:
        return self._client.call(
            action="status_full",
            actor={"source": "hermes-orchestrator"},
        )

    def apply_patch(self, patch: dict[str, Any]) -> LiveApplyResult:
        live_patch = patch.get("live_trade")
        if isinstance(live_patch, dict):
            patch = {**patch, **live_patch}

        calls: list[tuple[str, list[str], str]] = []

        if "fast_scan_enabled" in patch:
            calls.append(
                (
                    "prefilter",
                    ["on" if bool(patch["fast_scan_enabled"]) else "off"],
                    "fast_scan_enabled",
                )
            )
        if "tp_pos_enabled" in patch:
            calls.append(
                (
                    "take_profit",
                    ["on" if bool(patch["tp_pos_enabled"]) else "off"],
                    "tp_pos_enabled",
                )
            )
        if "order_max_usdc" in patch:
            calls.append(("order_cap", [str(float(patch["order_max_usdc"]))], "order_max_usdc"))

        messages: list[str] = []
        failed: list[str] = []
        for action, args_list, field_name in calls:
            result = self._client.call(
                action=action,
                args_list=args_list,
                actor={"source": "hermes-orchestrator", "field": field_name},
            )
            messages.append(result.message)
            if not result.ok:
                failed.append(action)

        return LiveApplyResult(ok=not failed, messages=messages, failed_actions=failed)
