from __future__ import annotations

from datetime import datetime, timezone
import logging

import pytest

from src.multi_agent.event_bus import EventBus
from src.multi_agent.providers.copycat_signal_provider import (
    CopycatSignalProvider,
    CopycatSignalProviderConfig,
)
from src.wallet_copy.models import NewPositionEvent


def _event(
    *,
    wallet: str,
    market_id: str,
    side: str,
    size_usdc: float,
    wallet_score: float,
) -> NewPositionEvent:
    return NewPositionEvent(
        wallet_address=wallet,
        market_id=market_id,
        token_id=f"token-{market_id}",
        side="NO" if side.upper() == "NO" else "YES",
        size_usdc=size_usdc,
        entry_price=0.5,
        detected_at=datetime.now(timezone.utc),
        wallet_score=wallet_score,
    )


@pytest.mark.asyncio
async def test_copycat_signal_provider_returns_none_when_buffer_empty() -> None:
    provider = CopycatSignalProvider(event_bus=EventBus())
    assert await provider() is None


@pytest.mark.asyncio
async def test_copycat_signal_provider_picks_best_scored_event_and_clears_buffer() -> None:
    bus = EventBus()
    provider = CopycatSignalProvider(event_bus=bus)

    await bus.publish(_event(wallet="0x1", market_id="m1", side="YES", size_usdc=100.0, wallet_score=60.0))
    await bus.publish(_event(wallet="0x2", market_id="m2", side="NO", size_usdc=80.0, wallet_score=95.0))

    signal = await provider()

    assert signal is not None
    assert signal["market_id"] == "m2"
    assert signal["direction"] == "NO"
    assert signal["confidence"] == pytest.approx(0.95)
    assert signal["size"] == pytest.approx(80.0)
    assert signal["wallet"] == "0x2"
    assert await provider() is None


@pytest.mark.asyncio
async def test_copycat_get_candidates_snapshots_best_event_per_market_without_draining() -> None:
    bus = EventBus()
    provider = CopycatSignalProvider(event_bus=bus)

    await bus.publish(_event(wallet="0x1", market_id="m1", side="YES", size_usdc=100.0, wallet_score=60.0))
    await bus.publish(_event(wallet="0x2", market_id="m1", side="NO", size_usdc=200.0, wallet_score=90.0))
    await bus.publish(_event(wallet="0x3", market_id="m2", side="YES", size_usdc=50.0, wallet_score=80.0))

    candidates = await provider.get_candidates()
    signal = await provider()

    assert [item.market_id for item in candidates] == ["m1", "m2"]
    assert candidates[0].source_agent == "copycat"
    assert candidates[0].metadata["wallet"] == "0x2"
    assert signal is not None
    assert signal["market_id"] == "m1"


@pytest.mark.asyncio
async def test_copycat_pop_signal_for_market_drains_only_target_market_best_event() -> None:
    bus = EventBus()
    provider = CopycatSignalProvider(event_bus=bus)

    await bus.publish(_event(wallet="0x1", market_id="m1", side="YES", size_usdc=100.0, wallet_score=60.0))
    await bus.publish(_event(wallet="0x2", market_id="m2", side="NO", size_usdc=100.0, wallet_score=95.0))

    signal = await provider.pop_signal_for_market("m1")
    remaining = await provider()

    assert signal is not None
    assert signal["market_id"] == "m1"
    assert remaining is not None
    assert remaining["market_id"] == "m2"


@pytest.mark.asyncio
async def test_copycat_signal_provider_filters_low_wallet_score() -> None:
    bus = EventBus()
    provider = CopycatSignalProvider(
        event_bus=bus,
        config=CopycatSignalProviderConfig(min_wallet_score=70.0),
    )

    await bus.publish(_event(wallet="0x1", market_id="m1", side="YES", size_usdc=150.0, wallet_score=65.0))

    assert await provider() is None


