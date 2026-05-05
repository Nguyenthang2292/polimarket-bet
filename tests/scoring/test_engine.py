import pytest

from src.scoring.engine import ScoringEngine


def test_edge_score_calculation() -> None:
    engine = ScoringEngine()
    score = engine.compute(
        market_id="mkt-001",
        implied_prob_market=0.60,
        implied_prob_grok=0.75,
        agreement_ratio=0.72,
        source_quality=0.85,
        signal_stability=0.80,
        liquidity=100_000,
    )
    assert score.edge_score == pytest.approx(0.15, abs=0.001)


def test_final_confidence_weighted_sum() -> None:
    engine = ScoringEngine()
    score = engine.compute(
        market_id="mkt-001",
        implied_prob_market=0.60,
        implied_prob_grok=0.75,
        agreement_ratio=0.80,
        source_quality=0.90,
        signal_stability=0.85,
        liquidity=200_000,
    )
    assert 0.0 <= score.final_confidence <= 1.0
    assert score.final_confidence > 0.75


def test_agreement_ratio_is_support_metric_not_hard_gate() -> None:
    engine = ScoringEngine()
    score = engine.compute(
        market_id="mkt-001",
        implied_prob_market=0.60,
        implied_prob_grok=0.80,
        agreement_ratio=0.30,
        source_quality=0.95,
        signal_stability=0.95,
        liquidity=200_000,
    )
    assert score.passes_gate is True
    assert score.meets_confidence_gate is True
    assert score.meets_edge_gate is True


def test_confidence_gate_passes() -> None:
    engine = ScoringEngine()
    score = engine.compute(
        market_id="mkt-001",
        implied_prob_market=0.55,
        implied_prob_grok=0.72,
        agreement_ratio=0.65,
        source_quality=0.80,
        signal_stability=0.75,
        liquidity=50_000,
    )
    assert score.passes_gate is True
    assert score.meets_confidence_gate is True
    assert score.meets_edge_gate is True


def test_low_support_metrics_fail_confidence_gate() -> None:
    engine = ScoringEngine()
    score = engine.compute(
        market_id="mkt-001",
        implied_prob_market=0.55,
        implied_prob_grok=0.75,
        agreement_ratio=0.05,
        source_quality=0.10,
        signal_stability=0.10,
        liquidity=500,
    )
    assert score.meets_edge_gate is True
    assert score.meets_confidence_gate is False
    assert score.passes_gate is False


def test_low_liquidity_penalizes_confidence() -> None:
    engine = ScoringEngine()
    score_high_liq = engine.compute("m", 0.55, 0.72, 0.70, 0.80, 0.75, 500_000)
    score_low_liq = engine.compute("m", 0.55, 0.72, 0.70, 0.80, 0.75, 500)
    assert score_high_liq.final_confidence > score_low_liq.final_confidence


def test_negative_edge_with_sufficient_magnitude_passes_for_no_side() -> None:
    engine = ScoringEngine()
    score = engine.compute(
        market_id="mkt-001",
        implied_prob_market=0.70,
        implied_prob_grok=0.62,
        agreement_ratio=0.75,
        source_quality=0.80,
        signal_stability=0.78,
        liquidity=100_000,
    )

    assert score.side == "NO"
    assert score.edge_score == pytest.approx(-0.08)
    assert score.meets_edge_gate is True
    assert score.passes_gate is True


def test_negative_edge_with_small_magnitude_fails_edge_gate() -> None:
    engine = ScoringEngine()
    score = engine.compute(
        market_id="mkt-001",
        implied_prob_market=0.70,
        implied_prob_grok=0.67,
        agreement_ratio=0.75,
        source_quality=0.80,
        signal_stability=0.78,
        liquidity=100_000,
    )

    assert score.side == "NO"
    assert score.edge_score == pytest.approx(-0.03)
    assert score.meets_edge_gate is False
    assert score.passes_gate is False

