from datetime import datetime
from typing import Any, Literal

import pytest

from src.db.models import RiskProfileConfig
from src.events.schemas import EnrichedSignalEvent, MarketCandidateEvent
from src.pipeline.decision_engine import DecisionEngine
from src.scoring.engine import ScoringEngine


PROFILE = RiskProfileConfig(
    name="balanced",
    max_loss_day_pct=5.0,
    max_stake_trade_pct=3.0,
    max_open_positions=7,
    kelly_fraction=0.5,
    kelly_cap_pct=5.0,
)


class FakeEventBus:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    def publish(self, event_type: str, payload: dict[str, Any] | None = None) -> None:
        self.events.append((event_type, payload or {}))


@pytest.fixture(autouse=True)
def default_ev_gate_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("EV_GATE_ENABLED", raising=False)
    monkeypatch.delenv("EV_MIN_THRESHOLD", raising=False)
    monkeypatch.delenv("LONGSHOT_GATE_ENABLED", raising=False)
    monkeypatch.delenv("LONGSHOT_PRICE_CEILING", raising=False)
    monkeypatch.delenv("LONGSHOT_MIN_EV", raising=False)
    monkeypatch.delenv("NEAR_CERTAINTY_PRICE_FLOOR", raising=False)
    monkeypatch.delenv("NEAR_CERTAINTY_MIN_EV", raising=False)
    monkeypatch.delenv("KELLY_FRACTION_DEFAULT", raising=False)
    monkeypatch.delenv("KELLY_HARD_CAP_PCT", raising=False)


def make_candidate(
    market_id: str = "m1",
    implied_prob_yes: float = 0.12,
    liquidity: float = 50_000,
) -> MarketCandidateEvent:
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
    predicted_yes_probability: float = 0.20,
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


def test_positive_ev_reaches_score_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}
    original_compute = ScoringEngine.compute

    def capturing_compute(self: ScoringEngine, **kwargs: Any) -> Any:
        captured.update(kwargs)
        return original_compute(self, **kwargs)

    monkeypatch.setattr(ScoringEngine, "compute", capturing_compute)

    engine = DecisionEngine(bankroll=10_000, open_positions=2, daily_loss_pct=0.5)
    decision = engine.decide(
        candidate=make_candidate(implied_prob_yes=0.12),
        signal=make_signal(predicted_yes_probability=0.20),
        profile=PROFILE,
        sizing_mode="percent",
    )

    assert decision.action == "ENTER"
    assert captured["implied_prob_grok"] == pytest.approx(0.20)
    assert captured["implied_prob_market"] == pytest.approx(0.12)


def test_no_token_positive_ev_reaches_score_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}
    original_compute = ScoringEngine.compute

    def capturing_compute(self: ScoringEngine, **kwargs: Any) -> Any:
        captured.update(kwargs)
        return original_compute(self, **kwargs)

    monkeypatch.setattr(ScoringEngine, "compute", capturing_compute)

    engine = DecisionEngine(bankroll=10_000, open_positions=2, daily_loss_pct=0.5)
    decision = engine.decide(
        candidate=make_candidate(implied_prob_yes=0.20),
        signal=make_signal(predicted_yes_probability=0.10),
        profile=PROFILE,
        sizing_mode="percent",
    )

    assert decision.action == "ENTER"
    assert decision.side == "NO"
    assert captured["implied_prob_grok"] == pytest.approx(0.10)
    assert captured["implied_prob_market"] == pytest.approx(0.20)


