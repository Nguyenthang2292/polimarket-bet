from __future__ import annotations

import pytest

from src.hedge.runtime_config import build_hedge_runtime_config, default_hedge_runtime_config_payload
from src.hedge.sizing import HedgeSizingStrategyEngine


def _engine() -> HedgeSizingStrategyEngine:
    cfg = build_hedge_runtime_config(default_hedge_runtime_config_payload())
    return HedgeSizingStrategyEngine(runtime_config=cfg)


def _compute(mode: str, *, market_prob_a: float = 0.40, market_prob_b: float = 0.60):
    return _engine().compute(
        market_prob_a=market_prob_a,
        market_prob_b=market_prob_b,
        entry_price_a=0.40,
        entry_price_b=0.60,
        fee_rate_a=0.0,
        fee_rate_b=0.0,
        slippage_rate_a=0.0,
        slippage_rate_b=0.0,
        total_capital=20.0,
        mode=mode,
    )


def test_balanced_is_fixed_split() -> None:
    result = _compute("balanced")

    assert result.weight_a == pytest.approx(0.5)
    assert result.weight_b == pytest.approx(0.5)
    assert result.stake_a == pytest.approx(10.0)
    assert result.stake_b == pytest.approx(10.0)


def test_aggressive_tilt_to_low_probability_leg_with_bounds() -> None:
    result = _compute("aggressive", market_prob_a=0.40, market_prob_b=0.60)

    assert result.low_prob_leg == "a"
    assert result.weight_a > result.weight_b
    assert result.weight_a == pytest.approx(0.65)
    assert result.weight_b == pytest.approx(0.35)


def test_aggressive_candidate_grid_scans_around_deterministic_target() -> None:
    engine = _engine()
    result = engine.compute(
        market_prob_a=0.20,
        market_prob_b=0.80,
        entry_price_a=0.20,
        entry_price_b=0.80,
        fee_rate_a=0.0,
        fee_rate_b=0.0,
        slippage_rate_a=0.0,
        slippage_rate_b=0.0,
        total_capital=20.0,
        mode="aggressive",
    )

    grid = engine.candidate_weight_grid(
        base_weight_a=result.weight_a,
        mode=result.mode,
        low_prob_leg=result.low_prob_leg,
        high_prob_leg=result.high_prob_leg,
    )

    assert result.weight_a == pytest.approx(0.70)
    assert grid == pytest.approx([0.62, 0.64, 0.66, 0.68, 0.70])


@pytest.mark.parametrize("mode", ["balanced", "aggressive", "safestest"])
def test_total_capital_kept_constant_across_modes(mode: str) -> None:
    result = _compute(mode)

    assert result.stake_a + result.stake_b == pytest.approx(20.0)


def test_safestest_uses_closed_form_when_feasible() -> None:
    engine = _engine()
    result = engine.compute(
        market_prob_a=0.70,
        market_prob_b=0.30,
        entry_price_a=0.60,
        entry_price_b=0.40,
        fee_rate_a=0.0,
        fee_rate_b=0.0,
        slippage_rate_a=0.0,
        slippage_rate_b=0.0,
        total_capital=20.0,
        mode="safestest",
    )

    assert result.high_prob_leg == "a"
    assert result.weight_a == pytest.approx(0.60)
    assert "closed-form weight accepted" in str(result.sizing_note)


def test_safestest_fallback_when_denominator_non_positive() -> None:
    engine = _engine()
    result = engine.compute(
        market_prob_a=0.70,
        market_prob_b=0.30,
        entry_price_a=0.99,
        entry_price_b=0.20,
        fee_rate_a=0.80,
        fee_rate_b=0.0,
        slippage_rate_a=0.40,
        slippage_rate_b=0.0,
        total_capital=20.0,
        mode="safestest",
    )

    assert result.high_prob_leg == "a"
    assert 0.50 <= result.weight_a <= 0.95
    assert "denominator <= 0" in str(result.sizing_note)


def test_safestest_fallback_when_closed_form_infeasible() -> None:
    engine = _engine()
    result = engine.compute(
        market_prob_a=0.70,
        market_prob_b=0.30,
        entry_price_a=0.40,
        entry_price_b=0.60,
        fee_rate_a=0.0,
        fee_rate_b=0.0,
        slippage_rate_a=0.0,
        slippage_rate_b=0.0,
        total_capital=20.0,
        mode="safestest",
    )

    assert result.high_prob_leg == "a"
    assert result.weight_a >= 0.50
    assert "out of range" in str(result.sizing_note)


def test_safestest_reduces_abs_net_if_high_prob_leg_wins_vs_balanced() -> None:
    engine = _engine()
    total_capital = 20.0
    entry_price_a = 0.60

    balanced = engine.compute(
        market_prob_a=0.70,
        market_prob_b=0.30,
        entry_price_a=entry_price_a,
        entry_price_b=0.40,
        fee_rate_a=0.0,
        fee_rate_b=0.0,
        slippage_rate_a=0.0,
        slippage_rate_b=0.0,
        total_capital=total_capital,
        mode="balanced",
    )
    safestest = engine.compute(
        market_prob_a=0.70,
        market_prob_b=0.30,
        entry_price_a=entry_price_a,
        entry_price_b=0.40,
        fee_rate_a=0.0,
        fee_rate_b=0.0,
        slippage_rate_a=0.0,
        slippage_rate_b=0.0,
        total_capital=total_capital,
        mode="safestest",
    )

    balanced_net_high_win = (balanced.stake_a / entry_price_a) - total_capital
    safestest_net_high_win = (safestest.stake_a / entry_price_a) - total_capital

    assert abs(safestest_net_high_win) <= abs(balanced_net_high_win)
