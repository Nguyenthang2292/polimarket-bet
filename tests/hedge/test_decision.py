from __future__ import annotations

import math

import pytest

from src.hedge.decision import HedgeDecisionEngine
from src.hedge.runtime_config import build_hedge_runtime_config, default_hedge_runtime_config_payload


def _engine() -> HedgeDecisionEngine:
    cfg = build_hedge_runtime_config(default_hedge_runtime_config_payload())
    return HedgeDecisionEngine(runtime_config=cfg)


def _net_from_ev_roi(ev_roi: float, *, total_capital: float = 20.0) -> float:
    return ev_roi * total_capital


def _ev_roi_from_score(score: float, k: float = 20.0) -> float:
    return math.log(score / (1.0 - score)) / k


def test_ev_sigmoid_monotonic_k20() -> None:
    engine = _engine()

    low = engine.evaluate(
        net_if_a_wins=_net_from_ev_roi(-0.05),
        net_if_b_wins=_net_from_ev_roi(-0.05),
        total_capital=20.0,
        p_model_a=0.5,
        p_model_b=0.5,
        hrs=0.0,
        mc_risk_score=None,
    )
    mid = engine.evaluate(
        net_if_a_wins=_net_from_ev_roi(0.0),
        net_if_b_wins=_net_from_ev_roi(0.0),
        total_capital=20.0,
        p_model_a=0.5,
        p_model_b=0.5,
        hrs=0.0,
        mc_risk_score=None,
    )
    high = engine.evaluate(
        net_if_a_wins=_net_from_ev_roi(0.05),
        net_if_b_wins=_net_from_ev_roi(0.05),
        total_capital=20.0,
        p_model_a=0.5,
        p_model_b=0.5,
        hrs=0.0,
        mc_risk_score=None,
    )

    assert low.ev_score < mid.ev_score < high.ev_score
    assert mid.ev_score == pytest.approx(0.5)


def test_base_hybrid_formula_70_30() -> None:
    engine = _engine()
    decision = engine.evaluate(
        net_if_a_wins=0.0,
        net_if_b_wins=0.0,
        total_capital=20.0,
        p_model_a=0.5,
        p_model_b=0.5,
        hrs=1.0,
        mc_risk_score=None,
    )

    assert decision.base_hybrid_score == pytest.approx(0.65)


def test_final_hybrid_blend_with_mc_weight() -> None:
    engine = _engine()
    decision = engine.evaluate(
        net_if_a_wins=0.0,
        net_if_b_wins=0.0,
        total_capital=20.0,
        p_model_a=0.5,
        p_model_b=0.5,
        hrs=1.0,
        mc_risk_score=0.20,
    )

    expected = (0.8 * 0.65) + (0.2 * 0.20)
    assert decision.final_hybrid_score == pytest.approx(expected)


def test_boundary_labels_and_execute_threshold() -> None:
    engine = _engine()

    ev_roi_048 = _ev_roi_from_score(0.48 / 0.70)
    at_048 = engine.evaluate(
        net_if_a_wins=_net_from_ev_roi(ev_roi_048),
        net_if_b_wins=_net_from_ev_roi(ev_roi_048),
        total_capital=20.0,
        p_model_a=0.5,
        p_model_b=0.5,
        hrs=0.0,
        mc_risk_score=None,
    )
    assert at_048.final_hybrid_score == pytest.approx(0.48, abs=1e-6)
    assert at_048.hybrid_label == "Marginal Hedge"
    assert at_048.execute_allowed is True

    ev_roi_068 = _ev_roi_from_score(0.68 / 0.70)
    at_068 = engine.evaluate(
        net_if_a_wins=_net_from_ev_roi(ev_roi_068),
        net_if_b_wins=_net_from_ev_roi(ev_roi_068),
        total_capital=20.0,
        p_model_a=0.5,
        p_model_b=0.5,
        hrs=0.0,
        mc_risk_score=None,
    )
    assert at_068.final_hybrid_score == pytest.approx(0.68, abs=1e-6)
    assert at_068.hybrid_label == "Strong Hedge"
    assert at_068.execute_allowed is True

    ev_roi_047 = _ev_roi_from_score(0.47 / 0.70)
    below = engine.evaluate(
        net_if_a_wins=_net_from_ev_roi(ev_roi_047),
        net_if_b_wins=_net_from_ev_roi(ev_roi_047),
        total_capital=20.0,
        p_model_a=0.5,
        p_model_b=0.5,
        hrs=0.0,
        mc_risk_score=None,
    )
    assert below.final_hybrid_score == pytest.approx(0.47, abs=1e-6)
    assert below.hybrid_label == "Below Threshold"
    assert below.execute_allowed is False
