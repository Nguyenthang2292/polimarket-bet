from __future__ import annotations

from datetime import datetime, timezone

import pytest

from src.btc_auto.multi_agent.event_bus import EventBus
from src.btc_auto.multi_agent.models import AgentSignal, SignalDirection, SignalEvent


def _event(agent_name: str = "agent_a", direction: SignalDirection = SignalDirection.YES) -> SignalEvent:
    return SignalEvent(
        agent_name=agent_name,
        signal=AgentSignal(
            market_id="m1",
            direction=direction,
            confidence=0.5,
            size=12.0,
            timestamp=datetime.now(timezone.utc),
            ttl_seconds=120,
        ),
    )


@pytest.mark.asyncio
async def test_multiple_handlers_receive_same_event() -> None:
    bus = EventBus()
    received: list[str] = []

    async def handler_one(event: SignalEvent) -> None:
        received.append(f"h1:{event.agent_name}")

    async def handler_two(event: SignalEvent) -> None:
        received.append(f"h2:{event.agent_name}")

    bus.subscribe("agent_signal", handler_one)
    bus.subscribe("agent_signal", handler_two)

    await bus.publish(_event("alpha"))

    assert received == ["h1:alpha", "h2:alpha"]


@pytest.mark.asyncio
async def test_handler_error_does_not_block_other_handlers() -> None:
    bus = EventBus()
    received: list[str] = []

    async def broken_handler(_event: SignalEvent) -> None:
        raise RuntimeError("handler failed")

    async def healthy_handler(event: SignalEvent) -> None:
        received.append(event.agent_name)

    bus.subscribe("agent_signal", broken_handler)
    bus.subscribe("agent_signal", healthy_handler)

    await bus.publish(_event("beta"))

    assert received == ["beta"]


@pytest.mark.asyncio
async def test_event_types_are_isolated() -> None:
    bus = EventBus()
    signal_received: list[str] = []
    custom_received: list[str] = []

    async def signal_handler(event: SignalEvent) -> None:
        signal_received.append(event.agent_name)

    async def custom_handler(event: object) -> None:
        custom_received.append(str(event))

    bus.subscribe("agent_signal", signal_handler)
    bus.subscribe("custom_event", custom_handler)

    await bus.publish(_event("gamma"))
    await bus.publish_all("custom_event", "payload")

    assert signal_received == ["gamma"]
    assert custom_received == ["payload"]

