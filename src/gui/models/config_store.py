from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from src.hedge.runtime_config import default_hedge_runtime_config_payload

CONTROL_CONFIG_PATH = Path("control_config.yaml")

DEFAULTS: dict[str, Any] = {
    "risk_profile": "AGGRESSIVE",
    "dry_run": False,
    "martingale_enabled": False,
    "paper_mode": False,
    "martingale_strategy": "CLASSIC",
    "sports_max_horizon_hours": 24,
    "live_orders_refresh_sec": 5,
    "maker_repost_timeout_sec": 60,
    "maker_reprice_ticks": 2,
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


class ControlConfigStore:
    def __init__(self, path: Path = CONTROL_CONFIG_PATH) -> None:
        self._path = path

    def load(self) -> dict[str, Any]:
        """Return saved config, falling back to DEFAULTS for missing keys."""
        if not self._path.exists():
            return dict(DEFAULTS)

        with self._path.open("r", encoding="utf-8") as handle:
            data = yaml.safe_load(handle) or {}

        if not isinstance(data, dict):
            raise ValueError("control_config.yaml must contain a mapping")

        return {key: data.get(key, default) for key, default in DEFAULTS.items()}

    def save(self, data: dict[str, Any]) -> None:
        """Write only known control keys to YAML."""
        payload = {key: data.get(key, DEFAULTS[key]) for key in DEFAULTS}
        with self._path.open("w", encoding="utf-8") as handle:
            yaml.safe_dump(
                payload,
                handle,
                default_flow_style=False,
                allow_unicode=True,
                sort_keys=False,
            )
