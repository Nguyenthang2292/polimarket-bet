from __future__ import annotations

import pytest
from typing import Mapping, TypeVar

from src.btc_auto import BTCAutoConfig, PRESET_WEIGHTS


def test_from_mapping_clamps_swaps_and_sanitizes_values() -> None:
    cfg = BTCAutoConfig.from_mapping(
        {
            "enabled": True,
            "signal": {
                "score_threshold": 0,
                "candles_lookback": 1,
                "poll_interval_sec": 0,
                "preset_profile": "not-supported",
            },
            "entry": {
                "poly_ratio_min": 90,
                "poly_ratio_max": 10,
                "execution_mode": "invalid",
                "market_like_best_ask_buffer_ticks": -1,
                "market_like_fok_retry_attempts": 0,
                "market_like_fok_retry_delay_ms": -100,
            },
            "market_selection": {
                "close_window_min_sec": 500,
                "close_window_max_sec": 100,
                "min_liquidity": -9,
            },
            "sizing": {
                "mode": "unknown",
                "fixed_amount_usdc": 0.3,
                "kelly_fraction": 9.0,
                "max_single_bet_usdc": 0.2,
            },
            "session": {"tp_pct": 0, "sl_pct": 0},
            "btc_auto_unresolved_unlock_enabled": "false",
            "btc_auto_unresolved_grace_sec": -1,
            "btc_auto_unresolved_max_queue": 0,
            "ml": {
                "enabled": True,
                "probability_threshold": 9.0,
                "sequence_length": 1,
                "online_update_batch_size": 0,
                "model_dir": "   ",
                "backtester": {"months_history": 0},
                "auto_pipeline": {"enabled": "yes", "interval_hours": 999},
            },
            "vision_filter": {
                "enabled": "on",
                "confidence_threshold": 2.0,
                "timeout_ms": 10,
                "timeframe": "  ",
                "lookback_candles": 1,
                "image_dir": "  ",
                "keep_latest_only": "off",
            },
        }
    )

    assert cfg.enabled is True

    assert cfg.signal.preset_profile == "momentum"
    assert cfg.signal.score_threshold == 1
    assert cfg.signal.candles_lookback == 20
    assert cfg.signal.poll_interval_sec == 5

    assert cfg.entry.poly_ratio_min == 10
    assert cfg.entry.poly_ratio_max == 90
    assert cfg.entry.execution_mode == "market_like_fok"
    assert cfg.entry.market_like_best_ask_buffer_ticks == 0
    assert cfg.entry.market_like_fok_retry_attempts == 1
    assert cfg.entry.market_like_fok_retry_delay_ms == 0

    assert cfg.market_selection.close_window_min_sec == 500
    assert cfg.market_selection.close_window_max_sec == 500
    assert cfg.market_selection.min_liquidity == 0.0

    assert cfg.sizing.mode == "fixed"
    assert cfg.sizing.fixed_amount_usdc == 1.0
    assert cfg.sizing.kelly_fraction == 1.0
    assert cfg.sizing.max_single_bet_usdc == 1.0

    assert cfg.session.tp_pct == 0.1
    assert cfg.session.sl_pct == 0.1
    assert cfg.unresolved.unlock_enabled is False
    assert cfg.unresolved.grace_sec == 0
    assert cfg.unresolved.max_queue == 1

    assert cfg.ml.enabled is True
    assert cfg.ml.probability_threshold == 1.0
    assert cfg.ml.sequence_length == 5
    assert cfg.ml.online_update_batch_size == 1
    assert cfg.ml.model_dir == "models/btc_ml"
    assert cfg.ml.backtester.months_history == 1
    assert cfg.ml.auto_pipeline.enabled is True
    assert cfg.ml.auto_pipeline.interval_hours == 24

    assert cfg.vision_filter.enabled is True
    assert cfg.vision_filter.confidence_threshold == 1.0
    assert cfg.vision_filter.timeout_ms == 1000
    assert cfg.vision_filter.timeframe == "1m"
    assert cfg.vision_filter.lookback_candles == 20
    assert cfg.vision_filter.image_dir == "runtime/btc_auto/vision"
    assert cfg.vision_filter.keep_latest_only is False


