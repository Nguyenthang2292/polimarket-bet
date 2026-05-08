from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from src.btc_auto import BrownianGateConfig
from src.btc_auto.ev_engine import (
    BayesianEvidence,
    calculate_clob_fee_per_share,
    check_brownian_gate,
    calculate_ev,
    calculate_kelly_size,
    check_longshot,
    compute_realized_vol,
    estimate_brownian_probability,
    route_execution_mode,
    update_bayesian,
)


@dataclass(slots=True)
class _Signal:
    direction: str
    breakdown: dict[str, Any]


@dataclass(slots=True)
class _Market:
    yes_price: float
    no_price: float


@dataclass(slots=True)
class _BayesConfig:
    lr_market_consensus_support: float = 2.5
    lr_market_consensus_against: float = 0.4
    lr_volume_spike_support: float = 1.8
    lr_volume_spike_against: float = 0.6
    lr_rsi_alignment: float = 1.5
    lr_rsi_divergence: float = 0.7
    lr_orderbook_support: float = 1.6
    lr_orderbook_against: float = 0.65
    lr_tick_velocity_support: float = 1.5
    lr_tick_velocity_against: float = 0.70
    lr_spot_poly_support: float = 1.4
    lr_spot_poly_against: float = 0.75
    lr_probability_spike_support: float = 1.2
    lr_probability_spike_against: float = 0.80


def test_calculate_ev_passes_when_edge_is_positive() -> None:
    result = calculate_ev(0.40, 0.70)

    assert result.passes is True
    assert result.ev == 0.3
    assert result.roi == 75.0


def test_calculate_ev_with_zero_fee_matches_baseline() -> None:
    baseline = calculate_ev(0.40, 0.70)
    with_fee_arg = calculate_ev(0.40, 0.70, fee_rate=0.0)

    assert with_fee_arg == baseline


def test_calculate_ev_fee_reduces_profit() -> None:
    no_fee = calculate_ev(0.40, 0.70, fee_rate=0.0)
    with_fee = calculate_ev(0.40, 0.70, fee_rate=0.02)

    assert with_fee.ev < no_fee.ev
    assert with_fee.roi < no_fee.roi


def test_calculate_ev_fee_can_flip_positive_to_negative() -> None:
    result = calculate_ev(0.49, 0.50, min_ev_threshold=0.0, fee_rate=0.05)

    assert result.ev < 0.0
    assert result.passes is False


def test_calculate_ev_fee_backward_compatible() -> None:
    result = calculate_ev(0.49, 0.50)

    assert result.ev == 0.01


def test_calculate_clob_fee_per_share_converts_base_fee_units() -> None:
    fee = calculate_clob_fee_per_share(0.50, 1000)

    assert fee == 0.025


def test_check_longshot_blocks_low_price_and_boosts_near_certainty() -> None:
    blocked = check_longshot(0.05, 0.10, 0.90)
    boosted = check_longshot(0.95, 0.10, 0.90)

    assert blocked.passes is False
    assert blocked.is_longshot is True
    assert blocked.mispricing_pct == -8.0
    assert boosted.passes is True
    assert boosted.priority_boost is True


def test_update_bayesian_chains_evidence_and_updates_posterior() -> None:
    signal = _Signal(
        direction="UP",
        breakdown={"rsi_value": 32.0, "volume_value": 2.0},
    )
    market = _Market(yes_price=0.84, no_price=0.16)

    result = update_bayesian(prior=0.55, signal=signal, market=market, config=_BayesConfig())

    assert result.prior == 0.55
    assert result.posterior > result.prior
    assert [item.label for item in result.evidence_log] == [
        "market_consensus_support",
        "volume_spike_support",
        "rsi_alignment",
    ]
    assert all(isinstance(item, BayesianEvidence) for item in result.evidence_log)


