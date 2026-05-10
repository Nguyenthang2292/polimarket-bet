from __future__ import annotations

from pathlib import Path

import pytest

from src.live_trading.headless_config import (
    _apply_control_config_runtime_overrides,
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
    assert float(payload["order_max_usdc"]) == 250.0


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

    _apply_control_config_runtime_overrides()

    assert str(settings.risk_profile).lower().endswith("light")
    assert settings.max_concurrent_live_orders == 2
    assert settings.order_max_usdc == 1.0
    assert settings.fast_scan_enabled is True
    assert settings.scan_interval_sec == 600
