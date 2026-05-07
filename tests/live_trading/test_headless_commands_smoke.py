from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from src.live_trading.headless_commands import _build_live_command_handlers


def test_build_live_command_handlers_exposes_expected_commands_smoke() -> None:
    runtime = MagicMock()
    handlers = _build_live_command_handlers(runtime)

    for command in ("scan_now", "provider_reset", "status", "balance", "prefilter", "take_profit", "order_cap", "help"):
        assert command in handlers
        assert callable(handlers[command])


def test_prefilter_toggle_command_persists_smoke(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = MagicMock()
    monkeypatch.setattr("src.live_trading.headless_commands._write_control_config_patch", lambda _patch: True)

    reply = _build_live_command_handlers(runtime)["prefilter"](["on"])

    assert "Pre-filter (FastScanner)" in reply
    assert "Set: on" in reply
