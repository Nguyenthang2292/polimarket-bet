from __future__ import annotations

from datetime import datetime
from unittest.mock import MagicMock

import pytest

from src.events.schemas import MarketCandidateEvent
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
    published = await run_ingestion_cycle(publisher=publisher, client=StubClient())

    assert published == 2
    assert publisher.publish.call_count == 2


@pytest.mark.asyncio
async def test_run_ingestion_cycle_returns_zero_on_api_error() -> None:
    class FailingClient:
        async def fetch_sports_markets(self) -> list[MarketCandidateEvent]:
            raise PolymarketAPIError("upstream error")

    publisher = MagicMock()
    published = await run_ingestion_cycle(publisher=publisher, client=FailingClient())

    assert published == 0
    publisher.publish.assert_not_called()

