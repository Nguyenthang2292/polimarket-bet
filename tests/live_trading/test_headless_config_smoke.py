from __future__ import annotations

from pathlib import Path

import pytest

from src.live_trading.headless_config import (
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
