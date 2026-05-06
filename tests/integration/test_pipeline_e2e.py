"""
E2E test: candidate event -> enrichment -> scoring -> decision -> SKIP or ENTER.
Uses real ScoringEngine, RiskGate, and DecisionEngine components.
"""
from datetime import datetime

import pytest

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


@pytest.mark.asyncio
async def test_full_pipeline_enter_path() -> None:
    candidate = MarketCandidateEvent(
        market_id="e2e-001",
        condition_id="cond",
        token_yes="0xY",
        token_no="0xN",
        sport="nba",
        spread=0.02,
        liquidity=80_000,
        volume=20_000,
        resolve_time=datetime(2026, 6, 1),
        implied_prob_yes=0.52,
    )

    signal = EnrichedSignalEvent(
        market_id="e2e-001",
        enrichment_status="success",
        enrichment_source="serp",
        agreement_ratio=0.75,
        confidence_score=0.82,
        source_quality=0.88,
        predicted_yes_probability=0.62,  # market=0.52 → 10% raw edge
    )

    engine = DecisionEngine(bankroll=10_000, open_positions=2, daily_loss_pct=1.0)
    decision = engine.decide(candidate, signal, PROFILE, "percent")

    assert decision.action == "ENTER"
    assert decision.stake_usdc is not None
    assert 0 < decision.stake_usdc <= 10_000 * 0.03


@pytest.mark.asyncio
async def test_full_pipeline_skip_on_grok_failure() -> None:
    candidate = MarketCandidateEvent(
        market_id="e2e-002",
        condition_id="cond",
        token_yes="0xY",
        token_no="0xN",
        sport="nba",
        spread=0.02,
        liquidity=80_000,
        volume=20_000,
        resolve_time=datetime(2026, 6, 1),
        implied_prob_yes=0.52,
    )

    signal = EnrichedSignalEvent(
        market_id="e2e-002",
        enrichment_status="error",
        enrichment_source="pytrends_only",
    )

    engine = DecisionEngine(bankroll=10_000, open_positions=2, daily_loss_pct=1.0)
    decision = engine.decide(candidate, signal, PROFILE, "percent")

    assert decision.action == "SKIP"
