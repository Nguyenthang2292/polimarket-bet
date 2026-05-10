from __future__ import annotations

from datetime import datetime, timezone
import pytest
from unittest.mock import MagicMock

from src.events.schemas import EnrichedSignalEvent, MarketCandidateEvent
from src.pipeline.thesis_evaluator import EntryThesisEvaluator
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