def test_ev_below_threshold_returns_skip_and_publishes_side(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("EV_MIN_THRESHOLD", "0.05")

    bus = FakeEventBus()
    engine = DecisionEngine(bankroll=10_000, open_positions=2, daily_loss_pct=0.5, event_bus=bus)
    decision = engine.decide(
        candidate=make_candidate(implied_prob_yes=0.12),
        signal=make_signal(predicted_yes_probability=0.08),
        profile=PROFILE,
        sizing_mode="percent",
    )

    assert decision.action == "SKIP"
    assert any("EV below threshold=0.0400" in reason for reason in decision.reasons)
    assert any("side=NO" in reason for reason in decision.reasons)

    signal_events = [payload for event_type, payload in bus.events if event_type == "PAPER_SIGNAL_EVENT"]
    assert signal_events
    event = signal_events[-1]
    assert event["action"] == "SKIP"
    assert "EV below threshold" in event["summary"]
    assert "side=NO" in event["summary"]


def test_yes_token_ev_below_threshold_returns_skip(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EV_MIN_THRESHOLD", "0.10")

    engine = DecisionEngine(bankroll=10_000, open_positions=2, daily_loss_pct=0.5)
    decision = engine.decide(
        candidate=make_candidate(implied_prob_yes=0.12),
        signal=make_signal(predicted_yes_probability=0.20),
        profile=PROFILE,
        sizing_mode="percent",
    )

    assert decision.action == "SKIP"
    assert any("EV below threshold=0.0800" in reason for reason in decision.reasons)
    assert any("side=YES" in reason for reason in decision.reasons)


def test_ev_gate_disabled_ignores_threshold_and_reaches_score_gate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}
    original_compute = ScoringEngine.compute

    def capturing_compute(self: ScoringEngine, **kwargs: Any) -> Any:
        captured.update(kwargs)
        return original_compute(self, **kwargs)

    monkeypatch.setenv("EV_GATE_ENABLED", "false")
    monkeypatch.setenv("EV_MIN_THRESHOLD", "0.50")
    monkeypatch.setattr(ScoringEngine, "compute", capturing_compute)

    engine = DecisionEngine(bankroll=10_000, open_positions=2, daily_loss_pct=0.5)
    decision = engine.decide(
        candidate=make_candidate(implied_prob_yes=0.20),
        signal=make_signal(predicted_yes_probability=0.10),
        profile=PROFILE,
        sizing_mode="percent",
    )

    assert decision.action == "ENTER"
    assert decision.side == "NO"
    assert captured["implied_prob_grok"] == pytest.approx(0.10)
    assert captured["implied_prob_market"] == pytest.approx(0.20)


def test_scoring_uses_raw_probability_not_bayesian_posterior(monkeypatch: pytest.MonkeyPatch) -> None:
    # Fix 1: scoring engine must receive the raw (pre-Bayesian) model probability,
    # not the dampened posterior.  Raw = 0.20, posterior = 0.16.
    captured: dict[str, Any] = {}
    original_compute = ScoringEngine.compute

    def capturing_compute(self: ScoringEngine, **kwargs: Any) -> Any:
        captured.update(kwargs)
        return original_compute(self, **kwargs)

    monkeypatch.setattr(ScoringEngine, "compute", capturing_compute)
    signal = make_signal(predicted_yes_probability=0.20)
    signal.base_predicted_yes_probability = 0.20
    signal.bayesian_prior_yes_probability = 0.12
    signal.bayesian_posterior_yes_probability = 0.16
    signal.bayesian_likelihood_ratio = 1.30
    signal.bayesian_adjusted_likelihood_ratio = 1.20
    signal.bayesian_reliability = 0.75
    signal.bayesian_update_count = 2

    engine = DecisionEngine(bankroll=10_000, open_positions=2, daily_loss_pct=0.5)
    decision = engine.decide(
        candidate=make_candidate(implied_prob_yes=0.10),
        signal=signal,
        profile=PROFILE,
        sizing_mode="percent",
    )

    assert decision.action == "ENTER"
    # Scoring must use the RAW probability (0.20), not the Bayesian posterior (0.16).
    assert captured["implied_prob_grok"] == pytest.approx(0.20)


def test_missing_probability_returns_skip() -> None:
    signal = make_signal(predicted_yes_probability=0.20)
    signal.predicted_yes_probability = None
    signal.base_predicted_yes_probability = None
    signal.bayesian_posterior_yes_probability = None
    signal.bayesian_prior_yes_probability = None

    engine = DecisionEngine(bankroll=10_000, open_positions=2, daily_loss_pct=0.5)
    decision = engine.decide(
        candidate=make_candidate(implied_prob_yes=0.20),
        signal=signal,
        profile=PROFILE,
        sizing_mode="percent",
    )

    assert decision.action == "SKIP"
    assert any("missing predicted_yes_probability" in reason for reason in decision.reasons)


def test_ev_gate_uses_bayesian_probability_and_blocks_even_when_raw_would_pass(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("EV_MIN_THRESHOLD", "0.05")
    bus = FakeEventBus()
    signal = make_signal(predicted_yes_probability=0.60)
    signal.base_predicted_yes_probability = 0.60
    signal.bayesian_prior_yes_probability = 0.40
    signal.bayesian_posterior_yes_probability = 0.42
    signal.bayesian_likelihood_ratio = 1.5
    signal.bayesian_adjusted_likelihood_ratio = 1.1
    signal.bayesian_reliability = 0.5
    signal.bayesian_update_count = 1
    signal.bayesian_duplicate_evidence = False
    signal.bayesian_posterior_capped = False

    engine = DecisionEngine(bankroll=10_000, open_positions=2, daily_loss_pct=0.5, event_bus=bus)
    decision = engine.decide(
        candidate=make_candidate(implied_prob_yes=0.40),
        signal=signal,
        profile=PROFILE,
        sizing_mode="percent",
    )

    assert decision.action == "SKIP"
    assert any("probability_source=bayesian" in reason for reason in decision.reasons)
    assert any("raw_model_yes=0.600" in reason for reason in decision.reasons)
    signal_events = [payload for event_type, payload in bus.events if event_type == "PAPER_SIGNAL_EVENT"]
    assert signal_events
    assert "probability_source=bayesian" in signal_events[-1]["summary"]


def test_ev_skip_reason_marks_raw_probability_source(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EV_MIN_THRESHOLD", "0.10")
    decision = DecisionEngine(bankroll=10_000, open_positions=2, daily_loss_pct=0.5).decide(
        candidate=make_candidate(implied_prob_yes=0.12),
        signal=make_signal(predicted_yes_probability=0.20),
        profile=PROFILE,
        sizing_mode="percent",
    )

    assert decision.action == "SKIP"
    assert any("probability_source=raw" in reason for reason in decision.reasons)
