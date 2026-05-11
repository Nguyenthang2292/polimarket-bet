from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace

from src.hermes_orchestrator.config_writer import ConfigWriter
from src.hermes_orchestrator.gemini_reasoner import GeminiReasoner
from src.hermes_orchestrator.hard_limit_validator import HardLimitValidator
from src.hermes_orchestrator.live_controller import LiveTradingController
from src.multi_agent.live_control_client import LiveControlResult


def _config() -> dict[str, object]:
    return {
        "risk_profile": "balanced",
        "fast_scan_enabled": True,
        "tp_pos_enabled": False,
        "order_max_usdc": 5.0,
        "max_concurrent_live_orders": 3,
    }


def test_live_trading_validator_accepts_hot_patch_without_restart() -> None:
    result = HardLimitValidator(
        _config(),
        balance_usdc=100.0,
        target="live_trading",
    ).validate({"fast_scan_enabled": False, "tp_pos_enabled": True, "order_max_usdc": 2.0})

    assert result.valid
    assert not result.requires_restart


def test_live_trading_validator_rejects_low_balance_order_cap_above_one() -> None:
    result = HardLimitValidator(
        _config(),
        balance_usdc=10.0,
        target="live_trading",
    ).validate({"order_max_usdc": 2.0})

    assert not result.valid
    assert any("order_max_usdc must be <= 1" in item for item in result.violations)


def test_live_trading_validator_marks_restart_fields() -> None:
    result = HardLimitValidator(
        _config(),
        balance_usdc=100.0,
        target="live_trading",
    ).validate({"risk_profile": "light", "max_concurrent_live_orders": 2})

    assert result.valid
    assert result.requires_restart


def test_live_trading_validator_accepts_grouped_patch() -> None:
    result = HardLimitValidator(
        {"live_trade": _config()},
        balance_usdc=100.0,
        target="live_trading",
    ).validate({"live_trade": {"fast_scan_enabled": False, "order_max_usdc": 2.0}})

    assert result.valid
    assert not result.requires_restart


def test_live_trading_validator_uses_grouped_current_cap() -> None:
    result = HardLimitValidator(
        {
            "live_trade": {
                "execution": {
                    "order_max_usdc": 1.0,
                    "max_concurrent_live_orders": 1,
                },
            },
        },
        balance_usdc=100.0,
        target="live_trading",
    ).validate({"order_max_usdc": 2.0, "max_concurrent_live_orders": 2})

    assert not result.valid
    assert any("order_max_usdc 2.0 > cap 1.0" in item for item in result.violations)
    assert any("max_concurrent_live_orders 2 > cap 1" in item for item in result.violations)


def test_live_trading_controller_maps_hot_fields(monkeypatch) -> None:
    calls: list[tuple[str, list[str] | None]] = []

    def _fake_call(self, *, action, args_list=None, actor=None):  # noqa: ANN001, ANN202
        _ = self, actor
        calls.append((action, args_list))
        return LiveControlResult(ok=True, message="[OK]")

    monkeypatch.setattr("src.multi_agent.live_control_client.LiveControlClient.call", _fake_call)

    result = LiveTradingController().apply_patch(
        {"fast_scan_enabled": False, "tp_pos_enabled": True, "order_max_usdc": 1.0}
    )

    assert result.ok
    assert calls == [
        ("prefilter", ["off"]),
        ("take_profit", ["on"]),
        ("order_cap", ["1.0"]),
    ]


def test_live_trading_controller_maps_grouped_hot_fields(monkeypatch) -> None:
    calls: list[tuple[str, list[str] | None]] = []

    def _fake_call(self, *, action, args_list=None, actor=None):  # noqa: ANN001, ANN202
        _ = self, actor
        calls.append((action, args_list))
        return LiveControlResult(ok=True, message="[OK]")

    monkeypatch.setattr("src.multi_agent.live_control_client.LiveControlClient.call", _fake_call)

    result = LiveTradingController().apply_patch(
        {"live_trade": {"fast_scan_enabled": False, "tp_pos_enabled": True, "order_max_usdc": 1.0}}
    )

    assert result.ok
    assert calls == [
        ("prefilter", ["off"]),
        ("take_profit", ["on"]),
        ("order_cap", ["1.0"]),
    ]


def test_config_writer_routes_live_patch_to_live_trade_group(tmp_path: Path) -> None:
    config_path = tmp_path / "control_config.yaml"
    config_path.write_text("live_trade:\n  order_max_usdc: 5.0\nwallet_copy:\n  enabled: true\n", encoding="utf-8")

    writer = ConfigWriter(str(config_path), target="live_trading")

    assert writer.apply_patch({"order_max_usdc": 1.0})

    payload = writer.read()
    assert payload["live_trade"]["execution"]["order_max_usdc"] == 1.0
    assert "order_max_usdc" not in payload
    assert payload["wallet_copy"]["enabled"] is True


def test_config_writer_keeps_root_controls_for_multi_agent_target(tmp_path: Path) -> None:
    config_path = tmp_path / "control_config.yaml"
    config_path.write_text("risk_profile: balanced\norder_max_usdc: 5.0\n", encoding="utf-8")

    writer = ConfigWriter(str(config_path), target="multi_agent")

    assert writer.apply_patch({"risk_profile": "light", "order_max_usdc": 2.0})

    payload = writer.read()
    assert payload["risk_profile"] == "light"
    assert payload["order_max_usdc"] == 2.0
    assert "live_trade" not in payload


def test_live_trading_prompt_reads_grouped_current_config() -> None:
    reasoner = GeminiReasoner(api_key="test-key", client=object(), target="live_trading")
    perf = SimpleNamespace(
        runtime_status={},
        open_positions_count=0,
        balance_usdc=100.0,
    )
    ctx = SimpleNamespace(
        btc_price_usd=100000.0,
        btc_24h_change_pct=0.0,
        fear_greed_index=50,
        fear_greed_label="Neutral",
        btc_funding_rate=0.0,
        btc_realized_vol_24h=0.0,
    )

    prompt = reasoner._build_live_trading_prompt(
        perf,
        ctx,
        {
            "live_trade": {
                "mode": {"risk_profile": "light"},
                "execution": {"order_max_usdc": 1.0, "fast_scan_enabled": False},
                "take_profit": {"tp_pos_enabled": True},
            },
        },
    )

    assert '"order_max_usdc": 1.0' in prompt
    assert '"risk_profile": "light"' in prompt
    assert '"tp_pos_enabled": true' in prompt
    assert "Current order_max_usdc: 1.0" in prompt


def test_hermes_live_plugin_registers_native_live_command() -> None:
    plugin_path = Path("src/hermes_plugin/polimarket_live/__init__.py").resolve()
    spec = importlib.util.spec_from_file_location("polimarket_live_plugin_test", plugin_path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    registered: dict[str, object] = {}

    class _Context:
        def register_command(self, name, handler, description="", args_hint=""):  # noqa: ANN001, ANN202
            registered[name] = {
                "handler": handler,
                "description": description,
                "args_hint": args_hint,
            }

    module.register(_Context())

    assert "live" in registered
    help_text = registered["live"]["handler"]("help")  # type: ignore[index,operator]
    assert "/live status" in help_text
