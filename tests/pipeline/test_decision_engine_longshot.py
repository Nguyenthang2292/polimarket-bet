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
def default_gate_env(monkeypatch: pytest.MonkeyPatch) -> None:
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
    implied_prob_yes: float = 0.55,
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
    predicted_yes_probability: float | None = 0.67,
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


def _capture_score_compute(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    captured: dict[str, Any] = {}
    original_compute = ScoringEngine.compute

    def capturing_compute(self: ScoringEngine, **kwargs: Any) -> Any:
        captured.update(kwargs)
        return original_compute(self, **kwargs)

    monkeypatch.setattr(ScoringEngine, "compute", capturing_compute)
    return captured


def test_longshot_yes_blocked() -> None:
    bus = FakeEventBus()
    engine = DecisionEngine(bankroll=10_000, open_positions=2, daily_loss_pct=0.5, event_bus=bus)
    decision = engine.decide(
        candidate=make_candidate(implied_prob_yes=0.08),
        signal=make_signal(predicted_yes_probability=0.12),
        profile=PROFILE,
        sizing_mode="percent",
    )

    assert decision.action == "SKIP"
    assert any("longshot_bias_gate: zone=longshot side=YES" in reason for reason in decision.reasons)
    assert any("ev=0.0400 required_ev=0.0700" in reason for reason in decision.reasons)
    assert any("probability_source=raw" in reason for reason in decision.reasons)


def test_longshot_yes_passes_and_reaches_score_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    captured = _capture_score_compute(monkeypatch)
    engine = DecisionEngine(bankroll=10_000, open_positions=2, daily_loss_pct=0.5)
    decision = engine.decide(
        candidate=make_candidate(implied_prob_yes=0.08),
        signal=make_signal(predicted_yes_probability=0.16),
        profile=PROFILE,
        sizing_mode="percent",
    )

    assert "implied_prob_grok" in captured
    assert captured["implied_prob_grok"] == pytest.approx(0.16)
    assert captured["implied_prob_market"] == pytest.approx(0.08)
    assert decision.action == "ENTER"


def test_longshot_no_blocked() -> None:
    bus = FakeEventBus()
    engine = DecisionEngine(bankroll=10_000, open_positions=2, daily_loss_pct=0.5, event_bus=bus)
    decision = engine.decide(
        candidate=make_candidate(implied_prob_yes=0.92),
        signal=make_signal(predicted_yes_probability=0.88),
        profile=PROFILE,
        sizing_mode="percent",
    )

    assert decision.action == "SKIP"
    assert any("longshot_bias_gate: zone=longshot side=NO" in reason for reason in decision.reasons)
    assert any("ev=0.0400 required_ev=0.0700" in reason for reason in decision.reasons)


def test_longshot_no_passes_and_reaches_score_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    captured = _capture_score_compute(monkeypatch)
    engine = DecisionEngine(bankroll=10_000, open_positions=2, daily_loss_pct=0.5)
    decision = engine.decide(
        candidate=make_candidate(implied_prob_yes=0.92),
        signal=make_signal(predicted_yes_probability=0.84),
        profile=PROFILE,
        sizing_mode="percent",
    )

    assert "implied_prob_grok" in captured
    assert captured["implied_prob_grok"] == pytest.approx(0.84)
    assert captured["implied_prob_market"] == pytest.approx(0.92)
    assert decision.action == "ENTER"
    assert decision.side == "NO"


def test_near_certainty_yes_default_pass_through(monkeypatch: pytest.MonkeyPatch) -> None:
    captured = _capture_score_compute(monkeypatch)
    engine = DecisionEngine(bankroll=10_000, open_positions=2, daily_loss_pct=0.5)
    decision = engine.decide(
        candidate=make_candidate(implied_prob_yes=0.92),
        signal=make_signal(predicted_yes_probability=0.98),
        profile=PROFILE,
        sizing_mode="percent",
    )

    assert "implied_prob_grok" in captured
    assert decision.action == "ENTER"
    assert decision.side == "YES"


def test_near_certainty_no_default_pass_through(monkeypatch: pytest.MonkeyPatch) -> None:
    captured = _capture_score_compute(monkeypatch)
    engine = DecisionEngine(bankroll=10_000, open_positions=2, daily_loss_pct=0.5)
    decision = engine.decide(
        candidate=make_candidate(implied_prob_yes=0.08),
        signal=make_signal(predicted_yes_probability=0.02),
        profile=PROFILE,
        sizing_mode="percent",
    )

    assert "implied_prob_grok" in captured
    assert decision.action == "ENTER"
    assert decision.side == "NO"


def test_near_certainty_threshold_blocks() -> None:
    bus = FakeEventBus()
    engine = DecisionEngine(bankroll=10_000, open_positions=2, daily_loss_pct=0.5, event_bus=bus)
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setenv("NEAR_CERTAINTY_MIN_EV", "0.07")
        decision = engine.decide(
            candidate=make_candidate(implied_prob_yes=0.92),
            signal=make_signal(predicted_yes_probability=0.98),
            profile=PROFILE,
            sizing_mode="percent",
        )

    assert decision.action == "SKIP"
    assert any("longshot_bias_gate: zone=near_certainty side=YES" in reason for reason in decision.reasons)
    assert any("ev=0.0600 required_ev=0.0700" in reason for reason in decision.reasons)


def test_middle_range_passes_longshot_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    captured = _capture_score_compute(monkeypatch)
    engine = DecisionEngine(bankroll=10_000, open_positions=2, daily_loss_pct=0.5)
    decision = engine.decide(
        candidate=make_candidate(implied_prob_yes=0.45),
        signal=make_signal(predicted_yes_probability=0.52),
        profile=PROFILE,
        sizing_mode="percent",
    )

    assert "implied_prob_grok" in captured
    assert decision.action == "ENTER"


def test_longshot_gate_disabled_ignores_premium(monkeypatch: pytest.MonkeyPatch) -> None:
    captured = _capture_score_compute(monkeypatch)
    monkeypatch.setenv("LONGSHOT_GATE_ENABLED", "false")
    monkeypatch.setenv("LONGSHOT_MIN_EV", "0.50")

    engine = DecisionEngine(bankroll=10_000, open_positions=2, daily_loss_pct=0.5)
    decision = engine.decide(
        candidate=make_candidate(implied_prob_yes=0.08),
        signal=make_signal(predicted_yes_probability=0.20),
        profile=PROFILE,
        sizing_mode="percent",
    )

    assert "implied_prob_grok" in captured
    assert decision.action == "ENTER"
    assert decision.side == "YES"


def test_missing_predicted_probability_skips_longshot_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = DecisionEngine(bankroll=10_000, open_positions=2, daily_loss_pct=0.5)
    decision = engine.decide(
        candidate=make_candidate(implied_prob_yes=0.08),
        signal=make_signal(predicted_yes_probability=None, confidence=0.80),
        profile=PROFILE,
        sizing_mode="percent",
    )

    assert decision.action == "SKIP"
    assert any("missing predicted_yes_probability" in reason for reason in decision.reasons)


def test_longshot_gate_uses_bayesian_probability_source() -> None:
    signal = make_signal(predicted_yes_probability=0.20)
    signal.base_predicted_yes_probability = 0.20
    signal.bayesian_prior_yes_probability = 0.08
    signal.bayesian_posterior_yes_probability = 0.12
    signal.bayesian_likelihood_ratio = 1.8
    signal.bayesian_adjusted_likelihood_ratio = 1.3
    signal.bayesian_reliability = 0.5
    signal.bayesian_update_count = 1
    signal.bayesian_duplicate_evidence = False
    signal.bayesian_posterior_capped = False

    decision = DecisionEngine(bankroll=10_000, open_positions=2, daily_loss_pct=0.5).decide(
        candidate=make_candidate(implied_prob_yes=0.08),
        signal=signal,
        profile=PROFILE,
        sizing_mode="percent",
    )

    assert decision.action == "SKIP"
    assert any("probability_source=bayesian" in reason for reason in decision.reasons)
    assert any("raw_model_yes=0.200" in reason for reason in decision.reasons)