@pytest.mark.asyncio
async def test_copycat_signal_provider_drops_oldest_when_buffer_overflows() -> None:
    bus = EventBus()
    provider = CopycatSignalProvider(
        event_bus=bus,
        config=CopycatSignalProviderConfig(max_buffer_size=2),
    )

    await bus.publish(_event(wallet="0x1", market_id="oldest", side="YES", size_usdc=1000.0, wallet_score=99.0))
    await bus.publish(_event(wallet="0x2", market_id="newer", side="YES", size_usdc=200.0, wallet_score=70.0))
    await bus.publish(_event(wallet="0x3", market_id="newest", side="NO", size_usdc=400.0, wallet_score=80.0))

    signal = await provider()
    assert signal is not None
    assert signal["market_id"] == "newest"


# ---------------------------------------------------------------------------
# Fix 1: logging — __call__() emits candidates_drained at INFO level
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_copycat_logs_candidates_drained(caplog: pytest.LogCaptureFixture) -> None:
    bus = EventBus()
    provider = CopycatSignalProvider(event_bus=bus)

    await bus.publish(_event(wallet="0x1", market_id="m1", side="YES", size_usdc=100.0, wallet_score=70.0))
    await bus.publish(_event(wallet="0x2", market_id="m2", side="YES", size_usdc=200.0, wallet_score=80.0))

    with caplog.at_level(logging.INFO, logger="src.multi_agent.providers.copycat_signal_provider"):
        await provider()

    assert any("copycat_provider_candidates_drained=2" in r.message for r in caplog.records)


@pytest.mark.asyncio
async def test_copycat_logs_event_dropped_below_min_score(caplog: pytest.LogCaptureFixture) -> None:
    bus = EventBus()
    provider = CopycatSignalProvider(
        event_bus=bus,
        config=CopycatSignalProviderConfig(min_wallet_score=80.0),
    )

    with caplog.at_level(logging.DEBUG, logger="src.multi_agent.providers.copycat_signal_provider"):
        await bus.publish(_event(wallet="0xlow", market_id="m1", side="YES", size_usdc=100.0, wallet_score=50.0))

    assert any("event_dropped_below_min_score" in r.message for r in caplog.records)


# ---------------------------------------------------------------------------
# Fix 5: max_buffer_size=0 clamps to 1 — one event always accepted
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_copycat_max_buffer_size_zero_clamps_to_one() -> None:
    """max_buffer_size=0 must not crash or block all events — clamps to effective size 1."""
    bus = EventBus()
    provider = CopycatSignalProvider(
        event_bus=bus,
        config=CopycatSignalProviderConfig(max_buffer_size=0),
    )

    await bus.publish(_event(wallet="0x1", market_id="m1", side="YES", size_usdc=100.0, wallet_score=70.0))
    # Second event should drop the first (overflow with size=1)
    await bus.publish(_event(wallet="0x2", market_id="m2", side="YES", size_usdc=200.0, wallet_score=70.0))

    signal = await provider()
    assert signal is not None
    assert signal["market_id"] == "m2"


# ---------------------------------------------------------------------------
# dict event coercion via _coerce_new_position_event
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_copycat_dict_event_coercion() -> None:
    """EventBus can publish a plain dict — CopycatSignalProvider must coerce it correctly."""
    bus = EventBus()
    provider = CopycatSignalProvider(
        event_bus=bus,
        config=CopycatSignalProviderConfig(event_type="NewPositionEvent"),
    )

    dict_event = {
        "wallet_address": "0xdict",
        "market_id": "m-dict",
        "token_id": "tok-dict",
        "side": "NO",
        "size_usdc": 150.0,
        "entry_price": 0.4,
        "detected_at": datetime.now(timezone.utc),
        "wallet_score": 75.0,
    }
    await bus.publish_all("NewPositionEvent", dict_event)

    signal = await provider()

    assert signal is not None
    assert signal["market_id"] == "m-dict"
    assert signal["direction"] == "NO"
    assert signal["wallet"] == "0xdict"
