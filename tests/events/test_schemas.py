from datetime import datetime

import pytest

from src.events.schemas import (
    EnrichedSignalEvent,
    MarketCandidateEvent,
    TradeDecisionEvent,
)


def test_market_candidate_event_serializes() -> None:
    event = MarketCandidateEvent(
        market_id="mkt-001",
        condition_id="cond-001",
        token_yes="0xYES",
        token_no="0xNO",
        sport="soccer",
        spread=0.02,
        liquidity=50000.0,
        volume=10000.0,
        resolve_time=datetime(2026, 4, 1),
        implied_prob_yes=0.65,
    )
    data = event.model_dump()
    assert data["market_id"] == "mkt-001"
    assert data["sport"] == "soccer"


def test_enriched_signal_event_rejects_bad_ratio() -> None:
    with pytest.raises(ValueError):
        EnrichedSignalEvent(
            market_id="mkt-001",
            enrichment_status="success",
            enrichment_source="serp",
            agreement_ratio=1.5,
            confidence_score=0.8,
            source_quality=0.7,
        )


def test_enriched_signal_event_rejects_bad_predicted_probability() -> None:
    with pytest.raises(ValueError):
        EnrichedSignalEvent(
            market_id="mkt-001",
            enrichment_status="success",
            enrichment_source="serp",
            agreement_ratio=0.8,
            confidence_score=0.8,
            predicted_yes_probability=1.5,
            source_quality=0.7,
        )


def test_trade_decision_event_valid() -> None:
    event = TradeDecisionEvent(
        market_id="mkt-001",
        action="ENTER",
        side="YES",
        stake_usdc=50.0,
        profile="balanced",
        sizing_mode="percent",
        reasons=["agreement_ratio >= 0.60", "edge_score positive"],
    )
    assert event.action == "ENTER"


def test_enriched_signal_event_rejects_non_positive_bayesian_ratio() -> None:
    with pytest.raises(ValueError):
        EnrichedSignalEvent(
            market_id="mkt-001",
            enrichment_status="success",
            enrichment_source="serp",
            predicted_yes_probability=0.6,
            bayesian_likelihood_ratio=0.0,
        )


def test_enriched_signal_event_rejects_negative_bayesian_update_count() -> None:
    with pytest.raises(ValueError):
        EnrichedSignalEvent(
            market_id="mkt-001",
            enrichment_status="success",
            enrichment_source="serp",
            predicted_yes_probability=0.6,
            bayesian_update_count=-1,
        )
