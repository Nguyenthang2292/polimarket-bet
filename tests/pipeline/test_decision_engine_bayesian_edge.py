"""
Regression tests for the Bayesian-dampening / edge-gate interaction.

Fix 1 guarantee: The scoring engine must receive the *raw* (pre-Bayesian)
model probability for edge calculation, not the Bayesian posterior.
Without this fix, the Bayesian updater pulls the effective probability
toward the market price, causing the dampened edge to fall below the
gate even when the raw model edge is well above it.

Fix 2 guarantee: The default edge_score_gate is 0.03, not 0.05.
"""

from datetime import datetime
from typing import Literal

import pytest

from src.db.models import RiskProfileConfig
from src.events.schemas import EnrichedSignalEvent, MarketCandidateEvent
from src.pipeline.decision_engine import DecisionEngine
from src.scoring.engine import DEFAULT_EDGE_SCORE_GATE, ScoringEngine


PROFILE = RiskProfileConfig(
    name="balanced",
    max_loss_day_pct=5.0,
    max_stake_trade_pct=3.0,
    max_open_positions=7,
    kelly_fraction=0.5,
    kelly_cap_pct=5.0,
)


@pytest.fixture(autouse=True)
def _gates_env(monkeypatch: pytest.MonkeyPatch) -> None:
    # Disable EV/longshot gates so these tests only exercise the edge gate.
    monkeypatch.setenv("EV_GATE_ENABLED", "false")
    monkeypatch.setenv("LONGSHOT_GATE_ENABLED", "false")


def _candidate(implied_prob_yes: float = 0.55, liquidity: float = 50_000) -> MarketCandidateEvent:
    return MarketCandidateEvent(
        market_id="m1",
        condition_id="c1",
        token_yes="0xY",
        token_no="0xN",
        sport="nba",
        spread=0.02,
        liquidity=liquidity,
        volume=10_000,
        resolve_time=datetime(2026, 6, 1),
        implied_prob_yes=implied_prob_yes,
    )


def _signal(
    *,
    predicted_yes_probability: float,
    bayesian_posterior: float | None = None,
    agreement: float = 0.75,
    confidence: float = 0.80,
    quality: float = 0.85,
) -> EnrichedSignalEvent:
    """Build a signal optionally carrying a Bayesian posterior."""
    return EnrichedSignalEvent(
        market_id="m1",
        enrichment_status="success",
        enrichment_source="serp",
        agreement_ratio=agreement,
        confidence_score=confidence,
        predicted_yes_probability=predicted_yes_probability,
        # When the Bayesian updater runs it sets base_predicted_yes_probability
        # to the raw value and bayesian_posterior_yes_probability to the
        # dampened posterior.
        base_predicted_yes_probability=predicted_yes_probability if bayesian_posterior is not None else None,
        bayesian_posterior_yes_probability=bayesian_posterior,
        source_quality=quality,
    )


# ---------------------------------------------------------------------------
# Fix 1: scoring uses raw probability, not Bayesian posterior
# ---------------------------------------------------------------------------

