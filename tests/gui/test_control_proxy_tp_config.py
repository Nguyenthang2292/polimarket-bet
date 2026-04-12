from __future__ import annotations

from src.gui.models.config_store import ControlConfigStore
from src.gui.models.control_proxy import ControlProxy


def test_tp_config_persists_after_reload(tmp_path) -> None:
    config_path = tmp_path / "control_config.yaml"
    store = ControlConfigStore(path=config_path)

    proxy = ControlProxy(config_store=store)
    proxy.apply_take_profit_positions_config(
        enabled=True,
        target_pct=12.5,
        slippage_pct=3.0,
        scan_interval_sec=7,
        retry_max=4,
        retry_backoff_sec=1.5,
        fast_scan_interval_ms=300,
        degraded_alert_sec=75.0,
        allow_stale_quote_close=False,
    )

    reloaded = ControlProxy(config_store=store)
    cfg = reloaded.get_take_profit_positions_config()

    assert cfg["tp_pos_enabled"] is True
    assert cfg["tp_pos_target_pct"] == 12.5
    assert cfg["tp_pos_slippage_pct"] == 3.0
    assert cfg["tp_pos_scan_interval_sec"] == 7
    assert cfg["tp_pos_retry_max"] == 4
    assert cfg["tp_pos_retry_backoff_sec"] == 1.5
    assert cfg["tp_pos_fast_scan_interval_ms"] == 300
    assert cfg["tp_pos_degraded_alert_sec"] == 75.0
    assert cfg["tp_pos_allow_stale_quote_close"] is False
