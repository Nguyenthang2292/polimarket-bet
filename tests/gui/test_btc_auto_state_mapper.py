from __future__ import annotations

from datetime import datetime, timezone

from src.btc_auto import BTCAutoConfig
from src.gui.panels.btc_auto_parts import btc_auto_state_mapper as mapper


class _FakeDPG:
    def __init__(self, values: dict[str, object]) -> None:
        self._values = values

    def get_value(self, item: str, **_kwargs: object):
        return self._values.get(item)


def test_parse_iso_valid_and_invalid() -> None:
    valid = "2026-04-13T10:30:00+00:00"
    parsed = mapper.parse_iso(valid)
    assert parsed is not None
    assert parsed.tzinfo is not None

    assert mapper.parse_iso("not-a-date") is None
    assert mapper.parse_iso(None) is None


def test_position_roundtrip() -> None:
    payload: dict[str, object] = {
        "market_id": "m1",
        "outcome": "yes",
        "amount_usdc": 10.5,
        "entry_price": 0.44,
        "closes_at": datetime(2026, 4, 13, 12, 0, tzinfo=timezone.utc).isoformat(),
        "order_id": "ord-1",
        "status": "matched",
        "symbol": "BTC/USDT",
    }

    position = mapper.position_from_state(payload)
    roundtrip = mapper.position_to_dict(position, symbol=str(payload["symbol"]))

    assert roundtrip["market_id"] == "m1"
    assert roundtrip["outcome"] == "YES"
    assert roundtrip["order_id"] == "ord-1"
    assert roundtrip["symbol"] == "BTC/USDT"


def test_collect_config_from_ui_clamps_auto_interval() -> None:
    base = BTCAutoConfig()
    dpg = _FakeDPG(
        {
            "btc_auto_profile": "momentum",
            "btc_auto_fallback_symbol": "btc/usdt",
            "btc_auto_score_threshold": 65,
            "btc_auto_ratio_min": 52.0,
            "btc_auto_ratio_max": 75.0,
            "btc_auto_sizing_mode": "fixed",
            "btc_auto_fixed_amount": 10.0,
            "btc_auto_kelly_fraction": 0.5,
            "btc_auto_tp_pct": 10.0,
            "btc_auto_sl_pct": 15.0,
            "btc_auto_ml_enabled": "on",
            "btc_auto_ml_threshold": 60.0,
            "btc_auto_ml_seq_len": 20,
            "btc_auto_ml_update_batch": 10,
            "btc_auto_ml_w_xgb": 50.0,
            "btc_auto_ml_w_lstm": 35.0,
            "btc_auto_ml_w_bayes": 15.0,
            "btc_auto_ml_months": 6,
            "btc_auto_ml_auto_enabled": True,
            "btc_auto_ml_auto_interval_hours": 99,
            "btc_auto_vision_enabled": "on",
            "btc_auto_vision_threshold": 83.0,
            "btc_auto_vision_timeout_ms": 9500,
            "btc_auto_weight_rsi": 20,
            "btc_auto_weight_ema_cross": 20,
            "btc_auto_weight_macd": 20,
            "btc_auto_weight_volume": 20,
            "btc_auto_weight_bollinger": 20,
        }
    )

    cfg = mapper.collect_config_from_ui(dpg, base)
    assert cfg.signal.symbol == "BTC/USDT"
    assert cfg.ml.auto_pipeline.interval_hours == 24
    assert cfg.vision_filter.enabled is True
    assert cfg.vision_filter.confidence_threshold == 0.83
    assert cfg.vision_filter.timeout_ms == 9500


def test_collect_config_from_ui_accepts_zero_vision_threshold_value() -> None:
    base = BTCAutoConfig()
    dpg = _FakeDPG(
        {
            "btc_auto_profile": "momentum",
            "btc_auto_fallback_symbol": "btc/usdt",
            "btc_auto_score_threshold": 65,
            "btc_auto_ratio_min": 52.0,
            "btc_auto_ratio_max": 75.0,
            "btc_auto_sizing_mode": "fixed",
            "btc_auto_fixed_amount": 10.0,
            "btc_auto_kelly_fraction": 0.5,
            "btc_auto_tp_pct": 10.0,
            "btc_auto_sl_pct": 15.0,
            "btc_auto_ml_enabled": "on",
            "btc_auto_ml_threshold": 60.0,
            "btc_auto_ml_seq_len": 20,
            "btc_auto_ml_update_batch": 10,
            "btc_auto_ml_w_xgb": 50.0,
            "btc_auto_ml_w_lstm": 35.0,
            "btc_auto_ml_w_bayes": 15.0,
            "btc_auto_ml_months": 6,
            "btc_auto_ml_auto_enabled": True,
            "btc_auto_ml_auto_interval_hours": 1,
            "btc_auto_vision_enabled": "on",
            "btc_auto_vision_threshold": 0.0,
            "btc_auto_vision_timeout_ms": 0,
            "btc_auto_weight_rsi": 20,
            "btc_auto_weight_ema_cross": 20,
            "btc_auto_weight_macd": 20,
            "btc_auto_weight_volume": 20,
            "btc_auto_weight_bollinger": 20,
        }
    )

    cfg = mapper.collect_config_from_ui(dpg, base)
    assert cfg.vision_filter.confidence_threshold == 0.0
    assert cfg.vision_filter.timeout_ms == 1000


def test_collect_config_from_ui_accepts_fractional_auto_interval() -> None:
    base = BTCAutoConfig()
    dpg = _FakeDPG(
        {
            "btc_auto_profile": "momentum",
            "btc_auto_fallback_symbol": "btc/usdt",
            "btc_auto_score_threshold": 65,
            "btc_auto_ratio_min": 52.0,
            "btc_auto_ratio_max": 75.0,
            "btc_auto_sizing_mode": "fixed",
            "btc_auto_fixed_amount": 10.0,
            "btc_auto_kelly_fraction": 0.5,
            "btc_auto_tp_pct": 10.0,
            "btc_auto_sl_pct": 15.0,
            "btc_auto_ml_enabled": "on",
            "btc_auto_ml_threshold": 60.0,
            "btc_auto_ml_seq_len": 20,
            "btc_auto_ml_update_batch": 10,
            "btc_auto_ml_w_xgb": 50.0,
            "btc_auto_ml_w_lstm": 35.0,
            "btc_auto_ml_w_bayes": 15.0,
            "btc_auto_ml_months": 6,
            "btc_auto_ml_auto_enabled": True,
            "btc_auto_ml_auto_interval_hours": 0.5,
            "btc_auto_vision_enabled": "on",
            "btc_auto_vision_threshold": 83.0,
            "btc_auto_vision_timeout_ms": 9500,
            "btc_auto_weight_rsi": 20,
            "btc_auto_weight_ema_cross": 20,
            "btc_auto_weight_macd": 20,
            "btc_auto_weight_volume": 20,
            "btc_auto_weight_bollinger": 20,
        }
    )

    cfg = mapper.collect_config_from_ui(dpg, base)
    assert cfg.ml.auto_pipeline.interval_hours == 0.5