def test_edge_scoring_uses_raw_probability_not_bayesian_posterior(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Market: 0.55, raw model: 0.65, Bayesian posterior (dampened): 0.575.

    Raw edge = 10 %, posterior edge = 2.5 %.
    With the old behaviour (posterior used for scoring) the edge gate at 3 %
    would block this trade.  With the fix (raw used for scoring) it passes.
    """
    monkeypatch.setattr("src.config.settings.edge_score_gate", 0.03)

    candidate = _candidate(implied_prob_yes=0.55)
    signal = _signal(
        predicted_yes_probability=0.65,
        bayesian_posterior=0.575,  # dampened toward market
    )

    engine = DecisionEngine(bankroll=10_000, open_positions=0, daily_loss_pct=0.0)
    decision = engine.decide(candidate=candidate, signal=signal, profile=PROFILE, sizing_mode="percent")

    assert decision.action == "ENTER", (
        "Should ENTER: raw edge (10%) >> gate (3%). "
        f"Got SKIP with reasons: {decision.reasons}"
    )


def test_bayesian_posterior_still_used_for_ev_not_scoring(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    The EV gate must use the Bayesian posterior (effective probability), not the
    raw model.

    EV = |your_prob - market_price| (always >= 0 because _resolve_ev_contract
    picks the favorable side).  To discriminate we use a positive threshold
    (0.06) that the dampened posterior can't clear but the raw model could.

    Market = 0.55, raw model = 0.65 → raw EV = 0.10 (YES side).
    Bayesian posterior = 0.56 → posterior EV = 0.01 (YES side) < 0.06 → SKIP.
    """
    monkeypatch.setenv("EV_GATE_ENABLED", "true")
    monkeypatch.setenv("EV_MIN_THRESHOLD", "0.06")
    monkeypatch.setattr("src.config.settings.edge_score_gate", 0.03)

    candidate = _candidate(implied_prob_yes=0.55)
    signal = _signal(
        predicted_yes_probability=0.65,
        bayesian_posterior=0.56,  # dampened — only 1 % posterior EV vs 10 % raw
    )

    engine = DecisionEngine(bankroll=10_000, open_positions=0, daily_loss_pct=0.0)
    decision = engine.decide(candidate=candidate, signal=signal, profile=PROFILE, sizing_mode="percent")

    assert decision.action == "SKIP", (
        "Posterior EV (1 %) should fail the 6 % threshold. "
        f"Got ENTER — EV gate may not be using the posterior. Reasons: {decision.reasons}"
    )
    assert any("EV below threshold" in r for r in decision.reasons), (
        f"Expected EV gate to trigger. Reasons: {decision.reasons}"
    )


def test_no_bayesian_posterior_falls_back_to_raw_for_both_scoring_and_ev(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    When Bayesian updating has not run (no posterior), the raw predicted
    probability should be used for both edge scoring and EV gating, preserving
    the pre-Bayesian behaviour.
    """
    monkeypatch.setattr("src.config.settings.edge_score_gate", 0.03)

    # Raw edge = 12 %, no posterior → should ENTER.
    candidate = _candidate(implied_prob_yes=0.50)
    signal = _signal(predicted_yes_probability=0.62, bayesian_posterior=None)

    engine = DecisionEngine(bankroll=10_000, open_positions=0, daily_loss_pct=0.0)
    decision = engine.decide(candidate=candidate, signal=signal, profile=PROFILE, sizing_mode="percent")

    assert decision.action == "ENTER", f"Reasons: {decision.reasons}"


def test_bayesian_posterior_dampened_edge_below_raw_gate_would_have_blocked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Regression: before Fix 1, the posterior (2 % edge) was used for scoring,
    which failed the old 5 % gate.  With Fix 1 the raw (8 % edge) is used and
    passes the 3 % gate.
    """
    monkeypatch.setattr("src.config.settings.edge_score_gate", 0.03)

    # Market 0.50, raw model 0.58, posterior 0.52 (dampened heavily).
    # Posterior edge: 2 %, raw edge: 8 %.
    candidate = _candidate(implied_prob_yes=0.50)
    signal = _signal(
        predicted_yes_probability=0.58,
        bayesian_posterior=0.52,
    )

    engine = DecisionEngine(bankroll=10_000, open_positions=0, daily_loss_pct=0.0)
    decision = engine.decide(candidate=candidate, signal=signal, profile=PROFILE, sizing_mode="percent")

    assert decision.action == "ENTER", (
        "Raw edge (8 %) should pass gate (3 %). "
        f"Got SKIP: {decision.reasons}"
    )


# ---------------------------------------------------------------------------
# Fix 2: default edge_score_gate is 0.03
# ---------------------------------------------------------------------------

def test_default_edge_score_gate_is_0_03() -> None:
    """
    Confirms the module-level constant and the Settings class field default
    are both 0.03.  We check the Pydantic model field directly because the
    live `settings` singleton may have an env-var override in CI.
    """
    from src.config import Settings

    assert DEFAULT_EDGE_SCORE_GATE == pytest.approx(0.03), (
        f"DEFAULT_EDGE_SCORE_GATE should be 0.03, got {DEFAULT_EDGE_SCORE_GATE}"
    )
    field_default = Settings.model_fields["edge_score_gate"].default
    assert float(field_default) == pytest.approx(0.03), (
        f"Settings.edge_score_gate field default should be 0.03, got {field_default}"
    )


def test_scoring_engine_default_gate_is_0_03(monkeypatch: pytest.MonkeyPatch) -> None:
    """ScoringEngine constructed with no arguments picks up the 0.03 default."""
    monkeypatch.setattr("src.config.settings.edge_score_gate", 0.03)
    engine = ScoringEngine()
    assert engine.edge_score_gate == pytest.approx(0.03)


def test_market_with_3_pct_raw_edge_passes_new_gate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    A 3 % raw edge passes the new 0.03 gate but would have failed the old 0.05.
    """
    monkeypatch.setattr("src.config.settings.edge_score_gate", 0.03)

    candidate = _candidate(implied_prob_yes=0.50)
    signal = _signal(predicted_yes_probability=0.53, bayesian_posterior=None)

    engine = DecisionEngine(bankroll=10_000, open_positions=0, daily_loss_pct=0.0)
    decision = engine.decide(candidate=candidate, signal=signal, profile=PROFILE, sizing_mode="percent")

    assert decision.action == "ENTER", (
        f"3 % edge should pass 0.03 gate. Reasons: {decision.reasons}"
    )


def test_market_with_2_pct_raw_edge_fails_new_gate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A 2 % raw edge is below the 0.03 gate and must still be rejected."""
    monkeypatch.setattr("src.config.settings.edge_score_gate", 0.03)

    candidate = _candidate(implied_prob_yes=0.50)
    signal = _signal(predicted_yes_probability=0.52, bayesian_posterior=None)

    engine = DecisionEngine(bankroll=10_000, open_positions=0, daily_loss_pct=0.0)
    decision = engine.decide(candidate=candidate, signal=signal, profile=PROFILE, sizing_mode="percent")

    assert decision.action == "SKIP"
    assert any("edge_score" in r for r in decision.reasons), f"Reasons: {decision.reasons}"


# ---------------------------------------------------------------------------
# Scoring engine unit tests (independent of DecisionEngine)
# ---------------------------------------------------------------------------

def test_scoring_engine_uses_passed_probability_not_internal_effective() -> None:
    """
    ScoringEngine.compute() is a pure function; edge = implied_prob_grok - market.
    Callers are responsible for passing the right probability.  Confirm the
    arithmetic is correct so we can trust DecisionEngine's routing.
    """
    engine = ScoringEngine(edge_score_gate=0.03)
    score = engine.compute(
        market_id="m1",
        implied_prob_market=0.55,
        implied_prob_grok=0.65,   # raw probability passed explicitly
        agreement_ratio=0.75,
        source_quality=0.85,
        signal_stability=0.80,
        liquidity=50_000,
    )
    assert score.edge_score == pytest.approx(0.10, abs=0.001)
    assert score.meets_edge_gate is True


def test_scoring_engine_dampened_prob_fails_old_05_gate() -> None:
    """
    Demonstrates the old bug: passing the Bayesian-dampened probability
    (2 % edge) to ScoringEngine with the old 0.05 gate would FAIL.
    """
    engine = ScoringEngine(edge_score_gate=0.05)
    score = engine.compute(
        market_id="m1",
        implied_prob_market=0.55,
        implied_prob_grok=0.57,   # dampened posterior — only 2 % edge
        agreement_ratio=0.75,
        source_quality=0.85,
        signal_stability=0.80,
        liquidity=50_000,
    )
    assert score.meets_edge_gate is False


def test_scoring_engine_raw_prob_passes_new_03_gate() -> None:
    """
    Fix 1 + Fix 2 combined: raw probability (8 % edge) passes the 0.03 gate.
    """
    engine = ScoringEngine(edge_score_gate=0.03)
    score = engine.compute(
        market_id="m1",
        implied_prob_market=0.55,
        implied_prob_grok=0.63,   # raw model — 8 % edge
        agreement_ratio=0.75,
        source_quality=0.85,
        signal_stability=0.80,
        liquidity=50_000,
    )
    assert score.meets_edge_gate is True
    assert score.edge_score == pytest.approx(0.08, abs=0.001)
