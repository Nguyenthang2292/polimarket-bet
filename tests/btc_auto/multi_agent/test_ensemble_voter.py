from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from src.events.schemas import ExecutionResultEvent, TradeDecisionEvent
from src.btc_auto.multi_agent.capital_tracker import CapitalTracker
from src.btc_auto.multi_agent.ensemble_voter import EnsembleVoter
from src.btc_auto.multi_agent.event_bus import EventBus
from src.btc_auto.multi_agent.health_monitor import HealthMonitor
from src.btc_auto.multi_agent.models import (
    AgentSignal,
    AgentStatus,
    EnsembleConfig,
    SignalDirection,
    SignalEvent,
)
from src.btc_auto.multi_agent.signal_store import SignalStore


class _FakeSignalRepo:
    def __init__(self) -> None:
        self.signals: list[tuple[str, AgentSignal]] = []
        self.consensus: list[object] = []

    async def save_signal(self, agent_name: str, signal: AgentSignal) -> None:
        self.signals.append((agent_name, signal))

    async def save_consensus(self, decision: object) -> None:
        self.consensus.append(decision)


class _FailConsensusRepo(_FakeSignalRepo):
    async def save_consensus(self, decision: object) -> None:
        _ = decision
        raise RuntimeError("ddb write failed")


class _ExecutionGateway:
    def __init__(self, result: ExecutionResultEvent | None = None, *, exc: Exception | None = None) -> None:
        self.result = result or ExecutionResultEvent(market_id="m1", success=True, order_id="oid-1")
        self.exc = exc
        self.decisions: list[TradeDecisionEvent] = []

    async def execute(self, decision: TradeDecisionEvent) -> ExecutionResultEvent:
        self.decisions.append(decision)
        if self.exc is not None:
            raise self.exc
        return self.result


def _signal_event(agent_name: str, direction: SignalDirection, *, market_id: str = "m1") -> SignalEvent:
    return SignalEvent(
        agent_name=agent_name,
        signal=AgentSignal(
            market_id=market_id,
            direction=direction,
            confidence=0.8,
            size=10.0,
            timestamp=datetime.now(timezone.utc),
            ttl_seconds=300,
        ),
    )


def _health_monitor(healthy_count: int) -> HealthMonitor:
    agents = []
    for index in range(healthy_count):
        agents.append(
            SimpleNamespace(
                name=f"a{index}",
                status=AgentStatus.HEALTHY,
                _last_evaluated=None,
                _consecutive_errors=0,
            )
        )
    return HealthMonitor(agents)


@pytest.mark.asyncio
async def test_consensus_yes_reaches_threshold_and_executes() -> None:
    repo = _FakeSignalRepo()
    voter = EnsembleVoter(
        event_bus=EventBus(),
        capital_tracker=CapitalTracker({"ensemble": 1000.0}),
        health_monitor=_health_monitor(4),
        signal_store=SignalStore(strategy="per_agent_ttl"),
        signal_repo=repo,  # type: ignore[arg-type]
        config=EnsembleConfig(min_consensus=2, size_multiplier=2.0),
    )

    await voter.on_signal_event(_signal_event("a1", SignalDirection.YES))
    await voter.on_signal_event(_signal_event("a2", SignalDirection.YES))

    assert len(repo.consensus) == 1
    decision = repo.consensus[0]
    assert decision.direction == SignalDirection.YES


@pytest.mark.asyncio
async def test_consensus_no_reaches_threshold_and_executes() -> None:
    repo = _FakeSignalRepo()
    voter = EnsembleVoter(
        event_bus=EventBus(),
        capital_tracker=CapitalTracker({"ensemble": 1000.0}),
        health_monitor=_health_monitor(4),
        signal_store=SignalStore(strategy="per_agent_ttl"),
        signal_repo=repo,  # type: ignore[arg-type]
        config=EnsembleConfig(min_consensus=2, size_multiplier=2.0),
    )

    await voter.on_signal_event(_signal_event("a1", SignalDirection.NO))
    await voter.on_signal_event(_signal_event("a2", SignalDirection.NO))

    assert len(repo.consensus) == 1
    decision = repo.consensus[0]
    assert decision.direction == SignalDirection.NO


