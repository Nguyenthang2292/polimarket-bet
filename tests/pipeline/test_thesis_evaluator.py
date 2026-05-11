from __future__ import annotations

from datetime import datetime, timezone
import pytest
from unittest.mock import MagicMock

from src.events.schemas import EnrichedSignalEvent, MarketCandidateEvent
from src.pipeline.thesis_evaluator import (
    CachedEntryThesisEvaluator,
    CurrentMarketSnapshot,
    CurrentPositionSnapshot,
    EntrySignalSnapshot,
    EntryThesisEvaluator,
)
from src.pipeline.information_gate import InformationMetricsGate, InformationGateConfig


@pytest.fixture
def evaluator():
    scorer = MagicMock()
    # Mock scorer to pass by default
    score = MagicMock()
    score.passes_gate = True
    score.edge_score = 0.1
    score.final_confidence = 0.8
    scorer.compute.return_value = score
    
    config = InformationGateConfig(
        enabled=True,
        min_kl_bits=0.05,
        max_kl_bits=0.30,
        min_entropy_bits=0.20,
        max_entropy_bits=0.98,
        require_ev_positive=True,
        prob_clip_min=0.01,
        prob_clip_max=0.99,
    )
    gate = InformationMetricsGate(config)
    return EntryThesisEvaluator(scorer, gate)


@pytest.fixture
def candidate():
    return MarketCandidateEvent(
        market_id="m1", condition_id="c1", token_yes="y", token_no="n",
        sport="s", market_question="q", spread=0.0, liquidity=100000.0, volume=100000.0,
        resolve_time=datetime.now(timezone.utc), implied_prob_yes=0.45
    )


@pytest.fixture
def signal():
    return EnrichedSignalEvent(
        market_id="m1", predicted_yes_probability=0.65, enrichment_status="success"
    )


def test_evaluator_pass(evaluator, candidate, signal):
    # H(0.2) ~ 0.72 (Passes < 0.98)
    candidate.implied_prob_yes = 0.2
    # KL(0.9 || 0.2) ~ 1.15 bits (Overconfidence guard is 0.30!)
    # I need to keep KL between 0.05 and 0.30.
    # KL(0.4 || 0.2) ~ 0.1 bits (Passes)
    signal.predicted_yes_probability = 0.4
    result = evaluator.evaluate(candidate, signal)
    assert result.approved
    assert result.metrics is not None
    assert result.metrics.model_yes_probability == 0.4


def test_evaluator_fail_information(evaluator, candidate, signal):
    # Small gap -> Low KL
    signal.predicted_yes_probability = 0.46
    result = evaluator.evaluate(candidate, signal)
    assert not result.approved
    assert result.failed_gate == "information_theory"


def test_evaluator_fail_enrichment(evaluator, candidate):
    signal = EnrichedSignalEvent(market_id="m1", enrichment_status="error")
    result = evaluator.evaluate(candidate, signal)
    assert not result.approved
    assert result.failed_gate == "enrichment"


def test_cached_evaluator_pass_when_edge_remains_positive() -> None:
    evaluator = CachedEntryThesisEvaluator(
        min_remaining_edge_pp=0.01,
        reversal_buffer_pp=0.01,
        adverse_move_pp=0.05,
        min_remaining_ev=0.0,
    )
    result = evaluator.evaluate(
        entry=EntrySignalSnapshot(
            market_id="m1",
            side="YES",
            entry_market_yes_probability=0.50,
            entry_model_yes_probability=0.62,
            entry_information_ev_per_share=0.05,
        ),
        market=CurrentMarketSnapshot(
            market_id="m1",
            current_market_yes_probability=0.55,
            current_exit_bid=0.60,
        ),
        position=CurrentPositionSnapshot(
            token_id="yes-token",
            market_id="m1",
            net_qty=10.0,
            estimated_close_pnl=1.0,
            estimated_close_pnl_pct=20.0,
            entry_cost_usdc=5.0,
        ),
    )
    assert result.approved


def test_cached_evaluator_fail_edge_decay_gate() -> None:
    evaluator = CachedEntryThesisEvaluator(
        min_remaining_edge_pp=0.01,
        reversal_buffer_pp=0.01,
        adverse_move_pp=0.05,
        min_remaining_ev=0.0,
    )
    result = evaluator.evaluate(
        entry=EntrySignalSnapshot(
            market_id="m1",
            side="YES",
            entry_market_yes_probability=0.50,
            entry_model_yes_probability=0.52,
            entry_information_ev_per_share=0.01,
        ),
        market=CurrentMarketSnapshot(
            market_id="m1",
            current_market_yes_probability=0.60,
            current_exit_bid=0.60,
        ),
        position=CurrentPositionSnapshot(
            token_id="yes-token",
            market_id="m1",
            net_qty=10.0,
            estimated_close_pnl=1.0,
            estimated_close_pnl_pct=20.0,
            entry_cost_usdc=5.0,
        ),
    )
    assert not result.approved
    assert result.failed_gate == "edge_decay"


def test_cached_evaluator_fail_reversal_gate_for_no_side() -> None:
    evaluator = CachedEntryThesisEvaluator(
        min_remaining_edge_pp=-0.20,
        reversal_buffer_pp=0.01,
        adverse_move_pp=1.0,
        min_remaining_ev=-1.0,
    )
    result = evaluator.evaluate(
        entry=EntrySignalSnapshot(
            market_id="m1",
            side="NO",
            entry_market_yes_probability=0.50,
            entry_model_yes_probability=0.30,
            entry_information_ev_per_share=0.01,
        ),
        market=CurrentMarketSnapshot(
            market_id="m1",
            current_market_yes_probability=0.28,
            current_exit_bid=0.60,
        ),
        position=CurrentPositionSnapshot(
            token_id="no-token",
            market_id="m1",
            net_qty=10.0,
            estimated_close_pnl=1.0,
            estimated_close_pnl_pct=20.0,
            entry_cost_usdc=5.0,
        ),
    )
    assert not result.approved
    assert result.failed_gate == "edge_reversal"


def test_cached_evaluator_skips_ev_decay_gate_when_entry_ev_missing() -> None:
    evaluator = CachedEntryThesisEvaluator(
        min_remaining_edge_pp=-0.01,
        reversal_buffer_pp=0.01,
        adverse_move_pp=1.0,
        min_remaining_ev=0.0,
    )
    result = evaluator.evaluate(
        entry=EntrySignalSnapshot(
            market_id="m1",
            side="YES",
            entry_market_yes_probability=0.50,
            entry_model_yes_probability=0.60,
            entry_information_ev_per_share=None,
        ),
        market=CurrentMarketSnapshot(
            market_id="m1",
            current_market_yes_probability=0.60,
            current_exit_bid=0.60,
        ),
        position=CurrentPositionSnapshot(
            token_id="yes-token",
            market_id="m1",
            net_qty=10.0,
            estimated_close_pnl=1.0,
            estimated_close_pnl_pct=20.0,
            entry_cost_usdc=5.0,
        ),
    )
    assert result.approved
