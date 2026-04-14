from __future__ import annotations

from datetime import datetime
from typing import Any, cast
from unittest.mock import MagicMock

import pytest

from src.events.schemas import MarketCandidateEvent
from src.config import settings
from src.ingestion.polymarket_client import PolymarketAPIError
from src.ingestion.worker import run_ingestion_cycle


def make_market(market_id: str) -> MarketCandidateEvent:
    return MarketCandidateEvent(
        market_id=market_id,
        condition_id=f"cond-{market_id}",
        token_yes=f"yes-{market_id}",
        token_no=f"no-{market_id}",
        sport="soccer",
        spread=0.01,
        liquidity=1000.0,
        volume=500.0,
        resolve_time=datetime(2026, 4, 1),
        implied_prob_yes=0.6,
    )


@pytest.mark.asyncio
async def test_run_ingestion_cycle_publishes_all_markets() -> None:
    class StubClient:
        async def fetch_sports_markets(self) -> list[MarketCandidateEvent]:
            return [make_market("m1"), make_market("m2")]

    publisher = MagicMock()
    event_bus = MagicMock()
    published = await run_ingestion_cycle(
        publisher=publisher,
        client=cast(Any, StubClient()),
        event_bus=event_bus,
    )

    assert published == 2
    assert publisher.publish.call_count == 2
    assert event_bus.publish.call_count == 2
    assert event_bus.publish.call_args_list[0].args[0] == "LIVE_STATUS"
    assert event_bus.publish.call_args_list[0].args[1] == {
        "engine_state": "RUNNING",
        "scan_state": "SCANNING",
        "grok_status": "IDLE",
        "gemini_status": "IDLE",
        "source": "ingestion.worker",
        "timestamp": event_bus.publish.call_args_list[0].args[1]["timestamp"],
    }
    assert event_bus.publish.call_args_list[1].args[0] == "LIVE_STATUS"
    assert event_bus.publish.call_args_list[1].args[1] == {
        "engine_state": "RUNNING",
        "scan_state": "IDLE",
        "grok_status": "OK",
        "gemini_status": "OK",
        "source": "ingestion.worker",
        "timestamp": event_bus.publish.call_args_list[1].args[1]["timestamp"],
    }


@pytest.mark.asyncio
async def test_run_ingestion_cycle_returns_zero_on_api_error() -> None:
    class FailingClient:
        async def fetch_sports_markets(self) -> list[MarketCandidateEvent]:
            raise PolymarketAPIError("upstream error")

    publisher = MagicMock()
    event_bus = MagicMock()
    published = await run_ingestion_cycle(
        publisher=publisher,
        client=cast(Any, FailingClient()),
        event_bus=event_bus,
    )

    assert published == 0
    publisher.publish.assert_not_called()
    assert event_bus.publish.call_count == 2
    assert event_bus.publish.call_args_list[0].args[0] == "LIVE_STATUS"
    assert event_bus.publish.call_args_list[0].args[1] == {
        "engine_state": "RUNNING",
        "scan_state": "SCANNING",
        "grok_status": "IDLE",
        "gemini_status": "IDLE",
        "source": "ingestion.worker",
        "timestamp": event_bus.publish.call_args_list[0].args[1]["timestamp"],
    }
    assert event_bus.publish.call_args_list[1].args[0] == "LIVE_STATUS"
    assert event_bus.publish.call_args_list[1].args[1] == {
        "engine_state": "RUNNING",
        "scan_state": "ERROR",
        "grok_status": "ERROR",
        "gemini_status": "ERROR",
        "source": "ingestion.worker",
        "timestamp": event_bus.publish.call_args_list[1].args[1]["timestamp"],
    }


@pytest.mark.asyncio
async def test_run_ingestion_cycle_skips_when_signal_api_lock_active(monkeypatch) -> None:
    monkeypatch.setattr(settings, "signal_api_lock_enabled", True)

    class StubClient:
        async def fetch_sports_markets(self) -> list[MarketCandidateEvent]:
            return [make_market("m1"), make_market("m2")]

    publisher = MagicMock()
    event_bus = MagicMock()
    published = await run_ingestion_cycle(
        publisher=publisher,
        client=cast(Any, StubClient()),
        event_bus=event_bus,
        open_position_counter=lambda: 2,
    )

    assert published == 0
    publisher.publish.assert_not_called()
    assert event_bus.publish.call_count == 1
    assert event_bus.publish.call_args_list[0].args[1]["scan_state"] == "IDLE"
    assert event_bus.publish.call_args_list[0].args[1]["grok_status"] == "LOCKED"
    assert event_bus.publish.call_args_list[0].args[1]["gemini_status"] == "LOCKED"


@pytest.mark.asyncio
async def test_run_ingestion_cycle_does_not_cap_markets_when_lock_is_idle(monkeypatch) -> None:
    monkeypatch.setattr(settings, "signal_api_lock_enabled", True)

    class StubClient:
        async def fetch_sports_markets(self) -> list[MarketCandidateEvent]:
            return [make_market("m1"), make_market("m2"), make_market("m3")]

    publisher = MagicMock()
    event_bus = MagicMock()
    published = await run_ingestion_cycle(
        publisher=publisher,
        client=cast(Any, StubClient()),
        event_bus=event_bus,
        open_position_counter=lambda: 0,
    )

    assert published == 3
    assert publisher.publish.call_count == 3
