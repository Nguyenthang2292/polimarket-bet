from __future__ import annotations

import asyncio
from unittest.mock import MagicMock, patch

import pytest

from src.live_trading.headless import (
    _REQUIRED_KEYS,
    _build_live_command_handlers,
    _drain_bus_loop,
    _resolve_gemini_key_string,
    _validate_env,
)


def test_resolve_gemini_key_string_prefers_gemini_api_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEYS", "k1,k2")
    monkeypatch.setenv("GEMINI_TEXT_API_KEYS", "legacy")
    monkeypatch.setenv("GEMINI_TEXT_API_KEY", "single")

    assert _resolve_gemini_key_string() == "k1,k2"


def test_validate_env_accepts_legacy_gemini_text_api_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in _REQUIRED_KEYS:
        monkeypatch.setenv(key, "dummy")
    monkeypatch.setenv("GEMINI_TEXT_API_KEYS", "k1,k2")

    _validate_env()


def test_validate_env_raises_when_missing_polymarket_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in _REQUIRED_KEYS:
        monkeypatch.setenv(key, "dummy")
    monkeypatch.delenv("POLYMARKET_API_SECRET", raising=False)
    monkeypatch.setenv("GEMINI_TEXT_API_KEY", "single")

    with pytest.raises(RuntimeError, match="POLYMARKET_API_SECRET"):
        _validate_env()


def test_drain_bus_loop_calls_drain_until_stop() -> None:
    bus = MagicMock()

    async def _run() -> None:
        stop_event = asyncio.Event()

        async def _stop_soon() -> None:
            await asyncio.sleep(0.05)
            stop_event.set()

        await asyncio.gather(
            _drain_bus_loop(bus, stop_event, interval=0.01),
            _stop_soon(),
        )

    asyncio.run(_run())
    assert bus.drain.call_count >= 3


def test_live_scan_now_command_resets_circuits_and_wakes_scan() -> None:
    runtime = MagicMock()
    runtime.trigger_scan_now.return_value = {
        "scan_enabled": True,
        "reset_providers": ["gemini", "grok"],
        "wake_signal_sent": True,
    }
    runtime._provider_circuit_snapshot.return_value = {"grok": {"open": False}, "gemini": {"open": False}}

    reply = _build_live_command_handlers(runtime)["scan_now"]([])

    runtime.trigger_scan_now.assert_called_once_with(reset_provider_circuits=True)
    assert "Manual scan triggered" in reply
    assert "GEMINI, GROK" in reply
    assert "scan wake signal: sent" in reply


def test_live_provider_reset_command_accepts_provider_arg() -> None:
    runtime = MagicMock()
    runtime.reset_provider_circuit.return_value = {"grok": object()}
    runtime._provider_circuit_snapshot.side_effect = [
        {"grok": {"open": True}, "gemini": {"open": False}},
        {"grok": {"open": False}, "gemini": {"open": False}},
    ]

    reply = _build_live_command_handlers(runtime)["provider_reset"](["grok"])

    runtime.reset_provider_circuit.assert_called_once_with("grok")
    assert "Provider circuit reset" in reply
    assert "GROK" in reply


def test_live_scan_now_command_shows_no_open_circuit_when_nothing_reset() -> None:
    runtime = MagicMock()
    runtime.trigger_scan_now.return_value = {
        "scan_enabled": True,
        "reset_providers": [],
        "wake_signal_sent": True,
    }
    runtime._provider_circuit_snapshot.return_value = {"grok": {"open": False}, "gemini": {"open": False}}

    reply = _build_live_command_handlers(runtime)["scan_now"]([])

    assert "Provider circuits reset: no open circuit" in reply


def test_live_provider_reset_command_shows_no_open_circuit_when_nothing_reset() -> None:
    runtime = MagicMock()
    runtime.reset_provider_circuit.return_value = {}
    runtime._provider_circuit_snapshot.side_effect = [
        {"grok": {"open": False}, "gemini": {"open": False}},
        {"grok": {"open": False}, "gemini": {"open": False}},
    ]

    reply = _build_live_command_handlers(runtime)["provider_reset"](["all"])

    assert "Reset: no open circuit" in reply


def test_main_starts_and_stops_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in _REQUIRED_KEYS:
        monkeypatch.setenv(key, "dummy")
    monkeypatch.setenv("GEMINI_TEXT_API_KEY", "single")

    mock_runtime = MagicMock()

    async def _run() -> None:
        import src.live_trading.headless as h

        stop_event = asyncio.Event()
        stop_event.set()

        with (
            patch.object(h, "_build_enrichment_service", return_value=object()),
            patch.object(h, "_build_dynamo_reader", return_value=None),
            patch.object(h, "_build_open_orders_fetcher", return_value=None),
            patch.object(h, "_install_signal_handlers"),
            patch.object(h.asyncio, "Event", side_effect=[stop_event]),
            patch("src.live_trading.runtime.LiveTradingRuntime", return_value=mock_runtime),
        ):
            await h.main()

    asyncio.run(_run())

    mock_runtime.start.assert_called_once()
    mock_runtime.set_scan_enabled.assert_called_once_with(True)
    mock_runtime.stop.assert_called_once()
