from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import pytest

from src.events.schemas import ExecutionResultEvent, TradeDecisionEvent
from src.multi_agent.capital_tracker import CapitalTracker
from src.multi_agent.ensemble_voter import EnsembleVoter
from src.multi_agent.event_bus import EventBus
from src.multi_agent.health_monitor import HealthMonitor
from src.multi_agent.models import (
    AgentSignal,
    AgentStatus,
    EnsembleConfig,
    OverlapConfig,
    SignalDirection,
    SignalEvent,
)
from src.multi_agent.signal_store import SignalStore


@dataclass
class _FakeAgent:
    name: str
    status: AgentStatus = AgentStatus.HEALTHY


class _SignalRepo:
    def __init__(self, *, delay_sec: float = 0.0) -> None:
        self.delay_sec = delay_sec
        self.saved_consensus_markets: list[str] = []

    async def save_signal(self, agent_name: str, signal: Any) -> None:
        _ = (agent_name, signal)

    async def save_consensus(self, decision: Any) -> None:
        if self.delay_sec > 0:
            await asyncio.sleep(self.delay_sec)
        self.saved_consensus_markets.append(str(getattr(decision, "market_id", "")))


class _Gateway:
    def __init__(self) -> None:
        self.calls: list[str] = []

    async def execute(self, decision: TradeDecisionEvent) -> ExecutionResultEvent:
        self.calls.append(decision.market_id)
        return ExecutionResultEvent(
            market_id=decision.market_id,
            success=True,
            order_id=f"ord-{decision.market_id}",
            fill_price=0.5,
            fill_size=decision.stake_usdc,
        )


def _event(market_id: str, agent_name: str) -> SignalEvent:
    return SignalEvent(
        agent_name=agent_name,
        signal=AgentSignal(
            market_id=market_id,
            direction=SignalDirection.YES,
            confidence=0.8,
            size=10.0,
            timestamp=datetime.now(timezone.utc),
            ttl_seconds=300,
        ),
    )


def _build_voter(
    *,
    min_consensus: int,
    execution_enabled: bool,
    signal_repo: _SignalRepo,
    gateway: _Gateway | None = None,
    decision_listener: Any | None = None,
) -> tuple[EnsembleVoter, CapitalTracker, _Gateway | None]:
    capital = CapitalTracker({"ensemble": 1_000.0})
    voter = EnsembleVoter(
        event_bus=EventBus(),
        capital_tracker=capital,
        health_monitor=HealthMonitor(
            [_FakeAgent("a1"), _FakeAgent("a2"), _FakeAgent("a3")]
        ),
        signal_store=SignalStore(),
        signal_repo=signal_repo,  # type: ignore[arg-type]
        config=EnsembleConfig(
            min_consensus=min_consensus,
            size_multiplier=1.0,
            execution_enabled=execution_enabled,
        ),
        overlap_config=OverlapConfig(enabled=False),
        execution_gateway=gateway,  # type: ignore[arg-type]
        decision_listener=decision_listener,
    )
    return voter, capital, gateway


@pytest.mark.asyncio
async def test_no_double_consensus_same_market_when_events_arrive_concurrently() -> None:
    repo = _SignalRepo(delay_sec=0.05)
    gateway = _Gateway()
    voter, _, _ = _build_voter(
        min_consensus=1,
        execution_enabled=True,
        signal_repo=repo,
        gateway=gateway,
    )

    await asyncio.gather(
        voter.on_signal_event(_event("m1", "a1")),
        voter.on_signal_event(_event("m1", "a2")),
    )

    assert repo.saved_consensus_markets.count("m1") == 1
    assert gateway.calls.count("m1") == 1


@pytest.mark.asyncio
async def test_different_markets_can_progress_in_parallel() -> None:
    repo = _SignalRepo(delay_sec=0.1)
    gateway = _Gateway()
    voter, _, _ = _build_voter(
        min_consensus=1,
        execution_enabled=True,
        signal_repo=repo,
        gateway=gateway,
    )

    start = asyncio.get_running_loop().time()
    await asyncio.gather(
        voter.on_signal_event(_event("m1", "a1")),
        voter.on_signal_event(_event("m2", "a2")),
    )
    elapsed = asyncio.get_running_loop().time() - start

    assert set(repo.saved_consensus_markets) == {"m1", "m2"}
    assert elapsed < 0.18


@pytest.mark.asyncio
async def test_emit_failure_after_persist_does_not_rollback_capital() -> None:
    async def _failing_decision_listener(_: Any) -> None:
        raise RuntimeError("emit fail")

    repo = _SignalRepo()
    voter, capital, _ = _build_voter(
        min_consensus=1,
        execution_enabled=False,
        signal_repo=repo,
        decision_listener=_failing_decision_listener,
    )

    await voter.on_signal_event(_event("m1", "a1"))

    assert capital.get_status()["ensemble"].deployed == pytest.approx(10.0)
    assert "m1" in voter.active_markets


@pytest.mark.asyncio
async def test_circuit_breaker_open_releases_capital_for_retry() -> None:
    """Khi circuit breaker mở, capital phải được release để market có thể retry."""
    repo = _SignalRepo()
    voter, capital, _ = _build_voter(
        min_consensus=1,
        execution_enabled=True,
        signal_repo=repo,
        gateway=None,  # không có gateway
    )

    # Force circuit open bằng cách set số failure lên threshold
    voter._gateway_consecutive_failures = voter.GATEWAY_CIRCUIT_OPEN_THRESHOLD
    from datetime import datetime, timezone
    voter._gateway_circuit_opened_at = datetime.now(timezone.utc)

    await voter.on_signal_event(_event("m1", "a1"))

    # Capital phải được release, market phải ra khỏi active_consensuses
    assert capital.get_status()["ensemble"].deployed == pytest.approx(0.0)
    assert "m1" not in voter.active_markets