def test_custom_weights_fallback_when_total_is_non_positive() -> None:
    cfg = BTCAutoConfig.from_mapping(
        {
            "signal": {
                "preset_profile": "custom",
                "weights": {
                    "rsi": -1,
                    "ema_cross": 0,
                    "macd": -3,
                    "volume": 0,
                    "bollinger": -2,
                },
            }
        }
    )

    assert cfg.signal.preset_profile == "custom"
    assert cfg.signal.weights == pytest.approx(_normalized(PRESET_WEIGHTS["momentum"]))


def test_from_mapping_uses_updated_market_like_defaults() -> None:
    cfg = BTCAutoConfig.from_mapping({})

    assert cfg.entry.market_like_best_ask_buffer_ticks == 4
    assert cfg.entry.market_like_fok_retry_attempts == 5
    assert cfg.entry.market_like_fok_retry_delay_ms == 500


def test_ensemble_weights_zero_total_falls_back_to_default_distribution() -> None:
    cfg = BTCAutoConfig.from_mapping(
        {
            "ml": {
                "ensemble_weights": {"xgboost": 0.0, "lstm": 0.0, "bayesian": 0.0},
            }
        }
    )

    assert cfg.ml.ensemble_weights.xgboost == pytest.approx(0.50)
    assert cfg.ml.ensemble_weights.lstm == pytest.approx(0.35)
    assert cfg.ml.ensemble_weights.bayesian == pytest.approx(0.15)


def test_as_dict_exposes_unresolved_legacy_keys_and_weight_percentages() -> None:
    cfg = BTCAutoConfig.from_mapping({"signal": {"preset_profile": "trend"}})
    payload = cfg.as_dict()

    assert payload["btc_auto_unresolved_unlock_enabled"] == payload["unresolved"]["unlock_enabled"]
    assert payload["btc_auto_unresolved_grace_sec"] == payload["unresolved"]["grace_sec"]
    assert payload["btc_auto_unresolved_max_queue"] == payload["unresolved"]["max_queue"]
    assert pytest.approx(sum(payload["signal"]["weights"].values()), rel=1e-6) == 100.0


def test_arb_config_default_values() -> None:
    cfg = BTCAutoConfig.from_mapping({})

    assert cfg.arb.enabled is True
    assert cfg.arb.max_combined_price == 0.97
    assert cfg.arb.min_edge_usdc == 0.02


def test_arb_config_clamps_combined_price() -> None:
    cfg = BTCAutoConfig.from_mapping({"arb": {"max_combined_price": 3.0, "min_edge_usdc": -1.0}})

    assert cfg.arb.max_combined_price == 1.0
    assert cfg.arb.min_edge_usdc == 0.0


def test_dca_config_default_values() -> None:
    cfg = BTCAutoConfig.from_mapping({})

    assert cfg.dca.enabled is True
    assert cfg.dca.entry_price_threshold == 0.35
    assert cfg.dca.max_entries == 3
    assert cfg.dca.max_avg_cost == 0.99


def test_dca_config_clamps_entry_threshold() -> None:
    cfg = BTCAutoConfig.from_mapping(
        {"dca": {"entry_price_threshold": -0.5, "max_entries": 0, "max_avg_cost": 2.0}}
    )

    assert cfg.dca.entry_price_threshold == 0.0
    assert cfg.dca.max_entries == 1
    assert cfg.dca.max_avg_cost == 1.0


def test_arb_dca_config_round_trip_as_dict() -> None:
    original = BTCAutoConfig.from_mapping(
        {
            "arb": {"enabled": False, "max_combined_price": 0.96, "min_edge_usdc": 0.03},
            "dca": {"enabled": False, "entry_price_threshold": 0.25, "max_entries": 2, "max_avg_cost": 0.80},
        }
    )
    reloaded = BTCAutoConfig.from_mapping(original.as_dict())

    assert reloaded.arb.enabled is False
    assert reloaded.arb.max_combined_price == 0.96
    assert reloaded.arb.min_edge_usdc == 0.03
    assert reloaded.dca.enabled is False
    assert reloaded.dca.entry_price_threshold == 0.25
    assert reloaded.dca.max_entries == 2
    assert reloaded.dca.max_avg_cost == 0.80


