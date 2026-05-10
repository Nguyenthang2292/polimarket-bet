from __future__ import annotations

from datetime import datetime, timezone
import pytest

from src.events.schemas import EnrichedSignalEvent, MarketCandidateEvent
from src.pipeline.information_gate import (
    InformationGateConfig,
    InformationMetricsGate,
)


@pytest.fixture
def base_config():
    return InformationGateConfig(
        enabled=True,
        min_kl_bits=0.05,
        max_kl_bits=0.30,
        min_entropy_bits=0.20,
        max_entropy_bits=0.98,
        require_ev_positive=True,
        prob_clip_min=0.01,
        prob_clip_max=0.99,
    )


@pytest.fixture
def gate(base_config):
    return InformationMetricsGate(base_config)


@pytest.fixture
def candidate():
    return MarketCandidateEvent(
        market_id="m1",
        condition_id="c1",
        token_yes="t_yes",
        token_no="t_no",
        sport="soccer",
        market_question="Will it rain?",
        spread=0.0,
        liquidity=1000.0,
        volume=5000.0,
        resolve_time=datetime.now(timezone.utc),
        implied_prob_yes=0.45,
    )


@pytest.fixture
def signal():
    return EnrichedSignalEvent(
        market_id="m1",
        predicted_yes_probability=0.55,
        confidence_score=0.8,
        enrichment_status="success",
    )


def test_gate_disabled(base_config, candidate, signal):
    disabled_config = dataclass_update(base_config, enabled=False)
    gate = InformationMetricsGate(disabled_config)
    result = gate.evaluate(candidate, signal)
    assert result.approved
    assert result.reason == "information_gate_disabled"


def test_gate_pass_valid(gate, candidate, signal):
    # Use market entropy within default band (0.20..0.98).
    candidate.implied_prob_yes = 0.35
    signal.predicted_yes_probability = 0.65
    # KL(0.65 || 0.35) is comfortably above 0.05.
    result = gate.evaluate(candidate, signal)
    assert result.approved
    assert "information_gate_passed" in result.reason
    assert result.metrics is not None


def test_gate_fail_missing_model_prob(gate, candidate):
    signal = EnrichedSignalEvent(market_id="m1", enrichment_status="success")
    result = gate.evaluate(candidate, signal)
    assert not result.approved
    assert "missing_model_probability" in result.reason


def test_gate_fail_invalid_market_prob(gate, signal):
    candidate = MarketCandidateEvent(
        market_id="m1", condition_id="c1", token_yes="y", token_no="n",
        sport="s", market_question="q", spread=0.0, liquidity=1.0, volume=1.0,
        resolve_time=datetime.now(timezone.utc), implied_prob_yes=0.0
    )
    result = gate.evaluate(candidate, signal)
    assert not result.approved
    assert "invalid_market_probability" in result.reason


def test_gate_fail_low_entropy(gate, candidate, signal):
    # Low entropy means very high or very low market probability.
    candidate.implied_prob_yes = 0.98
    signal.predicted_yes_probability = 0.95
    result = gate.evaluate(candidate, signal)
    assert not result.approved
    assert "entropy_below_min" in result.reason


def test_gate_fail_high_entropy(base_config, candidate, signal):
    # max_entropy_bits=0.98. H(0.5) = 1.0
    gate = InformationMetricsGate(dataclass_update(base_config, max_entropy_bits=0.90))
    signal.predicted_yes_probability = 0.5
    result = gate.evaluate(candidate, signal)
    assert not result.approved
    assert "entropy_above_max" in result.reason


def test_gate_fail_low_kl(gate, candidate, signal):
    # p_model=0.70, p_market=0.69 -> Small KL, and entropy(0.7) ~ 0.88 (Passes < 0.98)
    signal.predicted_yes_probability = 0.70
    candidate.implied_prob_yes = 0.69
    result = gate.evaluate(candidate, signal)
    assert not result.approved
    assert "kl_below_min" in result.reason


def test_gate_fail_high_kl_overconfidence(gate, candidate, signal):
    # p_model=0.9, p_market=0.1 -> Very high KL
    signal.predicted_yes_probability = 0.9
    candidate.implied_prob_yes = 0.1
    # max_kl_bits=0.30
    result = gate.evaluate(candidate, signal)
    assert not result.approved
    assert "kl_overconfidence_guard" in result.reason


def test_gate_fail_negative_ev(gate, candidate, signal):
    # With auto-resolved side, EV is non-positive only when p_model == p_market.
    local_gate = InformationMetricsGate(
        dataclass_update(
            gate.config,
            min_kl_bits=0.0,
            max_kl_bits=1.0,
            max_entropy_bits=1.0,
        )
    )
    signal.predicted_yes_probability = 0.5
    candidate.implied_prob_yes = 0.5
    result = local_gate.evaluate(candidate, signal)
    assert not result.approved
    assert "ev_non_positive" in result.reason


def test_entropy_is_computed_from_market_probability(base_config, candidate, signal):
    local_gate = InformationMetricsGate(
        dataclass_update(
            base_config,
            min_entropy_bits=0.20,
            max_entropy_bits=1.0,
            min_kl_bits=0.0,
            max_kl_bits=10.0,
            require_ev_positive=False,
        )
    )
    # p_model is near-certain (low model entropy), p_market is 0.5 (high market entropy).
    # Gate should evaluate entropy from market probability and pass.
    signal.predicted_yes_probability = 0.99
    candidate.implied_prob_yes = 0.5
    result = local_gate.evaluate(candidate, signal)
    assert result.approved

def dataclass_update(obj, **kwargs):
    from dataclasses import replace
    return replace(obj, **kwargs)
