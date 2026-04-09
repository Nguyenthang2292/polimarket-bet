from __future__ import annotations

import math
from types import SimpleNamespace

import pytest

from src.hedge.monte_carlo import HedgeMonteCarloEngine
from src.hedge.runtime_config import build_hedge_runtime_config, default_hedge_runtime_config_payload


def _engine() -> HedgeMonteCarloEngine:
    payload = default_hedge_runtime_config_payload()
    payload["monte_carlo"]["interactive_paths"] = 200
    cfg = build_hedge_runtime_config(payload)
    return HedgeMonteCarloEngine(runtime_config=cfg, seed=123)


def _logistic(value: float) -> float:
    bounded = max(-60.0, min(60.0, float(value)))
    return 1.0 / (1.0 + math.exp(-bounded))


def test_monte_carlo_outputs_distribution_stats() -> None:
    engine = _engine()
    result = engine.run(
        mode="balanced",
        candidate_weights_a=[0.5],
        total_capital=20.0,
        entry_price_a=0.45,
        entry_price_b=0.55,
        fee_rate_a=0.01,
        fee_rate_b=0.01,
        slippage_rate_a=0.01,
        slippage_rate_b=0.01,
        p_model_a=0.52,
        p_mkt_a=0.50,
        hrs=0.60,
        high_prob_leg="a",
        delta_cap=0.08,
    )

    stats = result.stats
    assert result.selected_weight_a == pytest.approx(0.5)
    assert 0.0 <= stats.prob_profit <= 1.0
    assert 0.0 <= stats.prob_breakeven_or_better <= 1.0
    assert 0.0 <= stats.mc_risk_score <= 1.0
    assert stats.p5_pnl <= stats.p50_pnl <= stats.p95_pnl
    assert stats.max_draw_proxy <= stats.p5_pnl


def test_mc_risk_score_formula_components_match_design() -> None:
    engine = _engine()
    result = engine.run(
        mode="balanced",
        candidate_weights_a=[0.5],
        total_capital=20.0,
        entry_price_a=0.45,
        entry_price_b=0.55,
        fee_rate_a=0.01,
        fee_rate_b=0.01,
        slippage_rate_a=0.01,
        slippage_rate_b=0.01,
        p_model_a=0.52,
        p_mkt_a=0.50,
        hrs=0.60,
        high_prob_leg="a",
        delta_cap=0.08,
    )

    stats = result.stats
    mc_p50_component = _logistic(10.0 * (stats.p50_pnl / 20.0))
    mc_tail_component = _logistic(10.0 * (stats.cvar_95 / 20.0))
    expected = max(
        0.0,
        min(
            1.0,
            0.50 * stats.prob_profit
            + 0.30 * mc_p50_component
            + 0.20 * mc_tail_component,
        ),
    )

    assert stats.mc_risk_score == pytest.approx(expected)


def test_mode_specific_candidate_selection_returns_one_of_candidates() -> None:
    engine = _engine()
    result = engine.run(
        mode="safestest",
        candidate_weights_a=[0.50, 0.60, 0.70],
        total_capital=20.0,
        entry_price_a=0.55,
        entry_price_b=0.45,
        fee_rate_a=0.01,
        fee_rate_b=0.01,
        slippage_rate_a=0.01,
        slippage_rate_b=0.01,
        p_model_a=0.54,
        p_mkt_a=0.52,
        hrs=0.65,
        high_prob_leg="a",
        delta_cap=0.09,
    )

    assert result.selected_weight_a in {0.50, 0.60, 0.70}


def test_safestest_objective_prefers_conditional_high_prob_win_outcome(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = _engine()
    total_capital = 20.0
    stats_by_weight = {
        0.55: SimpleNamespace(
            prob_breakeven_or_better=0.20,
            p50_pnl=-1.00,
            p95_pnl=0.0,
            cvar_95=0.0,
            mc_risk_score=0.0,
            high_prob_win_prob_breakeven_or_better=1.00,
            high_prob_win_p50_pnl=0.10,
        ),
        0.60: SimpleNamespace(
            prob_breakeven_or_better=0.90,
            p50_pnl=0.00,
            p95_pnl=0.0,
            cvar_95=0.0,
            mc_risk_score=0.0,
            high_prob_win_prob_breakeven_or_better=0.00,
            high_prob_win_p50_pnl=5.00,
        ),
    }

    def _fake_simulate_candidate(**kwargs: float) -> SimpleNamespace:
        weight_a = round(float(kwargs["stake_a"]) / total_capital, 2)
        return stats_by_weight[weight_a]

    monkeypatch.setattr(engine, "_simulate_candidate", _fake_simulate_candidate)

    result = engine.run(
        mode="safestest",
        candidate_weights_a=[0.55, 0.60],
        total_capital=total_capital,
        entry_price_a=0.55,
        entry_price_b=0.45,
        fee_rate_a=0.01,
        fee_rate_b=0.01,
        slippage_rate_a=0.01,
        slippage_rate_b=0.01,
        p_model_a=0.60,
        p_mkt_a=0.58,
        hrs=0.65,
        high_prob_leg="a",
        delta_cap=0.08,
    )

    assert result.selected_weight_a == pytest.approx(0.55)