def test_update_bayesian_applies_actionable_external_support() -> None:
    signal = _Signal(
        direction="UP",
        breakdown={
            "rsi_value": 50.0,
            "volume_value": 1.0,
            "external_mode": "confirm",
            "external_actionable": 1.0,
            "external_direction": "UP",
            "external_orderbook_imbalance": 80.0,
            "external_tick_velocity": 70.0,
        },
    )
    market = _Market(yes_price=0.50, no_price=0.50)

    result = update_bayesian(prior=0.55, signal=signal, market=market, config=_BayesConfig())

    assert result.posterior > result.prior
    assert [item.label for item in result.evidence_log] == [
        "external_orderbook_support",
        "external_tick_velocity_support",
    ]


def test_update_bayesian_ignores_external_shadow_mode() -> None:
    signal = _Signal(
        direction="UP",
        breakdown={
            "external_mode": "shadow",
            "external_actionable": 1.0,
            "external_direction": "UP",
            "external_orderbook_imbalance": 80.0,
        },
    )
    market = _Market(yes_price=0.50, no_price=0.50)

    result = update_bayesian(prior=0.55, signal=signal, market=market, config=_BayesConfig())

    assert result.posterior == result.prior
    assert result.evidence_log == []


def test_route_execution_mode_honors_override_and_maker_zone() -> None:
    overridden = route_execution_mode(0.53, config_override="limit_gtc")
    maker_zone = route_execution_mode(0.52)
    outside_zone = route_execution_mode(0.71)

    assert overridden.recommended_mode == "limit_gtc"
    assert maker_zone.recommended_mode == "limit_gtc"
    assert maker_zone.is_maker_zone is True
    assert outside_zone.recommended_mode == "market_like_fok"


def test_calculate_kelly_size_uses_probability_not_score() -> None:
    result = calculate_kelly_size(
        probability=0.80,
        probability_source="posterior_probability",
        entry_price=0.50,
        bankroll=100.0,
        kelly_fraction=0.25,
        max_single_bet_usdc=100.0,
        fallback_amount=1.0,
    )

    assert result.probability_source == "posterior_probability"
    assert result.amount > 1.0
    assert result.kelly_full > 0.0


def test_estimate_brownian_probability_unit_check() -> None:
    prob = estimate_brownian_probability(0.05, 300.0, 0.12)

    assert 0.65 < prob < 0.70


def test_brownian_probability_saturates_large_delta() -> None:
    prob = estimate_brownian_probability(0.50, 300.0, 0.12)

    assert prob == 0.99


def test_compute_realized_vol_falls_back_on_insufficient_candles() -> None:
    assert compute_realized_vol([[0.0, 1.0, 1.0, 1.0, 100.0, 1.0]], reference_vol=0.14) == 0.14


def test_brownian_gate_blocks_small_delta() -> None:
    candles = _candles([100.0, 100.1, 100.2])

    result = check_brownian_gate(
        direction="UP",
        candles=candles,
        time_remaining_sec=300.0,
        entry_price=0.60,
        config=BrownianGateConfig(min_btc_delta_pct=0.01),
    )

    assert result.passes is False
    assert result.skip_reason == "delta_too_small"


def test_brownian_gate_direction_misalignment_caps_prob() -> None:
    candles = _candles([105.0, 104.0, 103.0, 102.0, 101.0, 100.0])

    result = check_brownian_gate(
        direction="UP",
        candles=candles,
        time_remaining_sec=300.0,
        entry_price=0.40,
        config=BrownianGateConfig(min_bm_probability=0.40, min_btc_delta_pct=0.001),
    )

    assert result.directional_aligned is False
    assert result.bm_probability <= 0.50


def test_brownian_gate_passes_with_large_aligned_delta_and_margin() -> None:
    candles = _candles([100.0, 101.0, 102.0, 103.0, 104.0, 105.0])

    result = check_brownian_gate(
        direction="UP",
        candles=candles,
        time_remaining_sec=300.0,
        entry_price=0.60,
        config=BrownianGateConfig(min_bm_probability=0.65, margin_of_safety=0.85, min_btc_delta_pct=0.001),
    )

    assert result.passes is True
    assert result.skip_reason == ""


def _candles(closes: list[float]) -> list[list[float]]:
    return [[float(idx), close, close, close, close, 1.0] for idx, close in enumerate(closes)]
