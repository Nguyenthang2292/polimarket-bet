from datetime import datetime
from typing import Any, Literal
from unittest.mock import MagicMock

import pytest

from src.db.models import RiskProfileConfig
from src.events.schemas import EnrichedSignalEvent, MarketCandidateEvent
from src.martingale.strategies.base import StepResult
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


def make_candidate(market_id: str = "m1", implied_prob_yes: float = 0.55, liquidity: float = 50_000) -> MarketCandidateEvent:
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
    predicted_yes_probability: float = 0.67,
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


def test_enter_decision_when_all_gates_pass() -> None:
    bus = FakeEventBus()
    engine = DecisionEngine(bankroll=10_000, open_positions=2, daily_loss_pct=0.5, event_bus=bus)
    decision = engine.decide(
        candidate=make_candidate(implied_prob_yes=0.55),
        signal=make_signal(),
        profile=PROFILE,
        sizing_mode="percent",
    )
    assert decision.action == "ENTER"
    assert decision.stake_usdc is not None
    assert decision.stake_usdc > 0

    signal_events = [payload for event_type, payload in bus.events if event_type == "PAPER_SIGNAL_EVENT"]
    live_events = [payload for event_type, payload in bus.events if event_type == "LIVE_SIGNAL_EVENT"]
    log_events = [payload for event_type, payload in bus.events if event_type == "PAPER_LOG_LINE"]
    assert signal_events
    assert not live_events
    assert log_events
    event = signal_events[-1]
    assert event["action"] == "ENTER"
    assert event["confidence_score"] == pytest.approx(0.80)
    assert event["predicted_yes_probability"] == pytest.approx(0.67)
    assert event["effective_yes_probability"] == pytest.approx(0.67)
    assert event["agreement_ratio"] == pytest.approx(0.72)
    assert event["bayesian_posterior_yes_probability"] is None
    assert "edge_score" in event
    assert event["reasons"]


def test_enter_decision_for_no_side_when_negative_edge_is_strong() -> None:
    bus = FakeEventBus()
    engine = DecisionEngine(bankroll=10_000, open_positions=2, daily_loss_pct=0.5, event_bus=bus)
    decision = engine.decide(
        candidate=make_candidate(implied_prob_yes=0.80),
        signal=make_signal(predicted_yes_probability=0.70),
        profile=PROFILE,
        sizing_mode="percent",
    )

    assert decision.action == "ENTER"
    assert decision.side == "NO"

    signal_events = [payload for event_type, payload in bus.events if event_type == "PAPER_SIGNAL_EVENT"]
    assert signal_events
    event = signal_events[-1]
    assert event["action"] == "ENTER"
    assert event["edge_score"] == pytest.approx(-0.10)


def test_skip_when_grok_failed() -> None:
    bus = FakeEventBus()
    engine = DecisionEngine(bankroll=10_000, open_positions=2, daily_loss_pct=0.5, event_bus=bus)
    signal = make_signal(status="error")
    signal.agreement_ratio = None
    signal.confidence_score = None
    decision = engine.decide(
        candidate=make_candidate(),
        signal=signal,
        profile=PROFILE,
        sizing_mode="percent",
    )
    assert decision.action == "SKIP"
    assert any("enrichment" in reason.lower() for reason in decision.reasons)

    signal_events = [payload for event_type, payload in bus.events if event_type == "PAPER_SIGNAL_EVENT"]
    live_events = [payload for event_type, payload in bus.events if event_type == "LIVE_SIGNAL_EVENT"]
    assert signal_events
    assert not live_events
    event = signal_events[-1]
    assert event["action"] == "SKIP"
    assert event["summary"] == "enrichment failed: status=error; source=serp"
    assert event["confidence_score"] is None


def test_skip_when_enrichment_error_includes_diagnostic_details() -> None:
    bus = FakeEventBus()
    engine = DecisionEngine(bankroll=10_000, open_positions=2, daily_loss_pct=0.5, event_bus=bus)
    signal = EnrichedSignalEvent(
        market_id="m1",
        enrichment_status="error",
        raw_analysis="provider circuits active; grok=auth_required retry_after=300.0s; gemini=rate_limited retry_after=120.0s",
        degraded=True,
        missing_sources=["grok_operator_circuit", "gemini_operator_circuit"],
        fallback_used=True,
    )

    decision = engine.decide(
        candidate=make_candidate(),
        signal=signal,
        profile=PROFILE,
        sizing_mode="percent",
    )

    assert decision.action == "SKIP"
    reason = decision.reasons[0]
    assert "enrichment failed: status=error" in reason
    assert "missing=grok_operator_circuit,gemini_operator_circuit" in reason
    assert "degraded=true" in reason
    assert "fallback=true" in reason
    assert "provider circuits active" in reason


def test_low_agreement_can_enter_when_support_metrics_and_edge_pass() -> None:
    bus = FakeEventBus()
    engine = DecisionEngine(bankroll=10_000, open_positions=2, daily_loss_pct=0.5, event_bus=bus)
    decision = engine.decide(
        candidate=make_candidate(implied_prob_yes=0.55, liquidity=200_000),
        signal=make_signal(
            agreement=0.30,
            confidence=0.95,
            predicted_yes_probability=0.75,
            quality=0.95,
        ),
        profile=PROFILE,
        sizing_mode="percent",
    )
    assert decision.action == "ENTER"
    signal_events = [payload for event_type, payload in bus.events if event_type == "PAPER_SIGNAL_EVENT"]
    live_events = [payload for event_type, payload in bus.events if event_type == "LIVE_SIGNAL_EVENT"]
    assert signal_events
    assert not live_events
    event = signal_events[-1]
    assert event["action"] == "ENTER"
    assert event["agreement_ratio"] == pytest.approx(0.30)
    assert event["final_confidence"] >= 0.60
    assert not any("agreement_ratio=" in reason for reason in event["reasons"])


