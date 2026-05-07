from datetime import datetime
from typing import Any, Literal
from unittest.mock import MagicMock

import pytest

from src.config import settings
from src.db.models import RiskProfileConfig
from src.events.schemas import EnrichedSignalEvent, MarketCandidateEvent
from src.martingale.strategies.base import StepResult
from src.pipeline.decision_engine import DecisionEngine


PROFILE = RiskProfileConfig(
    name="balanced",
    max_loss_day_pct=5.0,
    max_stake_trade_pct=3.0,
    max_open_positions=7,
    kelly_fraction=0.5,
    kelly_cap_pct=20.0,
)


@pytest.fixture(autouse=True)
def default_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("EV_GATE_ENABLED", raising=False)
    monkeypatch.delenv("EV_MIN_THRESHOLD", raising=False)
    monkeypatch.delenv("LONGSHOT_GATE_ENABLED", raising=False)
    monkeypatch.delenv("LONGSHOT_PRICE_CEILING", raising=False)
    monkeypatch.delenv("LONGSHOT_MIN_EV", raising=False)
    monkeypatch.delenv("NEAR_CERTAINTY_PRICE_FLOOR", raising=False)
    monkeypatch.delenv("NEAR_CERTAINTY_MIN_EV", raising=False)
    monkeypatch.delenv("KELLY_FRACTION_DEFAULT", raising=False)
    monkeypatch.delenv("KELLY_HARD_CAP_PCT", raising=False)
    monkeypatch.setattr(settings, "order_max_usdc", 0.0)


