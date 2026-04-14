from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import yaml

from src.gui.models.config_store import ControlConfigStore, DEFAULTS
from src.hedge.runtime_config import default_hedge_runtime_config_payload


def _new_temp_dir() -> Path:
    base = Path("tmp_test_kb")
    base.mkdir(parents=True, exist_ok=True)
    path = base / f"control-config-{uuid4().hex}"
    path.mkdir(parents=True, exist_ok=True)
    return path


def test_load_missing_returns_defaults() -> None:
    tmp_path = _new_temp_dir()
    store = ControlConfigStore(path=tmp_path / "control_config.yaml")

    assert store.load() == DEFAULTS


def test_save_writes_only_control_keys() -> None:
    tmp_path = _new_temp_dir()
    path = tmp_path / "control_config.yaml"
    store = ControlConfigStore(path=path)

    store.save(
        {
            "risk_profile": "BALANCED",
            "dry_run": False,
            "martingale_enabled": True,
            "paper_mode": True,
            "martingale_strategy": "FIBONACCI",
            "sports_max_horizon_hours": 12,
            "live_orders_refresh_sec": 10,
            "maker_repost_timeout_sec": 45,
            "maker_reprice_ticks": 3,
            "extra_key": "ignored",
        }
    )

    assert yaml.safe_load(path.read_text(encoding="utf-8")) == {
        "risk_profile": "BALANCED",
        "dry_run": False,
        "martingale_enabled": True,
        "paper_mode": True,
        "martingale_strategy": "FIBONACCI",
        "sports_max_horizon_hours": 12,
        "live_orders_refresh_sec": 10,
        "maker_repost_timeout_sec": 45,
        "maker_reprice_ticks": 3,
        "tp_pos_enabled": False,
        "tp_pos_target_pct": 120.0,
        "tp_pos_slippage_pct": 2.0,
        "tp_pos_scan_interval_sec": 5,
        "tp_pos_retry_max": 3,
        "tp_pos_retry_backoff_sec": 1.0,
        "tp_pos_fast_scan_interval_ms": 250,
        "tp_pos_degraded_alert_sec": 60.0,
        "tp_pos_allow_stale_quote_close": True,
        "hedge": default_hedge_runtime_config_payload(),
    }
