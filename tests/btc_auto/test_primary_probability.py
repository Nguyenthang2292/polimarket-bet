from __future__ import annotations

from datetime import datetime, timedelta, timezone

from src.btc_auto import PrimaryProbabilityConfig
from src.btc_auto.primary_probability import (
    PriceObservation,
    PrimaryProbabilityEngine,
    PrimaryProbabilityInput,
    build_observations_from_candles,
    compute_black_scholes_binary_probability,
    compute_ewma_sigma,
    compute_momentum_roc,
    compute_reversion_signal,
)


def _observations(
    *,
    start: float = 100.0,
    step: float = 0.10,
    count: int = 60,
) -> list[PriceObservation]:
    now = datetime.now(timezone.utc) - timedelta(seconds=count)
    return [
        PriceObservation(
            timestamp=now + timedelta(seconds=idx),
            price=start + (step * idx),
        )
        for idx in range(count)
    ]


def test_black_scholes_probability_directionality() -> None:
    up_prob = compute_black_scholes_binary_probability(
        spot_price=105.0,
        strike_price=100.0,
        sigma_annual=0.5,
        time_remaining_sec=300.0,
        seconds_per_year=365.0 * 24.0 * 3600.0,
    )
    down_prob = compute_black_scholes_binary_probability(
        spot_price=95.0,
        strike_price=100.0,
        sigma_annual=0.5,
        time_remaining_sec=300.0,
        seconds_per_year=365.0 * 24.0 * 3600.0,
    )

    assert up_prob > 0.5
    assert down_prob < 0.5


def test_compute_ewma_sigma_returns_positive_values() -> None:
    config = PrimaryProbabilityConfig(min_observations=5)
    sigma, mean_sigma = compute_ewma_sigma(_observations(), config)

    assert sigma > 0.0
    assert mean_sigma > 0.0


def test_build_observations_from_candles_parses_timestamp_units() -> None:
    candles = [
        [1715000000000, 100.0, 101.0, 99.0, 100.5, 10.0],
        [1715000060000, 100.5, 101.5, 100.0, 101.0, 9.0],
    ]
    observations = build_observations_from_candles(candles)

    assert len(observations) == 2
    assert observations[0].price == 100.5


def test_primary_engine_passes_on_clear_upside_case() -> None:
    config = PrimaryProbabilityConfig(
        min_observations=20,
        direction_threshold=0.55,
        dead_zone=0.01,
        min_edge_pp=0.01,
        min_margin_pp=0.01,
        min_ev_threshold=0.0,
    )
    engine = PrimaryProbabilityEngine(config)
    data = PrimaryProbabilityInput(
        symbol="BTC/USDT",
        current_price=106.0,
        strike_price=100.0,
        closes_at=datetime.now(timezone.utc) + timedelta(seconds=300),
        observations=_observations(start=100.0, step=0.12, count=80),
        market_up_price=0.45,
        market_down_price=0.55,
    )

    result = engine.evaluate(data)

    assert result.passes is True
    assert result.direction == "UP"
    assert result.trade_probability > 0.5
    assert result.skip_reason == ""


def test_primary_engine_abstains_on_missing_strike() -> None:
    config = PrimaryProbabilityConfig(min_observations=5)
    engine = PrimaryProbabilityEngine(config)
    data = PrimaryProbabilityInput(
        symbol="BTC/USDT",
        current_price=100.0,
        strike_price=None,
        closes_at=datetime.now(timezone.utc) + timedelta(seconds=300),
        observations=_observations(count=20),
        market_up_price=0.5,
        market_down_price=0.5,
    )

    result = engine.evaluate(data)

    assert result.passes is False
    assert result.skip_reason == "missing_strike"


def test_primary_engine_dead_zone_abstention() -> None:
    config = PrimaryProbabilityConfig(
        min_observations=20,
        dead_zone=0.49,
        min_edge_pp=0.0,
        min_margin_pp=0.0,
        min_ev_threshold=0.0,
    )
    result = PrimaryProbabilityEngine(config).evaluate(
        PrimaryProbabilityInput(
            symbol="BTC/USDT",
            current_price=100.0,
            strike_price=100.0,
            closes_at=datetime.now(timezone.utc) + timedelta(seconds=300),
            observations=_observations(start=100.0, step=0.001, count=80),
            market_up_price=0.50,
            market_down_price=0.50,
        )
    )

    assert result.passes is False
    assert result.skip_reason == "dead_zone"