def test_parallax_config_round_trip_as_dict() -> None:
    original = BTCAutoConfig.from_mapping(
        {
            "parallax": {
                "window": {
                    "enabled": True,
                    "market_window_seconds": 300,
                },
                "arb": {
                    "enabled": True,
                    "mode": "taker",
                    "ladder_levels": [0.44, 0.48, 0.52],
                },
                "copy_trade": {
                    "enabled": True,
                    "targets": ["0xabc", "0xdef"],
                    "size_mode": "mirror",
                    "dry_run": False,
                },
            }
        }
    )
    reloaded = BTCAutoConfig.from_mapping(original.as_dict())

    assert reloaded.parallax.window.enabled is True
    assert reloaded.parallax.arb.enabled is True
    assert reloaded.parallax.arb.mode == "taker"
    assert reloaded.parallax.arb.ladder_levels == [0.44, 0.48, 0.52]
    assert reloaded.parallax.copy_trade.enabled is True
    assert reloaded.parallax.copy_trade.targets == ("0xabc", "0xdef")
    assert reloaded.parallax.copy_trade.size_mode == "mirror"
    assert reloaded.parallax.copy_trade.dry_run is False


def test_brownian_gate_config_default_values() -> None:
    cfg = BTCAutoConfig.from_mapping({})

    assert cfg.brownian_gate.enabled is True
    assert cfg.brownian_gate.min_bm_probability == 0.65
    assert cfg.brownian_gate.margin_of_safety == 0.85
    assert cfg.brownian_gate.min_btc_delta_pct == 0.005
    assert cfg.brownian_gate.realized_vol_window == 20
    assert cfg.brownian_gate.reference_vol == 0.12


def test_brownian_gate_config_clamps_values() -> None:
    cfg = BTCAutoConfig.from_mapping(
        {
            "brownian_gate": {
                "min_bm_probability": 3.0,
                "margin_of_safety": -1.0,
                "min_btc_delta_pct": -0.1,
                "realized_vol_window": 1,
                "reference_vol": 0.0,
            }
        }
    )

    assert cfg.brownian_gate.min_bm_probability == 1.0
    assert cfg.brownian_gate.margin_of_safety == 0.0
    assert cfg.brownian_gate.min_btc_delta_pct == 0.0
    assert cfg.brownian_gate.realized_vol_window == 2
    assert cfg.brownian_gate.reference_vol == 0.0001


def test_primary_probability_config_default_values() -> None:
    cfg = BTCAutoConfig.from_mapping({})

    assert cfg.primary_probability.enabled is True
    assert cfg.primary_probability.price_source == "latest_candle_close"
    assert cfg.primary_probability.strike_source == "parse_question"
    assert cfg.primary_probability.min_observations == 50
    assert cfg.primary_probability.ewma_lambda == 0.94
    assert cfg.primary_probability.direction_threshold == 0.60
    assert cfg.primary_probability.dead_zone == 0.10


def test_primary_probability_config_clamps_values() -> None:
    cfg = BTCAutoConfig.from_mapping(
        {
            "primary_probability": {
                "max_stale_price_sec": -1,
                "min_observations": 1,
                "ewma_lambda": 5.0,
                "min_sigma_annual": -1.0,
                "max_sigma_annual": 0.0,
                "seconds_per_year": 0.0,
                "momentum_lookback": 1,
                "reversion_lookback": 1,
                "direction_threshold": 0.2,
                "dead_zone": 1.0,
                "sigma_multiplier": -1.0,
                "min_edge_pp": -0.5,
                "min_margin_pp": 2.0,
                "min_ev_threshold": -5.0,
                "confirmation_max_divergence_pp": 3.0,
            }
        }
    )

    assert cfg.primary_probability.max_stale_price_sec == 0.0
    assert cfg.primary_probability.min_observations == 2
    assert cfg.primary_probability.ewma_lambda == 0.999
    assert cfg.primary_probability.min_sigma_annual == 1e-6
    assert cfg.primary_probability.max_sigma_annual == 1e-6
    assert cfg.primary_probability.seconds_per_year == 1.0
    assert cfg.primary_probability.momentum_lookback == 2
    assert cfg.primary_probability.reversion_lookback == 2
    assert cfg.primary_probability.direction_threshold == 0.50
    assert cfg.primary_probability.dead_zone == 0.49
    assert cfg.primary_probability.sigma_multiplier == 0.0
    assert cfg.primary_probability.min_edge_pp == 0.0
    assert cfg.primary_probability.min_margin_pp == 1.0
    assert cfg.primary_probability.min_ev_threshold == 0.0
    assert cfg.primary_probability.confirmation_max_divergence_pp == 1.0


_Key = TypeVar("_Key")


def _normalized(raw: Mapping[_Key, float]) -> dict[_Key, float]:
    total = sum(raw.values())
    return {key: value / total for key, value in raw.items()}
