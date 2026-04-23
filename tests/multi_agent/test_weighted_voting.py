from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from src.multi_agent.capital_tracker import CapitalTracker
from src.multi_agent.ensemble_voter import EnsembleVoter
from src.multi_agent.event_bus import EventBus
from src.multi_agent.health_monitor import HealthMonitor
from src.multi_agent.models import (
    AgentSignal,
    AgentStatus,
    EnsembleConfig,
    MultiAgentConfig,
    OverlapConfig,
    SignalDirection,
)
from src.multi_agent.signal_store import SignalStore


class _NoopSignalRepo:
    async def save_signal(self, agent_name: str, signal: Any) -> None:
        _ = (agent_name, signal)

    async def save_consensus(self, decision: Any) -> None:
        _ = decision


@dataclass
class _FakeAgent:
    name: str
    status: AgentStatus = AgentStatus.HEALTHY


def _signal(
    market_id: str,
    direction: SignalDirection,
    *,
    confidence: float,
    size: float = 10.0,
) -> AgentSignal:
    return AgentSignal(
        market_id=market_id,
        direction=direction,
        confidence=confidence,
        size=size,
        timestamp=datetime.now(timezone.utc),
        ttl_seconds=300,
    )


def _build_voter(*, min_weighted_vote: float = 0.0, min_avg_confidence: float = 0.0) -> EnsembleVoter:
    return EnsembleVoter(
        event_bus=EventBus(),
        capital_tracker=CapitalTracker({"ensemble": 1_000.0}),
        health_monitor=HealthMonitor(
            [_FakeAgent("a1"), _FakeAgent("a2"), _FakeAgent("a3")]
        ),
        signal_store=SignalStore(),
        signal_repo=_NoopSignalRepo(),  # type: ignore[arg-type]
        config=EnsembleConfig(
            min_consensus=3,
            size_multiplier=1.0,
            min_weighted_vote=min_weighted_vote,
            min_avg_confidence=min_avg_confidence,
        ),
        overlap_config=OverlapConfig(enabled=False),
    )


def test_weighted_vote_blocks_when_total_weight_below_threshold() -> None:
    voter = _build_voter(min_weighted_vote=2.5)
    market = "m1"
    voter._signal_store.upsert("a1", _signal(market, SignalDirection.YES, confidence=0.7))
    voter._signal_store.upsert("a2", _signal(market, SignalDirection.YES, confidence=0.7))
    voter._signal_store.upsert("a3", _signal(market, SignalDirection.YES, confidence=0.7))

    assert voter._evaluate_consensus(market) is None


def test_weighted_vote_passes_when_threshold_is_met() -> None:
    voter = _build_voter(min_weighted_vote=2.0)
    market = "m1"
    voter._signal_store.upsert("a1", _signal(market, SignalDirection.YES, confidence=0.8))
    voter._signal_store.upsert("a2", _signal(market, SignalDirection.YES, confidence=0.8))
    voter._signal_store.upsert("a3", _signal(market, SignalDirection.YES, confidence=0.8))

    decision = voter._evaluate_consensus(market)
    assert decision is not None


def test_ensemble_size_uses_weighted_average() -> None:
    voter = _build_voter()
    market = "m1"
    voter._signal_store.upsert(
        "a1",
        _signal(market, SignalDirection.YES, confidence=0.9, size=20.0),
    )
    voter._signal_store.upsert(
        "a2",
        _signal(market, SignalDirection.YES, confidence=0.1, size=5.0),
    )
    voter._signal_store.upsert(
        "a3",
        _signal(market, SignalDirection.YES, confidence=0.5, size=10.0),
    )

    decision = voter._evaluate_consensus(market)
    assert decision is not None

    expected = (20.0 * 0.9 + 5.0 * 0.1 + 10.0 * 0.5) / (0.9 + 0.1 + 0.5)
    assert decision.ensemble_size == expected


def test_weighted_vote_blocks_when_avg_confidence_below_threshold() -> None:
    voter = _build_voter(min_avg_confidence=0.6)
    market = "m1"
    voter._signal_store.upsert("a1", _signal(market, SignalDirection.YES, confidence=0.4))
    voter._signal_store.upsert("a2", _signal(market, SignalDirection.YES, confidence=0.5))
    voter._signal_store.upsert("a3", _signal(market, SignalDirection.YES, confidence=0.55))

    assert voter._evaluate_consensus(market) is None


def test_config_parser_reads_weighted_thresholds_and_clamps() -> None:
    config = MultiAgentConfig.from_mapping(
        {
            "ensemble": {
                "min_weighted_vote": 1.9,
                "min_avg_confidence": -0.25,
            }
        }
    )

    assert config.ensemble.min_weighted_vote == 1.9
    assert config.ensemble.min_avg_confidence == 0.0