def make_candidate(market_id: str = "m1", implied_prob_yes: float = 0.80, liquidity: float = 50_000) -> MarketCandidateEvent:
    return MarketCandidateEvent(
        market_id=market_id,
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


def make_signal(
    agreement: float = 0.72,
    confidence: float = 0.80,
    predicted_yes_probability: float = 0.30,
    quality: float = 0.85,
    status: Literal["success", "error"] = "success",
) -> EnrichedSignalEvent:
    return EnrichedSignalEvent(
        market_id="m1",
        enrichment_status=status,
        enrichment_source="serp",
        agreement_ratio=agreement,
        confidence_score=confidence,
        predicted_yes_probability=predicted_yes_probability,
        source_quality=quality,
    )


def test_kelly_uses_no_contract_inputs_when_side_is_no() -> None:
    engine = DecisionEngine(bankroll=10_000, open_positions=2, daily_loss_pct=0.5)
    decision = engine.decide(
        candidate=make_candidate(implied_prob_yes=0.80),
        signal=make_signal(predicted_yes_probability=0.30),
        profile=PROFILE,
        sizing_mode="kelly",
    )

    assert decision.action == "ENTER"
    assert decision.side == "NO"
    assert decision.stake_usdc == pytest.approx(1500.0)
    assert any("kelly side=NO token_price=0.200 win_prob=0.700" in reason for reason in decision.reasons)


def test_kelly_uses_yes_contract_inputs_when_side_is_yes() -> None:
    engine = DecisionEngine(bankroll=10_000, open_positions=2, daily_loss_pct=0.5)
    decision = engine.decide(
        candidate=make_candidate(implied_prob_yes=0.40),
        signal=make_signal(predicted_yes_probability=0.70),
        profile=PROFILE,
        sizing_mode="kelly",
    )

    assert decision.action == "ENTER"
    assert decision.side == "YES"
    assert decision.stake_usdc == pytest.approx(1500.0)
    assert any("kelly side=YES token_price=0.400 win_prob=0.700" in reason for reason in decision.reasons)


def test_kelly_invalid_env_config_falls_back_to_percent() -> None:
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setenv("KELLY_HARD_CAP_PCT", "-1")
        engine = DecisionEngine(bankroll=10_000, open_positions=2, daily_loss_pct=0.5)
        decision = engine.decide(
            candidate=make_candidate(implied_prob_yes=0.80),
            signal=make_signal(predicted_yes_probability=0.30),
            profile=PROFILE,
            sizing_mode="kelly",
        )

    assert decision.action == "ENTER"
    assert decision.stake_usdc == pytest.approx(300.0)
    assert any("kelly_fallback=percent reason=invalid_kelly_env_config" in reason for reason in decision.reasons)


def test_kelly_invalid_market_yes_falls_back_to_percent() -> None:
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setenv("LONGSHOT_GATE_ENABLED", "false")
        engine = DecisionEngine(bankroll=10_000, open_positions=2, daily_loss_pct=0.5)
        decision = engine.decide(
            candidate=make_candidate(implied_prob_yes=1.0),
            signal=make_signal(predicted_yes_probability=0.95),
            profile=PROFILE,
            sizing_mode="kelly",
        )

    assert decision.action == "ENTER"
    assert decision.stake_usdc == pytest.approx(300.0)
    assert any("kelly_fallback=percent reason=invalid_market_yes" in reason for reason in decision.reasons)


def test_kelly_reapplies_cap_after_martingale() -> None:
    mock_engine = MagicMock()
    mock_engine.apply.return_value = StepResult(next_step=1, stake=5000.0, capped=False, cap_reason=None)
    mock_repo = MagicMock()
    mock_repo.get_active_session.return_value = {
        "strategy": "CLASSIC",
        "resolved_strategy": None,
        "step": 1,
        "base_stake": 10.0,
        "max_steps": 5,
        "max_exposure_pct": 10.0,
        "strategy_state": {},
    }

    engine = DecisionEngine(
        bankroll=10_000.0,
        open_positions=0,
        daily_loss_pct=0.0,
        martingale_engine=mock_engine,
        martingale_repo=mock_repo,
    )
    decision = engine.decide(
        candidate=make_candidate(implied_prob_yes=0.80),
        signal=make_signal(predicted_yes_probability=0.30),
        profile=PROFILE,
        sizing_mode="kelly",
    )

    assert decision.action == "ENTER"
    assert decision.stake_usdc == pytest.approx(1500.0)
    assert any("kelly_post_martingale_cap applied=true cap_pct=15.00" in reason for reason in decision.reasons)


def test_kelly_with_non_positive_bankroll_clamps_to_zero_and_skips() -> None:
    engine = DecisionEngine(bankroll=0.0, open_positions=0, daily_loss_pct=0.0)
    decision = engine.decide(
        candidate=make_candidate(implied_prob_yes=0.80),
        signal=make_signal(predicted_yes_probability=0.30),
        profile=PROFILE,
        sizing_mode="kelly",
    )

    assert decision.action == "SKIP"
    assert any("kelly_fallback=percent reason=invalid_bankroll" in reason for reason in decision.reasons)
    assert any("kelly_post_martingale_cap applied=true cap_pct=0.00" in reason for reason in decision.reasons)
    assert any("computed stake is zero - negative edge" in reason for reason in decision.reasons)


def test_kelly_uses_bayesian_posterior_win_probability() -> None:
    signal = make_signal(predicted_yes_probability=0.70)
    signal.base_predicted_yes_probability = 0.70
    signal.bayesian_prior_yes_probability = 0.40
    signal.bayesian_posterior_yes_probability = 0.62
    signal.bayesian_likelihood_ratio = 1.5
    signal.bayesian_adjusted_likelihood_ratio = 1.2
    signal.bayesian_reliability = 0.75
    signal.bayesian_update_count = 2
    signal.bayesian_duplicate_evidence = False
    signal.bayesian_posterior_capped = False

    engine = DecisionEngine(bankroll=10_000, open_positions=2, daily_loss_pct=0.5)
    decision = engine.decide(
        candidate=make_candidate(implied_prob_yes=0.40),
        signal=signal,
        profile=PROFILE,
        sizing_mode="kelly",
    )

    assert decision.action == "ENTER"
    assert decision.side == "YES"
    assert any("kelly side=YES token_price=0.400 win_prob=0.620" in reason for reason in decision.reasons)
