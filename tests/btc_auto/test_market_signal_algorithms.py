from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

import pytest

from src.btc_auto.market_signal_algorithms import (
    compute_deribit_pcr_signal,
    compute_fear_greed_signal,
    compute_orderbook_imbalance,
    compute_probability_spike,
    compute_spot_momentum,
    compute_spot_poly_divergence,
    compute_tick_velocity,
    fuse_market_signals,
)
from src.btc_auto.market_signal_models import (
    MarketSignal,
    MarketSignalFusionResult,
    ProbabilitySample,
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# Order Book Imbalance
# ---------------------------------------------------------------------------


def _make_book(bids: list[list[float]], asks: list[list[float]]) -> dict:
    return {"bids": bids, "asks": asks}


def _make_polymarket_book(
    bids: list[tuple[float, float]],
    asks: list[tuple[float, float]],
) -> dict:
    return {
        "bids": [{"price": str(price), "size": str(size)} for price, size in bids],
        "asks": [{"price": str(price), "size": str(size)} for price, size in asks],
    }


def test_orderbook_imbalance_up_on_bid_heavy() -> None:
    book = _make_book(
        [[0.55, 1000.0], [0.54, 500.0]],
        [[0.56, 200.0], [0.57, 100.0]],
    )
    result = compute_orderbook_imbalance("token123", book)
    assert result is not None
    assert result.direction == "UP"
    assert result.source == "orderbook_imbalance"


def test_orderbook_imbalance_down_on_ask_heavy() -> None:
    book = _make_book(
        [[0.55, 100.0], [0.54, 200.0]],
        [[0.56, 1000.0], [0.57, 500.0]],
    )
    result = compute_orderbook_imbalance("token123", book)
    assert result is not None
    assert result.direction == "DOWN"


def test_orderbook_imbalance_accepts_polymarket_dict_levels() -> None:
    book = _make_polymarket_book(
        [(0.55, 1000.0), (0.54, 500.0)],
        [(0.56, 200.0), (0.57, 100.0)],
    )
    result = compute_orderbook_imbalance("token123", book)
    assert result is not None
    assert result.direction == "UP"
    assert result.metadata["bid_volume_usdc"] == 820.0


def test_orderbook_imbalance_sorts_clob_book_to_best_price_levels() -> None:
    book = _make_polymarket_book(
        [(0.01, 100000.0), (0.59, 100.0), (0.60, 100.0)],
        [(0.99, 100000.0), (0.62, 100.0), (0.61, 100.0)],
    )
    result = compute_orderbook_imbalance("token123", book, top_levels=2, min_book_volume_usdc=1.0)
    assert result is None


def test_orderbook_imbalance_neutral_balanced() -> None:
    book = _make_book(
        [[0.55, 500.0], [0.54, 500.0]],
        [[0.56, 500.0], [0.57, 500.0]],
    )
    result = compute_orderbook_imbalance("token123", book)
    assert result is None


def test_orderbook_imbalance_thin_book_no_signal() -> None:
    book = _make_book(
        [[0.55, 10.0]],
        [[0.56, 5.0]],
    )
    result = compute_orderbook_imbalance("token123", book, min_book_volume_usdc=50.0)
    assert result is None


def test_orderbook_imbalance_no_token() -> None:
    book = _make_book([[0.55, 1000.0]], [[0.56, 200.0]])
    result = compute_orderbook_imbalance(None, book)
    assert result is None


def test_orderbook_imbalance_no_book() -> None:
    result = compute_orderbook_imbalance("token123", None)
    assert result is None


def test_orderbook_imbalance_wall_boosts_confidence() -> None:
    book = _make_book(
        [[0.55, 1000.0], [0.54, 100.0]],
        [[0.56, 100.0]],
    )
    result = compute_orderbook_imbalance("token123", book, wall_threshold=0.20)
    assert result is not None
    assert "bid_wall" in result.metadata


def test_orderbook_imbalance_bad_book_structure() -> None:
    result = compute_orderbook_imbalance("token123", {"bids": "invalid", "asks": []})
    assert result is None


# ---------------------------------------------------------------------------
# Tick Velocity
# ---------------------------------------------------------------------------


def _make_samples(prices_by_offset: list[tuple[float, float]]) -> list[ProbabilitySample]:
    now = _utc_now()
    return [
        ProbabilitySample(
            market_id="m1",
            token_id="t1",
            timestamp=now - timedelta(seconds=offset),
            yes_price=price,
            no_price=1.0 - price,
        )
        for offset, price in prices_by_offset
    ]


def test_tick_velocity_up_on_positive_move() -> None:
    samples = _make_samples([(90.0, 0.50), (60.0, 0.50), (30.0, 0.52), (0.0, 0.55)])
    result = compute_tick_velocity(samples, 0.58, velocity_threshold_30s=0.01, velocity_threshold_60s=0.005)
    assert result is not None
    assert result.direction == "UP"
    assert result.source == "tick_velocity"


def test_tick_velocity_down_on_negative_move() -> None:
    samples = _make_samples([(90.0, 0.55), (60.0, 0.54), (30.0, 0.52), (0.0, 0.50)])
    result = compute_tick_velocity(samples, 0.45, velocity_threshold_30s=0.01, velocity_threshold_60s=0.005)
    assert result is not None
    assert result.direction == "DOWN"


def test_tick_velocity_insufficient_samples() -> None:
    samples = _make_samples([(0.0, 0.55)])
    result = compute_tick_velocity(samples, 0.55, min_samples=3)
    assert result is None


def test_tick_velocity_no_movement_no_signal() -> None:
    samples = _make_samples([(90.0, 0.55), (60.0, 0.55), (30.0, 0.55), (0.0, 0.55)])
    result = compute_tick_velocity(samples, 0.55)
    assert result is None


def test_tick_velocity_zero_price_returns_none() -> None:
    samples = _make_samples([(30.0, 0.0)])
    result = compute_tick_velocity(samples, 0.0)
    assert result is None


def test_tick_velocity_uses_threshold_for_selected_window() -> None:
    samples = _make_samples([(90.0, 0.49), (60.0, 0.49), (30.0, 0.50), (0.0, 0.50)])
    result = compute_tick_velocity(
        samples,
        0.506,
        velocity_threshold_30s=0.01,
        velocity_threshold_60s=0.05,
    )
    assert result is None


# ---------------------------------------------------------------------------
# Probability Spike
# ---------------------------------------------------------------------------


def test_probability_spike_fades_high_deviation() -> None:
    prices = [(i * 10.0, 0.50) for i in range(25)]
    samples = _make_samples(prices)
    result = compute_probability_spike(samples, 0.60)
    assert result is not None
    assert result.direction == "DOWN"
    assert result.source == "probability_spike"


def test_probability_spike_fades_low_deviation() -> None:
    prices = [(i * 10.0, 0.50) for i in range(25)]
    samples = _make_samples(prices)
    result = compute_probability_spike(samples, 0.40)
    assert result is not None
    assert result.direction == "UP"


def test_probability_spike_insufficient_samples() -> None:
    samples = _make_samples([(0.0, 0.55)])
    result = compute_probability_spike(samples, 0.55, ma_lookback_samples=20)
    assert result is None


def test_probability_spike_no_deviation_no_signal() -> None:
    prices = [(i * 10.0, 0.50) for i in range(25)]
    samples = _make_samples(prices)
    result = compute_probability_spike(samples, 0.50)
    assert result is None


# ---------------------------------------------------------------------------
# Spot vs Polymarket Divergence
# ---------------------------------------------------------------------------


def test_spot_momentum_up_neutral_zone() -> None:
    result = compute_spot_poly_divergence(spot_momentum=0.005, yes_price=0.50)
    assert result is not None
    assert result.direction == "UP"
    assert result.source == "spot_poly_divergence"


def test_spot_momentum_down_neutral_zone() -> None:
    result = compute_spot_poly_divergence(spot_momentum=-0.005, yes_price=0.50)
    assert result is not None
    assert result.direction == "DOWN"


def test_spot_high_prob_fade_on_weak_momentum() -> None:
    result = compute_spot_poly_divergence(spot_momentum=0.0005, yes_price=0.75)
    assert result is not None
    assert result.direction == "DOWN"


def test_spot_low_prob_fade_on_weak_momentum() -> None:
    result = compute_spot_poly_divergence(spot_momentum=-0.0005, yes_price=0.25)
    assert result is not None
    assert result.direction == "UP"


def test_spot_no_signal_when_high_prob_confirmed() -> None:
    result = compute_spot_poly_divergence(spot_momentum=0.01, yes_price=0.80)
    assert result is None


def test_spot_no_signal_when_low_prob_confirmed() -> None:
    result = compute_spot_poly_divergence(spot_momentum=-0.01, yes_price=0.20)
    assert result is None


def test_spot_no_signal_moderate_zone() -> None:
    result = compute_spot_poly_divergence(spot_momentum=0.002, yes_price=0.60)
    assert result is None


def test_spot_momentum_helper() -> None:
    candles = [[0, 0, 0, 0, 100.0, 0], [0, 0, 0, 0, 110.0, 0]]
    assert compute_spot_momentum(candles) == pytest.approx(0.10)


def test_spot_momentum_insufficient_candles() -> None:
    assert compute_spot_momentum([]) == 0.0
    assert compute_spot_momentum([[0, 0, 0, 0, 100.0, 0]]) == 0.0


# ---------------------------------------------------------------------------
# Deribit PCR
# ---------------------------------------------------------------------------


def test_pcr_bullish_high_ratio_contrarian_fear() -> None:
    result = compute_deribit_pcr_signal(put_call_ratio=1.5, total_open_interest=500.0)
    assert result is not None
    assert result.direction == "UP"


def test_pcr_bearish_low_ratio_contrarian_greed() -> None:
    result = compute_deribit_pcr_signal(put_call_ratio=0.50, total_open_interest=500.0)
    assert result is not None
    assert result.direction == "DOWN"


def test_pcr_no_signal_neutral_ratio() -> None:
    result = compute_deribit_pcr_signal(put_call_ratio=1.0, total_open_interest=500.0)
    assert result is None


def test_pcr_no_signal_no_data() -> None:
    result = compute_deribit_pcr_signal(None, None)
    assert result is None


def test_pcr_low_open_interest_skipped() -> None:
    result = compute_deribit_pcr_signal(put_call_ratio=0.50, total_open_interest=50.0, min_open_interest=100.0)
    assert result is None


# ---------------------------------------------------------------------------
# Fear & Greed
# ---------------------------------------------------------------------------


def test_fear_greed_extreme_fear_bullish() -> None:
    result = compute_fear_greed_signal(15.0)
    assert result is not None
    assert result.direction == "UP"


def test_fear_greed_extreme_greed_bearish() -> None:
    result = compute_fear_greed_signal(85.0)
    assert result is not None
    assert result.direction == "DOWN"


def test_fear_greed_neutral_no_signal() -> None:
    result = compute_fear_greed_signal(50.0)
    assert result is None


def test_fear_greed_no_data() -> None:
    result = compute_fear_greed_signal(None)
    assert result is None


# ---------------------------------------------------------------------------
# Fusion
# ---------------------------------------------------------------------------


def _signal(source: str, direction: str, confidence: float, score: float, weight: float) -> MarketSignal:
    return MarketSignal(
        source=source,
        direction=direction,  # type: ignore[arg-type]
        confidence=confidence,
        score=score,
        weight=weight,
    )


def test_fusion_empty_signals_returns_neutral() -> None:
    result = fuse_market_signals([])
    assert result.direction == "NEUTRAL"
    assert not result.actionable


def test_fusion_dominant_up() -> None:
    sigs = [
        _signal("orderbook", "UP", 0.8, 80.0, 0.3),
        _signal("velocity", "UP", 0.6, 60.0, 0.25),
        _signal("spike", "DOWN", 0.5, 50.0, 0.12),
    ]
    result = fuse_market_signals(sigs)
    assert result.direction == "UP"
    assert result.score > 0
    assert result.up_contribution > result.down_contribution


def test_fusion_dominant_down() -> None:
    sigs = [
        _signal("orderbook", "DOWN", 0.8, 80.0, 0.3),
        _signal("divergence", "DOWN", 0.7, 70.0, 0.18),
        _signal("velocity", "UP", 0.4, 40.0, 0.25),
    ]
    result = fuse_market_signals(sigs)
    assert result.direction == "DOWN"


def test_fusion_all_neutral_returns_neutral() -> None:
    sigs = [
        _signal("orderbook", "NEUTRAL", 0.0, 0.0, 0.3),
    ]
    result = fuse_market_signals(sigs)
    assert result.direction == "NEUTRAL"
    assert not result.actionable


def test_fusion_actionable_when_above_threshold() -> None:
    sigs = [
        _signal("orderbook", "UP", 0.9, 90.0, 0.3),
        _signal("velocity", "UP", 0.8, 80.0, 0.25),
    ]
    result = fuse_market_signals(sigs, min_fusion_score=60.0, min_fusion_confidence=0.55)
    assert result.actionable


def test_fusion_not_actionable_below_threshold() -> None:
    sigs = [
        _signal("orderbook", "UP", 0.4, 30.0, 0.3),
    ]
    result = fuse_market_signals(sigs, min_fusion_score=60.0, min_fusion_confidence=0.55)
    assert not result.actionable


# ---------------------------------------------------------------------------
# Config round-trip
# ---------------------------------------------------------------------------


def test_config_round_trip_preserves_new_fields() -> None:
    from src.btc_auto import BTCAutoConfig

    original = BTCAutoConfig.from_mapping(
        {
            "market_signal_layer": {
                "mode": "shadow",
                "weights": {"orderbook_imbalance": 0.35},
            }
        }
    )
    assert original.market_signal_layer.mode == "shadow"
    assert original.market_signal_layer.weights.orderbook_imbalance == 0.35

    serialized = original.as_dict()
    msl_dict = serialized.get("market_signal_layer")
    assert isinstance(msl_dict, dict)
    assert msl_dict.get("mode") == "shadow"
    assert isinstance(msl_dict.get("weights"), dict)
    assert msl_dict["weights"]["orderbook_imbalance"] == 0.35


def test_config_invalid_mode_falls_back_to_shadow() -> None:
    from src.btc_auto import BTCAutoConfig

    cfg = BTCAutoConfig.from_mapping(
        {"market_signal_layer": {"mode": "invalid_mode"}}
    )
    assert cfg.market_signal_layer.mode == "shadow"


def test_config_disabled_deribit_and_fear_greed_by_default() -> None:
    from src.btc_auto import BTCAutoConfig

    cfg = BTCAutoConfig.from_mapping({})
    assert cfg.market_signal_layer.deribit_pcr.enabled is False
    assert cfg.market_signal_layer.fear_greed.enabled is False


def test_config_new_bayesian_lr_fields_default() -> None:
    from src.btc_auto import BTCAutoConfig

    cfg = BTCAutoConfig.from_mapping({})
    assert cfg.bayesian_gate.lr_orderbook_support == 1.6
    assert cfg.bayesian_gate.lr_orderbook_against == 0.65
    assert cfg.bayesian_gate.lr_tick_velocity_support == 1.5
    assert cfg.bayesian_gate.lr_probability_spike_support == 1.2
