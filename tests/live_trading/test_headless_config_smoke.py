from __future__ import annotations

from pathlib import Path

import pytest

from src.live_trading.headless_config import (
    _apply_control_config_runtime_overrides,
    _control_config_value,
    _load_control_config_payload,
    _resolve_fast_scan_enabled,
    _write_control_config_patch,
)


def test_control_config_round_trip_smoke(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    control_path = tmp_path / "control_config.yaml"
    control_path.write_text("fast_scan_enabled: true\norder_max_usdc: 500\n", encoding="utf-8")
    monkeypatch.setenv("CONTROL_CONFIG_PATH", str(control_path))

    assert _write_control_config_patch({"order_max_usdc": 250.0}) is True
    payload = _load_control_config_payload()

    assert payload["fast_scan_enabled"] is True
    assert float(_control_config_value(payload, "order_max_usdc")) == 250.0
    assert "order_max_usdc" not in payload


def test_resolve_fast_scan_enabled_from_control_config_smoke(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    control_path = tmp_path / "control_config.yaml"
    control_path.write_text("fast_scan_enabled: false\n", encoding="utf-8")
    monkeypatch.setenv("CONTROL_CONFIG_PATH", str(control_path))

    enabled, from_control = _resolve_fast_scan_enabled(True)

    assert enabled is False
    assert from_control is True


def test_resolve_fast_scan_enabled_from_live_trade_group(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    control_path = tmp_path / "control_config.yaml"
    control_path.write_text("live_trade:\n  fast_scan_enabled: false\n", encoding="utf-8")
    monkeypatch.setenv("CONTROL_CONFIG_PATH", str(control_path))

    enabled, from_control = _resolve_fast_scan_enabled(True)

    assert enabled is False
    assert from_control is True


def test_write_control_config_patch_routes_live_keys_to_live_trade_group(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    control_path = tmp_path / "control_config.yaml"
    control_path.write_text("live_trade:\n  fast_scan_enabled: false\nwallet_copy:\n  enabled: true\n", encoding="utf-8")
    monkeypatch.setenv("CONTROL_CONFIG_PATH", str(control_path))

    assert _write_control_config_patch({"order_max_usdc": 5.0, "information_gate_enabled": True}) is True
    payload = _load_control_config_payload()

    assert payload["live_trade"]["fast_scan_enabled"] is False
    assert payload["live_trade"]["execution"]["order_max_usdc"] == 5.0
    assert payload["live_trade"]["information"]["information_gate_enabled"] is True
    assert "order_max_usdc" not in payload
    assert payload["wallet_copy"]["enabled"] is True


def test_control_config_value_reads_nested_live_trade_keys(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    control_path = tmp_path / "control_config.yaml"
    control_path.write_text(
        "\n".join(
            [
                "live_trade:",
                "  execution:",
                "    fast_scan_enabled: true",
                "    order_max_usdc: 42",
                "  information:",
                "    information_gate_enabled: true",
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("CONTROL_CONFIG_PATH", str(control_path))
    payload = _load_control_config_payload()

    assert _control_config_value(payload, "fast_scan_enabled") is True
    assert float(_control_config_value(payload, "order_max_usdc")) == 42.0
    assert _control_config_value(payload, "information_gate_enabled") is True


def test_apply_control_config_runtime_overrides_for_live_fields(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.config import settings

    control_path = tmp_path / "control_config.yaml"
    control_path.write_text(
        "\n".join(
            [
                "risk_profile: light",
                "max_concurrent_live_orders: 2",
                "order_max_usdc: 1",
                "fast_scan_enabled: true",
                "scan_interval_sec: 600",
                "scan_market_limit: 10",
                "information_gate_enabled: true",
                "information_min_kl_bits: 0.12",
                "information_max_kl_bits: 0.45",
                "information_min_entropy_bits: 0.25",
                "information_max_entropy_bits: 0.9",
                "information_require_ev_positive: false",
                "information_prob_clip_min: 0.03",
                "information_prob_clip_max: 0.97",
                "information_ledger_enabled: true",
                "information_ledger_path: runtime/test-info.sqlite3",
                "information_settlement_reconcile_interval_sec: 180",
                "information_settlement_max_records_per_cycle: 321",
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("CONTROL_CONFIG_PATH", str(control_path))
    monkeypatch.setattr(settings, "risk_profile", settings.risk_profile)
    monkeypatch.setattr(settings, "max_concurrent_live_orders", settings.max_concurrent_live_orders)
    monkeypatch.setattr(settings, "order_max_usdc", settings.order_max_usdc)
    monkeypatch.setattr(settings, "fast_scan_enabled", settings.fast_scan_enabled)
    monkeypatch.setattr(settings, "scan_interval_sec", settings.scan_interval_sec)
    monkeypatch.setattr(settings, "scan_market_limit", settings.scan_market_limit)
    monkeypatch.setattr(settings, "information_gate_enabled", settings.information_gate_enabled)
    monkeypatch.setattr(settings, "information_min_kl_bits", settings.information_min_kl_bits)
    monkeypatch.setattr(settings, "information_max_kl_bits", settings.information_max_kl_bits)
    monkeypatch.setattr(settings, "information_min_entropy_bits", settings.information_min_entropy_bits)
    monkeypatch.setattr(settings, "information_max_entropy_bits", settings.information_max_entropy_bits)
    monkeypatch.setattr(settings, "information_require_ev_positive", settings.information_require_ev_positive)
    monkeypatch.setattr(settings, "information_prob_clip_min", settings.information_prob_clip_min)
    monkeypatch.setattr(settings, "information_prob_clip_max", settings.information_prob_clip_max)
    monkeypatch.setattr(settings, "information_ledger_enabled", settings.information_ledger_enabled)
    monkeypatch.setattr(settings, "information_ledger_path", settings.information_ledger_path)
    monkeypatch.setattr(
        settings,
        "information_settlement_reconcile_interval_sec",
        settings.information_settlement_reconcile_interval_sec,
    )
    monkeypatch.setattr(
        settings,
        "information_settlement_max_records_per_cycle",
        settings.information_settlement_max_records_per_cycle,
    )

    _apply_control_config_runtime_overrides()

    assert str(settings.risk_profile).lower().endswith("light")
    assert settings.max_concurrent_live_orders == 2
    assert settings.order_max_usdc == 1.0
    assert settings.fast_scan_enabled is True
    assert settings.scan_interval_sec == 600
    assert settings.scan_market_limit == 10
    assert settings.information_gate_enabled is True
    assert settings.information_min_kl_bits == 0.12
    assert settings.information_max_kl_bits == 0.45
    assert settings.information_min_entropy_bits == 0.25
    assert settings.information_max_entropy_bits == 0.9
    assert settings.information_require_ev_positive is False
    assert settings.information_prob_clip_min == 0.03
    assert settings.information_prob_clip_max == 0.97
    assert settings.information_ledger_enabled is True
    assert settings.information_ledger_path == "runtime/test-info.sqlite3"
    assert settings.information_settlement_reconcile_interval_sec == 180
    assert settings.information_settlement_max_records_per_cycle == 321


def test_apply_control_config_runtime_overrides_for_grouped_live_fields(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.config import settings

    control_path = tmp_path / "control_config.yaml"
    control_path.write_text(
        "\n".join(
            [
                "live_trade:",
                "  risk_profile: light",
                "  max_concurrent_live_orders: 2",
                "  order_max_usdc: 1",
                "  fast_scan_enabled: true",
                "  scan_interval_sec: 600",
                "  scan_market_limit: 10",
                "  information_gate_enabled: true",
                "  information_min_kl_bits: 0.12",
                "  information_max_kl_bits: 0.45",
                "  information_min_entropy_bits: 0.25",
                "  information_max_entropy_bits: 0.9",
                "  information_require_ev_positive: false",
                "  information_prob_clip_min: 0.03",
                "  information_prob_clip_max: 0.97",
                "  information_ledger_enabled: true",
                "  information_ledger_path: runtime/test-info-grouped.sqlite3",
                "  information_settlement_reconcile_interval_sec: 240",
                "  information_settlement_max_records_per_cycle: 456",
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("CONTROL_CONFIG_PATH", str(control_path))
    monkeypatch.setattr(settings, "risk_profile", settings.risk_profile)
    monkeypatch.setattr(settings, "max_concurrent_live_orders", settings.max_concurrent_live_orders)
    monkeypatch.setattr(settings, "order_max_usdc", settings.order_max_usdc)
    monkeypatch.setattr(settings, "fast_scan_enabled", settings.fast_scan_enabled)
    monkeypatch.setattr(settings, "scan_interval_sec", settings.scan_interval_sec)
    monkeypatch.setattr(settings, "scan_market_limit", settings.scan_market_limit)
    monkeypatch.setattr(settings, "information_gate_enabled", settings.information_gate_enabled)
    monkeypatch.setattr(settings, "information_min_kl_bits", settings.information_min_kl_bits)
    monkeypatch.setattr(settings, "information_max_kl_bits", settings.information_max_kl_bits)
    monkeypatch.setattr(settings, "information_min_entropy_bits", settings.information_min_entropy_bits)
    monkeypatch.setattr(settings, "information_max_entropy_bits", settings.information_max_entropy_bits)
    monkeypatch.setattr(settings, "information_require_ev_positive", settings.information_require_ev_positive)
    monkeypatch.setattr(settings, "information_prob_clip_min", settings.information_prob_clip_min)
    monkeypatch.setattr(settings, "information_prob_clip_max", settings.information_prob_clip_max)
    monkeypatch.setattr(settings, "information_ledger_enabled", settings.information_ledger_enabled)
    monkeypatch.setattr(settings, "information_ledger_path", settings.information_ledger_path)
    monkeypatch.setattr(
        settings,
        "information_settlement_reconcile_interval_sec",
        settings.information_settlement_reconcile_interval_sec,
    )
    monkeypatch.setattr(
        settings,
        "information_settlement_max_records_per_cycle",
        settings.information_settlement_max_records_per_cycle,
    )

    _apply_control_config_runtime_overrides()

    assert str(settings.risk_profile).lower().endswith("light")
    assert settings.max_concurrent_live_orders == 2
    assert settings.order_max_usdc == 1.0
    assert settings.fast_scan_enabled is True
    assert settings.scan_interval_sec == 600
    assert settings.scan_market_limit == 10
    assert settings.information_gate_enabled is True
    assert settings.information_min_kl_bits == 0.12
    assert settings.information_max_kl_bits == 0.45
    assert settings.information_min_entropy_bits == 0.25
    assert settings.information_max_entropy_bits == 0.9
    assert settings.information_require_ev_positive is False
    assert settings.information_prob_clip_min == 0.03
    assert settings.information_prob_clip_max == 0.97
    assert settings.information_ledger_enabled is True
    assert settings.information_ledger_path == "runtime/test-info-grouped.sqlite3"
    assert settings.information_settlement_reconcile_interval_sec == 240
    assert settings.information_settlement_max_records_per_cycle == 456