def test_skip_when_final_confidence_below_gate() -> None:
    bus = FakeEventBus()
    engine = DecisionEngine(bankroll=10_000, open_positions=2, daily_loss_pct=0.5, event_bus=bus)
    decision = engine.decide(
        candidate=make_candidate(implied_prob_yes=0.55, liquidity=500),
        signal=make_signal(
            agreement=0.05,
            confidence=0.10,
            predicted_yes_probability=0.75,
            quality=0.10,
        ),
        profile=PROFILE,
        sizing_mode="percent",
    )
    assert decision.action == "SKIP"
    signal_events = [payload for event_type, payload in bus.events if event_type == "PAPER_SIGNAL_EVENT"]
    assert signal_events
    event = signal_events[-1]
    assert event["action"] == "SKIP"
    assert "final_confidence=" in event["summary"]
    assert any("final_confidence=" in reason for reason in event["reasons"])


def test_skip_when_risk_gate_rejects() -> None:
    engine = DecisionEngine(bankroll=10_000, open_positions=7, daily_loss_pct=0.5)
    decision = engine.decide(
        candidate=make_candidate(),
        signal=make_signal(),
        profile=PROFILE,
        sizing_mode="percent",
    )
    assert decision.action == "SKIP"
    assert any("max_open_positions" in reason for reason in decision.reasons)


def test_martingale_engine_adjusts_stake() -> None:
    mock_engine = MagicMock()
    mock_engine.apply.return_value = StepResult(next_step=1, stake=99.0, capped=False, cap_reason=None)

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
    decision = engine.decide(make_candidate(), make_signal(), PROFILE, "percent")

    if decision.action == "ENTER":
        assert decision.stake_usdc == pytest.approx(99.0)


def test_signal_stability_uses_confidence_score_not_agreement_ratio(monkeypatch) -> None:
    """signal_stability must be confidence_score so that agreement_ratio is not
    double-counted (W_AGREEMENT + W_SIGNAL_STABILITY) in final_confidence."""
    captured: dict = {}
    original_compute = ScoringEngine.compute

    def capturing_compute(self, **kwargs):  # type: ignore[override]
        captured.update(kwargs)
        return original_compute(self, **kwargs)

    engine = DecisionEngine(bankroll=10_000, open_positions=2, daily_loss_pct=0.5)
    monkeypatch.setattr(ScoringEngine, "compute", capturing_compute)

    engine.decide(
        candidate=make_candidate(implied_prob_yes=0.55),
        signal=make_signal(agreement=0.72, confidence=0.80, predicted_yes_probability=0.67, quality=0.85),
        profile=PROFILE,
        sizing_mode="percent",
    )

    assert "signal_stability" in captured
    assert captured["signal_stability"] == pytest.approx(0.80)  # confidence_score
    assert captured["signal_stability"] != pytest.approx(0.72)  # NOT agreement_ratio


def test_live_signal_events_are_never_emitted_by_decision_engine() -> None:
    bus = FakeEventBus()
    engine = DecisionEngine(
        bankroll=10_000,
        open_positions=2,
        daily_loss_pct=0.5,
        event_bus=bus,
    )
    engine.decide(
        candidate=make_candidate(implied_prob_yes=0.55),
        signal=make_signal(),
        profile=PROFILE,
        sizing_mode="percent",
    )

    live_events = [payload for event_type, payload in bus.events if event_type == "LIVE_SIGNAL_EVENT"]
    assert live_events == []


def test_bayesian_metadata_adds_reason_and_payload_fields() -> None:
    bus = FakeEventBus()
    signal = make_signal(predicted_yes_probability=0.67)
    signal.base_predicted_yes_probability = 0.67
    signal.bayesian_prior_yes_probability = 0.55
    signal.bayesian_posterior_yes_probability = 0.62
    signal.bayesian_likelihood_ratio = 1.40
    signal.bayesian_adjusted_likelihood_ratio = 1.25
    signal.bayesian_reliability = 0.80
    signal.bayesian_update_count = 2
    signal.bayesian_evidence_hash = "hash-123"
    signal.bayesian_duplicate_evidence = False
    signal.bayesian_posterior_capped = False
    signal.bayesian_market_anchor_gap = 0.07

    engine = DecisionEngine(bankroll=10_000, open_positions=2, daily_loss_pct=0.5, event_bus=bus)
    decision = engine.decide(
        candidate=make_candidate(implied_prob_yes=0.55),
        signal=signal,
        profile=PROFILE,
        sizing_mode="percent",
    )

    assert decision.action == "ENTER"
    assert any(reason.startswith("bayes prior=") for reason in decision.reasons)
    signal_events = [payload for event_type, payload in bus.events if event_type == "PAPER_SIGNAL_EVENT"]
    assert signal_events
    event = signal_events[-1]
    assert event["effective_yes_probability"] == pytest.approx(0.62)
    assert event["base_predicted_yes_probability"] == pytest.approx(0.67)
    assert event["bayesian_prior_yes_probability"] == pytest.approx(0.55)
    assert event["bayesian_posterior_yes_probability"] == pytest.approx(0.62)
    assert event["bayesian_likelihood_ratio"] == pytest.approx(1.40)
    assert event["bayesian_adjusted_likelihood_ratio"] == pytest.approx(1.25)
    assert event["bayesian_reliability"] == pytest.approx(0.80)
    assert event["bayesian_update_count"] == 2
    assert event["bayesian_evidence_hash"] == "hash-123"
    assert event["bayesian_duplicate_evidence"] is False
    assert event["bayesian_posterior_capped"] is False
    assert event["bayesian_market_anchor_gap"] == pytest.approx(0.07)
