from __future__ import annotations

import asyncio
from typing import Any


def _build_live_command_handlers(runtime: Any, tp_position_service: Any | None = None) -> dict[str, Any]:
    """Legacy shim for tests. Use LiveControlServer instead."""
    from src.live_trading.headless_mod.control import LiveControlServer
    server = LiveControlServer(runtime, tp_position_service)
    return server._handlers


def _write_control_config_patch(patch: dict[str, Any]) -> bool:
    from src.live_trading.headless_mod.config import _write_control_config_patch as _impl
    return _impl(patch)


def _load_control_config_payload() -> dict[str, Any]:
    from src.live_trading.headless_mod.config import _load_control_config_payload as _impl
    return _impl()