def test_primary_engine_sigma_anomaly_abstention() -> None:
    config = PrimaryProbabilityConfig(
        min_observations=20,
        sigma_multiplier=1.01,
        dead_zone=0.0,
    )
    observations = _observations(start=100.0, step=0.001, count=79)
    observations.append(
        PriceObservation(
            timestamp=observations[-1].timestamp + timedelta(seconds=1),
            price=120.0,
        )
    )
    result = PrimaryProbabilityEngine(config).evaluate(
        PrimaryProbabilityInput(
            symbol="BTC/USDT",
            current_price=120.0,
            strike_price=100.0,
            closes_at=datetime.now(timezone.utc) + timedelta(seconds=300),
            observations=observations,
            market_up_price=0.20,
            market_down_price=0.80,
        )
    )

    assert result.passes is False
    assert result.skip_reason == "sigma_anomaly"
    assert result.sigma_annual > result.mean_sigma_annual


def test_primary_engine_near_expiry_guard_ignores_adjustments() -> None:
    observations = _observations(start=100.0, step=0.10, count=80)
    config = PrimaryProbabilityConfig(
        min_observations=20,
        near_expiry_guard_sec=10.0,
        dead_zone=0.0,
        direction_threshold=0.50,
        min_edge_pp=0.0,
        min_margin_pp=0.0,
        min_ev_threshold=0.0,
    )
    result = PrimaryProbabilityEngine(config).evaluate(
        PrimaryProbabilityInput(
            symbol="BTC/USDT",
            current_price=observations[-1].price,
            strike_price=100.0,
            closes_at=datetime.now(timezone.utc) + timedelta(seconds=5),
            observations=observations,
            market_up_price=0.01,
            market_down_price=0.99,
        )
    )

    assert compute_momentum_roc(observations, config.momentum_lookback) != 0.0
    assert compute_reversion_signal(observations, config.reversion_lookback) != 0.0
    assert result.momentum_roc == 0.0
    assert result.reversion_signal == 0.0
    assert result.final_probability == result.base_probability


def test_primary_engine_edge_too_small_abstention() -> None:
    config = PrimaryProbabilityConfig(
        min_observations=20,
        direction_threshold=0.55,
        dead_zone=0.0,
        min_edge_pp=0.90,
        min_margin_pp=0.0,
        min_ev_threshold=0.0,
    )
    result = PrimaryProbabilityEngine(config).evaluate(
        PrimaryProbabilityInput(
            symbol="BTC/USDT",
            current_price=106.0,
            strike_price=100.0,
            closes_at=datetime.now(timezone.utc) + timedelta(seconds=300),
            observations=_observations(start=100.0, step=0.12, count=80),
            market_up_price=0.45,
            market_down_price=0.55,
        )
    )

    assert result.passes is False
    assert result.skip_reason == "edge_too_small"


def test_primary_engine_margin_too_small_abstention() -> None:
    config = PrimaryProbabilityConfig(
        min_observations=20,
        direction_threshold=0.55,
        dead_zone=0.0,
        min_edge_pp=0.0,
        min_margin_pp=0.90,
        min_ev_threshold=0.0,
    )
    result = PrimaryProbabilityEngine(config).evaluate(
        PrimaryProbabilityInput(
            symbol="BTC/USDT",
            current_price=106.0,
            strike_price=100.0,
            closes_at=datetime.now(timezone.utc) + timedelta(seconds=300),
            observations=_observations(start=100.0, step=0.12, count=80),
            market_up_price=0.45,
            market_down_price=0.55,
        )
    )

    assert result.passes is False
    assert result.skip_reason == "margin_too_small"


def test_primary_engine_ev_too_small_includes_fee() -> None:
    config = PrimaryProbabilityConfig(
        min_observations=20,
        direction_threshold=0.55,
        dead_zone=0.0,
        min_edge_pp=0.0,
        min_margin_pp=0.0,
        min_ev_threshold=0.095,
    )
    common = {
        "symbol": "BTC/USDT",
        "current_price": 106.0,
        "strike_price": 100.0,
        "closes_at": datetime.now(timezone.utc) + timedelta(seconds=300),
        "observations": _observations(start=100.0, step=0.12, count=80),
        "market_up_price": 0.90,
        "market_down_price": 0.10,
    }
    no_fee = PrimaryProbabilityEngine(config).evaluate(PrimaryProbabilityInput(**common, fee_rate=0.0))
    with_fee = PrimaryProbabilityEngine(config).evaluate(PrimaryProbabilityInput(**common, fee_rate=1000.0))

    assert no_fee.passes is True
    assert with_fee.passes is False
    assert with_fee.skip_reason == "ev_too_small"
    assert with_fee.ev < no_fee.ev