@pytest.mark.asyncio
async def test_no_execute_when_threshold_not_met() -> None:
    repo = _FakeSignalRepo()
    voter = EnsembleVoter(
        event_bus=EventBus(),
        capital_tracker=CapitalTracker({"ensemble": 1000.0}),
        health_monitor=_health_monitor(4),
        signal_store=SignalStore(strategy="per_agent_ttl"),
        signal_repo=repo,  # type: ignore[arg-type]
        config=EnsembleConfig(min_consensus=3, size_multiplier=2.0),
    )

    await voter.on_signal_event(_signal_event("a1", SignalDirection.YES))
    await voter.on_signal_event(_signal_event("a2", SignalDirection.YES))

    assert repo.consensus == []


@pytest.mark.asyncio
async def test_market_active_prevents_double_execute() -> None:
    repo = _FakeSignalRepo()
    voter = EnsembleVoter(
        event_bus=EventBus(),
        capital_tracker=CapitalTracker({"ensemble": 1000.0}),
        health_monitor=_health_monitor(4),
        signal_store=SignalStore(strategy="per_agent_ttl"),
        signal_repo=repo,  # type: ignore[arg-type]
        config=EnsembleConfig(min_consensus=2, size_multiplier=2.0),
    )

    await voter.on_signal_event(_signal_event("a1", SignalDirection.YES, market_id="m-active"))
    await voter.on_signal_event(_signal_event("a2", SignalDirection.YES, market_id="m-active"))
    await voter.on_signal_event(_signal_event("a3", SignalDirection.YES, market_id="m-active"))

    assert len(repo.consensus) == 1
    assert "m-active" in voter.active_markets


@pytest.mark.asyncio
async def test_capital_limit_hit_skips_execute() -> None:
    repo = _FakeSignalRepo()
    voter = EnsembleVoter(
        event_bus=EventBus(),
        capital_tracker=CapitalTracker({"ensemble": 5.0}),
        health_monitor=_health_monitor(4),
        signal_store=SignalStore(strategy="per_agent_ttl"),
        signal_repo=repo,  # type: ignore[arg-type]
        config=EnsembleConfig(min_consensus=2, size_multiplier=2.0),
    )

    await voter.on_signal_event(_signal_event("a1", SignalDirection.YES))
    await voter.on_signal_event(_signal_event("a2", SignalDirection.YES))

    assert repo.consensus == []


@pytest.mark.asyncio
async def test_save_consensus_failure_rolls_back_active_market_and_capital() -> None:
    repo = _FailConsensusRepo()
    tracker = CapitalTracker({"ensemble": 1000.0})
    voter = EnsembleVoter(
        event_bus=EventBus(),
        capital_tracker=tracker,
        health_monitor=_health_monitor(4),
        signal_store=SignalStore(strategy="per_agent_ttl"),
        signal_repo=repo,  # type: ignore[arg-type]
        config=EnsembleConfig(min_consensus=2, size_multiplier=2.0),
    )

    await voter.on_signal_event(_signal_event("a1", SignalDirection.YES, market_id="m-fail"))
    await voter.on_signal_event(_signal_event("a2", SignalDirection.YES, market_id="m-fail"))

    assert "m-fail" not in voter.active_markets
    assert tracker.get_status()["ensemble"].deployed == 0.0


