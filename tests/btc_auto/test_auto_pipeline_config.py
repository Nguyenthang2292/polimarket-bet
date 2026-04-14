from __future__ import annotations

from src.btc_auto import BTCAutoConfig


def test_auto_pipeline_from_mapping_and_as_dict_roundtrip() -> None:
    cfg = BTCAutoConfig.from_mapping(
        {
            "ml": {
                "auto_pipeline": {
                    "enabled": True,
                    "interval_hours": 3,
                }
            }
        }
    )

    assert cfg.ml.auto_pipeline.enabled is True
    assert cfg.ml.auto_pipeline.interval_hours == 3

    payload = cfg.as_dict()
    auto = payload["ml"]["auto_pipeline"]
    assert auto["enabled"] is True
    assert auto["interval_hours"] == 3


def test_auto_pipeline_interval_is_clamped() -> None:
    cfg_low = BTCAutoConfig.from_mapping({"ml": {"auto_pipeline": {"enabled": True, "interval_hours": 0}}})
    cfg_high = BTCAutoConfig.from_mapping({"ml": {"auto_pipeline": {"enabled": True, "interval_hours": 999}}})

    assert cfg_low.ml.auto_pipeline.interval_hours == 0.25
    assert cfg_high.ml.auto_pipeline.interval_hours == 24


def test_auto_pipeline_interval_accepts_fractional_hours() -> None:
    cfg = BTCAutoConfig.from_mapping({"ml": {"auto_pipeline": {"enabled": True, "interval_hours": 0.5}}})

    assert cfg.ml.auto_pipeline.interval_hours == 0.5
    payload = cfg.as_dict()
    assert payload["ml"]["auto_pipeline"]["interval_hours"] == 0.5


def test_btc_auto_requested_defaults_are_applied() -> None:
    cfg = BTCAutoConfig.from_mapping({})

    assert cfg.signal.score_threshold == 55
    assert cfg.entry.poly_ratio_min == 48.0
    assert cfg.entry.poly_ratio_max == 85.0
    assert cfg.ml.probability_threshold == 0.45
    assert cfg.vision_filter.confidence_threshold == 0.60
    assert cfg.vision_filter.timeout_ms == 25_000
    assert cfg.ml.auto_pipeline.interval_hours == 1.0


def test_vision_filter_config_roundtrip() -> None:
    cfg = BTCAutoConfig.from_mapping(
        {
            "vision_filter": {
                "enabled": True,
                "confidence_threshold": 0.77,
                "timeout_ms": 9000,
                "timeframe": "1m",
                "lookback_candles": 60,
                "image_dir": "runtime/btc_auto/vision",
                "keep_latest_only": True,
            }
        }
    )

    assert cfg.vision_filter.enabled is True
    assert cfg.vision_filter.confidence_threshold == 0.77
    assert cfg.vision_filter.timeout_ms == 9000
    assert cfg.vision_filter.lookback_candles == 60

    payload = cfg.as_dict()["vision_filter"]
    assert payload["enabled"] is True
    assert payload["confidence_threshold"] == 0.77
    assert payload["timeout_ms"] == 9000
