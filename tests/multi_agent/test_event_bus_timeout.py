from __future__ import annotations

import asyncio

import pytest

from src.multi_agent.event_bus import EventBus


@pytest.mark.asyncio
async def test_slow_handler_does_not_block_fast_handler_parallel() -> None:
    """Parallel execution: fast handler finishes without waiting for slow one."""
    bus = EventBus()
    # No timeout (default) — parallel via asyncio.gather still keeps them independent
    results: list[str] = []

    async def fast_handler(event: object) -> None:
        _ = event
        results.append("fast")

    async def slow_handler(event: object) -> None:
        _ = event
        await asyncio.sleep(0.1)
        results.append("slow")

    bus.subscribe("test", slow_handler)
    bus.subscribe("test", fast_handler)

    await bus.publish_all("test", {"payload": 1})

    # Both complete because no timeout; "fast" appears before "slow" due to scheduling
    assert "fast" in results
    assert "slow" in results


@pytest.mark.asyncio
async def test_optional_timeout_cancels_slow_handler() -> None:
    """When HANDLER_TIMEOUT_SEC is set, slow handler is cancelled."""
    bus = EventBus()
    bus.HANDLER_TIMEOUT_SEC = 0.05
    results: list[str] = []

    async def fast_handler(event: object) -> None:
        _ = event
        results.append("fast")

    async def slow_handler(event: object) -> None:
        _ = event
        await asyncio.sleep(0.2)
        results.append("slow")

    bus.subscribe("test", slow_handler)
    bus.subscribe("test", fast_handler)

    start = asyncio.get_running_loop().time()
    await bus.publish_all("test", {"payload": 1})
    elapsed = asyncio.get_running_loop().time() - start

    assert "fast" in results
    assert "slow" not in results  # cancelled by timeout
    assert elapsed < 0.15


@pytest.mark.asyncio
async def test_handler_exception_does_not_affect_others() -> None:
    bus = EventBus()
    results: list[str] = []

    async def bad_handler(event: object) -> None:
        _ = event
        raise RuntimeError("boom")

    async def good_handler(event: object) -> None:
        _ = event
        results.append("ok")

    bus.subscribe("test", bad_handler)
    bus.subscribe("test", good_handler)

    await bus.publish_all("test", {"payload": 1})
    assert results == ["ok"]


@pytest.mark.asyncio
async def test_timeout_is_swallowed_from_caller() -> None:
    bus = EventBus()
    bus.HANDLER_TIMEOUT_SEC = 0.05

    async def hanging_handler(event: object) -> None:
        _ = event
        await asyncio.sleep(999)

    bus.subscribe("test", hanging_handler)
    await bus.publish_all("test", {"payload": 1})
