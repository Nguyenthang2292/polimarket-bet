from __future__ import annotations

import asyncio
from contextlib import suppress
from datetime import datetime, timezone
from typing import Any

import pytest

from src.btc_auto.multi_agent.base_agent import BaseAgent
from src.btc_auto.multi_agent.models import AgentSignal, AgentStatus, SignalDirection


class _FakeEventBus:
    def __init__(self) -> None:
        self.events: list[Any] = []

    async def publish(self, event: Any) -> None:
        self.events.append(event)


class _SequenceAgent(BaseAgent):
    def __init__(self, *, name: str, interval: float, actions: list[Any]) -> None:
        super().__init__(name=name, interval=interval)
        self._actions = list(actions)

    async def evaluate(self) -> AgentSignal | None:
        if not self._actions:
            return None
        action = self._actions.pop(0)
        if isinstance(action, Exception):
            raise action
        return action


class _PositionalCtorAgent(BaseAgent):
    def __init__(self) -> None:
        super().__init__("positional", 0.01, None)

    async def evaluate(self) -> AgentSignal | None:
        return None


async def _run_for(agent: BaseAgent, duration_sec: float) -> _FakeEventBus:
    bus = _FakeEventBus()
    task = asyncio.create_task(agent.run_loop(bus))
    await asyncio.sleep(duration_sec)
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task
    return bus


def _signal(direction: SignalDirection = SignalDirection.YES) -> AgentSignal:
    return AgentSignal(
        market_id="m1",
        direction=direction,
        confidence=0.7,
        size=10.0,
        timestamp=datetime.now(timezone.utc),
        ttl_seconds=60,
    )


@pytest.mark.asyncio
async def test_run_loop_none_signal_does_not_publish_event() -> None:
    agent = _SequenceAgent(name="a1", interval=0.01, actions=[None, None, None])
    bus = await _run_for(agent, 0.03)
    assert bus.events == []


@pytest.mark.asyncio
async def test_run_loop_signal_publishes_event_payload() -> None:
    agent = _SequenceAgent(name="a2", interval=0.01, actions=[_signal(), None])
    bus = await _run_for(agent, 0.03)
    assert len(bus.events) >= 1
    event = bus.events[0]
    assert event.agent_name == "a2"
    assert event.signal.market_id == "m1"
    assert event.event_type == "agent_signal"


@pytest.mark.asyncio
async def test_single_exception_sets_status_degraded() -> None:
    agent = _SequenceAgent(name="a3", interval=1.0, actions=[RuntimeError("boom")])
    await _run_for(agent, 0.05)
    assert agent.status == AgentStatus.DEGRADED
    assert agent._consecutive_errors == 1


@pytest.mark.asyncio
async def test_three_exceptions_set_status_failed() -> None:
    agent = _SequenceAgent(
        name="a4",
        interval=0.001,
        actions=[RuntimeError("e1"), RuntimeError("e2"), RuntimeError("e3"), RuntimeError("e4")],
    )
    await _run_for(agent, 0.10)
    assert agent.status == AgentStatus.FAILED
    assert agent._consecutive_errors >= 3


@pytest.mark.asyncio
async def test_recover_after_success_sets_status_healthy() -> None:
    agent = _SequenceAgent(
        name="a5",
        interval=0.001,
        actions=[RuntimeError("e1"), None],
    )
    await _run_for(agent, 0.05)
    assert agent.status == AgentStatus.HEALTHY
    assert agent._consecutive_errors == 0


def test_compute_backoff_increases_exponentially_and_caps_at_300() -> None:
    agent = _SequenceAgent(name="a6", interval=10.0, actions=[])
    agent._consecutive_errors = 0
    assert agent._compute_backoff() == 10.0
    agent._consecutive_errors = 1
    assert agent._compute_backoff() == 20.0
    agent._consecutive_errors = 2
    assert agent._compute_backoff() == 40.0
    agent._consecutive_errors = 8
    assert agent._compute_backoff() == 300.0


def test_constructor_still_supports_positional_args() -> None:
    agent = _PositionalCtorAgent()
    assert agent.name == "positional"
    assert agent.interval == 0.01
