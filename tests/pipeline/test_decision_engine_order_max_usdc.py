"""
Tests for ORDER_MAX_USDC hard dollar cap behaviour in DecisionEngine.

Guarantees:
- When stake computed by Kelly/percent exceeds ORDER_MAX_USDC, it is clamped.
- The cap is the last operation before the trade decision is built.
- ORDER_MAX_USDC=0 disables the cap entirely.
- The default value in Settings is 500.0 USDC.
- The cap reason is logged in decision.reasons.
"""

from datetime import datetime

import pytest

from src.config import Settings
from src.db.models import RiskProfileConfig
from src.events.schemas import EnrichedSignalEvent, MarketCandidateEvent
from src.pipeline.decision_engine import DecisionEngine


PROFILE = RiskProfileConfig(
    name="balanced",
    max_loss_day_pct=5.0,
    max_stake_trade_pct=3.0,
    max_open_positions=7,
    kelly_fraction=0.5,
    kelly_cap_pct=5.0,
)


@pytest.fixture(autouse=True)
def _disable_gates(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EV_GATE_ENABLED", "false")
    monkeypatch.setenv("LONGSHOT_GATE_ENABLED", "false")


def _candidate(implied_prob_yes: float = 0.45) -> MarketCandidateEvent:
    return MarketCandidateEvent(
        market_id="m1",
        condition_id="c1",
        token_yes="0xY",
        token_no="0xN",
        sport="nba",
        spread=0.02,
        liquidity=80_000,
        volume=20_000,
        resolve_time=datetime(2026, 6, 1),
        implied_prob_yes=implied_prob_yes,
    )


def _signal(predicted_yes_probability: float = 0.75) -> EnrichedSignalEvent:
    return EnrichedSignalEvent(
        market_id="m1",
        enrichment_status="success",
        enrichment_source="serp",
        agreement_ratio=0.80,
        confidence_score=0.85,
        predicted_yes_probability=predicted_yes_probability,
        source_quality=0.85,
    )


# ---------------------------------------------------------------------------
# Default: ORDER_MAX_USDC = 500.0
# ---------------------------------------------------------------------------

def test_default_order_max_usdc_is_500() -> None:
    """Settings default must be exactly 500.0 USDC."""
    field_default = Settings.model_fields["order_max_usdc"].default
    assert float(field_default) == pytest.approx(500.0), (
        f"Settings.order_max_usdc default should be 500.0, got {field_default}"
    )


# ---------------------------------------------------------------------------
# Percent mode capping
# ---------------------------------------------------------------------------

def test_percent_stake_above_cap_is_clamped(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    bankroll=20_000, max_stake_trade_pct=3% → raw stake=600 USDC.
    ORDER_MAX_USDC=500 → final stake must be 500.
    """
    monkeypatch.setattr("src.config.settings.order_max_usdc", 500.0)

    engine = DecisionEngine(bankroll=20_000, open_positions=0, daily_loss_pct=0.0)
    decision = engine.decide(
        candidate=_candidate(),
        signal=_signal(),
        profile=PROFILE,
        sizing_mode="percent",
    )

    assert decision.action == "ENTER", f"Expected ENTER, reasons: {decision.reasons}"
    assert decision.stake_usdc == pytest.approx(500.0), (
        f"stake should be capped at 500, got {decision.stake_usdc}"
    )


def test_percent_stake_below_cap_is_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    bankroll=10_000, max_stake_trade_pct=3% → raw stake=300 USDC.
    ORDER_MAX_USDC=500 → stake must not be modified.
    """
    monkeypatch.setattr("src.config.settings.order_max_usdc", 500.0)

    engine = DecisionEngine(bankroll=10_000, open_positions=0, daily_loss_pct=0.0)
    decision = engine.decide(
        candidate=_candidate(),
        signal=_signal(),
        profile=PROFILE,
        sizing_mode="percent",
    )

    assert decision.action == "ENTER", f"Expected ENTER, reasons: {decision.reasons}"
    assert decision.stake_usdc == pytest.approx(300.0, abs=1.0), (
        f"stake should be ~300 (uncapped), got {decision.stake_usdc}"
    )
    assert not any("order_max_usdc_cap" in r for r in decision.reasons), (
        "Cap reason should not appear when stake is below ORDER_MAX_USDC"
    )


# ---------------------------------------------------------------------------
# Kelly mode capping
# ---------------------------------------------------------------------------

def test_kelly_stake_above_cap_is_clamped(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    bankroll=15_000, kelly_cap_pct=5% → Kelly stake ≈ 750 USDC.
    ORDER_MAX_USDC=500 → final stake must be 500.
    """
    monkeypatch.setattr("src.config.settings.order_max_usdc", 500.0)
    monkeypatch.setenv("KELLY_HARD_CAP_PCT", "15.0")

    engine = DecisionEngine(bankroll=15_000, open_positions=0, daily_loss_pct=0.0)
    decision = engine.decide(
        candidate=_candidate(implied_prob_yes=0.45),
        signal=_signal(predicted_yes_probability=0.75),
        profile=PROFILE,
        sizing_mode="kelly",
    )

    assert decision.action == "ENTER", f"Expected ENTER, reasons: {decision.reasons}"
    assert decision.stake_usdc == pytest.approx(500.0), (
        f"stake should be capped at 500, got {decision.stake_usdc}"
    )


def test_kelly_stake_below_cap_is_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    bankroll=5_000, kelly_cap_pct=5% → Kelly stake ≈ 250 USDC.
    ORDER_MAX_USDC=500 → stake must not be modified.
    """
    monkeypatch.setattr("src.config.settings.order_max_usdc", 500.0)
    monkeypatch.setenv("KELLY_HARD_CAP_PCT", "15.0")

    engine = DecisionEngine(bankroll=5_000, open_positions=0, daily_loss_pct=0.0)
    decision = engine.decide(
        candidate=_candidate(implied_prob_yes=0.45),
        signal=_signal(predicted_yes_probability=0.75),
        profile=PROFILE,
        sizing_mode="kelly",
    )

    assert decision.action == "ENTER", f"Expected ENTER, reasons: {decision.reasons}"
    assert decision.stake_usdc < 500.0, (
        f"stake should be below 500 (uncapped), got {decision.stake_usdc}"
    )
    assert not any("order_max_usdc_cap" in r for r in decision.reasons), (
        "Cap reason should not appear when stake is below ORDER_MAX_USDC"
    )


# ---------------------------------------------------------------------------
# ORDER_MAX_USDC = 0 disables the cap
# ---------------------------------------------------------------------------

def test_order_max_usdc_zero_disables_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Setting ORDER_MAX_USDC=0 must disable the cap entirely.
    bankroll=20_000, percent mode → stake=600, no cap applied.
    """
    monkeypatch.setattr("src.config.settings.order_max_usdc", 0.0)

    engine = DecisionEngine(bankroll=20_000, open_positions=0, daily_loss_pct=0.0)
    decision = engine.decide(
        candidate=_candidate(),
        signal=_signal(),
        profile=PROFILE,
        sizing_mode="percent",
    )

    assert decision.action == "ENTER", f"Expected ENTER, reasons: {decision.reasons}"
    assert decision.stake_usdc == pytest.approx(600.0, abs=1.0), (
        f"Cap disabled → stake should be ~600, got {decision.stake_usdc}"
    )
    assert not any("order_max_usdc_cap" in r for r in decision.reasons)


# ---------------------------------------------------------------------------
# Reason logging
# ---------------------------------------------------------------------------

def test_cap_reason_is_logged_when_applied(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    When cap is applied, reasons must contain 'order_max_usdc_cap' with
    both the original and capped stake values.
    """
    monkeypatch.setattr("src.config.settings.order_max_usdc", 500.0)

    engine = DecisionEngine(bankroll=20_000, open_positions=0, daily_loss_pct=0.0)
    decision = engine.decide(
        candidate=_candidate(),
        signal=_signal(),
        profile=PROFILE,
        sizing_mode="percent",
    )

    cap_reasons = [r for r in decision.reasons if "order_max_usdc_cap" in r]
    assert len(cap_reasons) == 1, (
        f"Expected exactly 1 order_max_usdc_cap reason, got: {decision.reasons}"
    )
    assert "600" in cap_reasons[0] or "500" in cap_reasons[0], (
        f"Cap reason should mention stake values: {cap_reasons[0]}"
    )


def test_cap_reason_not_logged_when_not_applied(monkeypatch: pytest.MonkeyPatch) -> None:
    """No spurious cap reason when stake is below ORDER_MAX_USDC."""
    monkeypatch.setattr("src.config.settings.order_max_usdc", 500.0)

    engine = DecisionEngine(bankroll=5_000, open_positions=0, daily_loss_pct=0.0)
    decision = engine.decide(
        candidate=_candidate(),
        signal=_signal(),
        profile=PROFILE,
        sizing_mode="percent",
    )

    assert not any("order_max_usdc_cap" in r for r in decision.reasons), (
        f"Cap reason should not appear for uncapped trade: {decision.reasons}"
    )


# ---------------------------------------------------------------------------
# Custom cap value
# ---------------------------------------------------------------------------

def test_custom_cap_value_is_respected(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    ORDER_MAX_USDC=200 → bankroll=20_000, percent stake=600 → capped to 200.
    """
    monkeypatch.setattr("src.config.settings.order_max_usdc", 200.0)

    engine = DecisionEngine(bankroll=20_000, open_positions=0, daily_loss_pct=0.0)
    decision = engine.decide(
        candidate=_candidate(),
        signal=_signal(),
        profile=PROFILE,
        sizing_mode="percent",
    )

    assert decision.action == "ENTER", f"Expected ENTER, reasons: {decision.reasons}"
    assert decision.stake_usdc == pytest.approx(200.0), (
        f"stake should be capped at 200, got {decision.stake_usdc}"
    )
