from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from src.multi_agent.capital_tracker import CapitalTracker
from src.multi_agent.coverage_tracker import CoverageTracker
from src.multi_agent.ensemble_voter import EnsembleVoter
from src.multi_agent.event_bus import EventBus
from src.multi_agent.health_monitor import HealthMonitor
from src.multi_agent.models import (
    AgentSignal,
    AgentStatus,
    EnsembleConfig,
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


def _signal(market_id: str, direction: SignalDirection) -> AgentSignal:
    return AgentSignal(
        market_id=market_id,
        direction=direction,
        confidence=0.8,
        size=10.0,
        timestamp=datetime.now(timezone.utc),
        ttl_seconds=300,
    )


def _build_voter(*, coverage_tracker: CoverageTracker, overlap: OverlapConfig) -> EnsembleVoter:
    return EnsembleVoter(
        event_bus=EventBus(),
        capital_tracker=CapitalTracker({"ensemble": 1_000.0}),
        health_monitor=HealthMonitor(
            [_FakeAgent("news_reader"), _FakeAgent("sniper"), _FakeAgent("whale_hunter")]
        ),
        signal_store=SignalStore(),
        signal_repo=_NoopSignalRepo(),  # type: ignore[arg-type]
        config=EnsembleConfig(min_consensus=2),
        coverage_tracker=coverage_tracker,
        overlap_config=overlap,
    )


def test_ensemble_voter_blocks_consensus_when_overlap_below_threshold() -> None:
    tracker = CoverageTracker()
    voter = _build_voter(
        coverage_tracker=tracker,
        overlap=OverlapConfig(
            require_overlap_for_consensus=True,
            min_coverage_agents=3,
            coverage_window_seconds=300,
        ),
    )
    voter._signal_store.upsert("news_reader", _signal("m1", SignalDirection.YES))
    voter._signal_store.upsert("sniper", _signal("m1", SignalDirection.YES))
    tracker.record("news_reader", "m1", "SIGNAL")
    tracker.record("sniper", "m1", "SIGNAL")

    decision = voter._evaluate_consensus("m1")

    assert decision is None


def test_ensemble_voter_ignores_overlap_gate_when_overlap_disabled() -> None:
    tracker = CoverageTracker()
    voter = _build_voter(
        coverage_tracker=tracker,
        overlap=OverlapConfig(
            enabled=False,
            require_overlap_for_consensus=True,
            min_coverage_agents=3,
            coverage_window_seconds=300,
        ),
    )
    voter._signal_store.upsert("news_reader", _signal("m1", SignalDirection.YES))
    voter._signal_store.upsert("sniper", _signal("m1", SignalDirection.YES))

    decision = voter._evaluate_consensus("m1")

    assert decision is not None


def test_ensemble_voter_allows_consensus_when_overlap_meets_threshold() -> None:
    tracker = CoverageTracker()
    voter = _build_voter(
        coverage_tracker=tracker,
        overlap=OverlapConfig(
            require_overlap_for_consensus=True,
            min_coverage_agents=2,
            coverage_window_seconds=300,
        ),
    )
    voter._signal_store.upsert("news_reader", _signal("m1", SignalDirection.YES))
    voter._signal_store.upsert("sniper", _signal("m1", SignalDirection.YES))
    tracker.record("news_reader", "m1", "SIGNAL")
    tracker.record("sniper", "m1", "SIGNAL")

    decision = voter._evaluate_consensus("m1")

    assert decision is not None
    assert decision.market_id == "m1"


def test_ensemble_voter_min_coverage_zero_requires_all_healthy_agents() -> None:
    tracker = CoverageTracker()
    voter = _build_voter(
        coverage_tracker=tracker,
        overlap=OverlapConfig(
            require_overlap_for_consensus=True,
            min_coverage_agents=0,
            coverage_window_seconds=300,
        ),
    )
    voter._signal_store.upsert("news_reader", _signal("m1", SignalDirection.YES))
    voter._signal_store.upsert("sniper", _signal("m1", SignalDirection.YES))
    tracker.record("news_reader", "m1", "SIGNAL")
    tracker.record("sniper", "m1", "SIGNAL")

    assert voter._evaluate_consensus("m1") is None

    tracker.record("whale_hunter", "m1", "SKIP")

    assert voter._evaluate_consensus("m1") is not None