@pytest.mark.asyncio
async def test_execution_enabled_success_keeps_active_and_capital_reserved() -> None:
    repo = _FakeSignalRepo()
    tracker = CapitalTracker({"ensemble": 1_000.0})
    gateway = _ExecutionGateway(
        ExecutionResultEvent(
            market_id="m1",
            success=True,
            order_id="ord-1",
            fill_price=0.45,
            fill_size=12.0,
        )
    )
    voter = EnsembleVoter(
        event_bus=EventBus(),
        capital_tracker=tracker,
        health_monitor=_health_monitor(4),
        signal_store=SignalStore(strategy="per_agent_ttl"),
        signal_repo=repo,  # type: ignore[arg-type]
        config=EnsembleConfig(min_consensus=2, size_multiplier=2.0, execution_enabled=True),
        execution_gateway=gateway,  # type: ignore[arg-type]
    )

    await voter.on_signal_event(_signal_event("a1", SignalDirection.YES))
    await voter.on_signal_event(_signal_event("a2", SignalDirection.YES))

    assert len(gateway.decisions) == 1
    decision = gateway.decisions[0]
    assert decision.action == "ENTER"
    assert decision.side == "YES"
    assert decision.profile == "ensemble"
    assert decision.sizing_mode == "fixed_ensemble"
    assert sorted(decision.reasons) == ["agent:a1", "agent:a2"]
    assert "m1" in voter.active_markets
    assert tracker.get_status()["ensemble"].deployed == 20.0


@pytest.mark.asyncio
async def test_execution_result_failure_releases_capital_and_market_lock() -> None:
    repo = _FakeSignalRepo()
    tracker = CapitalTracker({"ensemble": 1_000.0})
    gateway = _ExecutionGateway(
        ExecutionResultEvent(
            market_id="m1",
            success=False,
            error_message="rejected",
        )
    )
    voter = EnsembleVoter(
        event_bus=EventBus(),
        capital_tracker=tracker,
        health_monitor=_health_monitor(4),
        signal_store=SignalStore(strategy="per_agent_ttl"),
        signal_repo=repo,  # type: ignore[arg-type]
        config=EnsembleConfig(min_consensus=2, size_multiplier=2.0, execution_enabled=True),
        execution_gateway=gateway,  # type: ignore[arg-type]
    )

    await voter.on_signal_event(_signal_event("a1", SignalDirection.YES))
    await voter.on_signal_event(_signal_event("a2", SignalDirection.YES))

    assert "m1" not in voter.active_markets
    assert tracker.get_status()["ensemble"].deployed == 0.0


@pytest.mark.asyncio
async def test_execution_exception_releases_capital_and_market_lock() -> None:
    repo = _FakeSignalRepo()
    tracker = CapitalTracker({"ensemble": 1_000.0})
    gateway = _ExecutionGateway(exc=RuntimeError("gateway down"))
    voter = EnsembleVoter(
        event_bus=EventBus(),
        capital_tracker=tracker,
        health_monitor=_health_monitor(4),
        signal_store=SignalStore(strategy="per_agent_ttl"),
        signal_repo=repo,  # type: ignore[arg-type]
        config=EnsembleConfig(min_consensus=2, size_multiplier=2.0, execution_enabled=True),
        execution_gateway=gateway,  # type: ignore[arg-type]
    )

    await voter.on_signal_event(_signal_event("a1", SignalDirection.YES))
    await voter.on_signal_event(_signal_event("a2", SignalDirection.YES))

    assert "m1" not in voter.active_markets
    assert tracker.get_status()["ensemble"].deployed == 0.0


@pytest.mark.asyncio
async def test_execution_enabled_without_gateway_keeps_dry_run_reservations() -> None:
    repo = _FakeSignalRepo()
    tracker = CapitalTracker({"ensemble": 1_000.0})
    voter = EnsembleVoter(
        event_bus=EventBus(),
        capital_tracker=tracker,
        health_monitor=_health_monitor(4),
        signal_store=SignalStore(strategy="per_agent_ttl"),
        signal_repo=repo,  # type: ignore[arg-type]
        config=EnsembleConfig(min_consensus=2, size_multiplier=2.0, execution_enabled=True),
    )

    await voter.on_signal_event(_signal_event("a1", SignalDirection.YES))
    await voter.on_signal_event(_signal_event("a2", SignalDirection.YES))

    assert "m1" in voter.active_markets
    assert tracker.get_status()["ensemble"].deployed == 20.0
