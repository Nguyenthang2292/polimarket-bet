from __future__ import annotations

import httpx
import pytest
import respx

from src.ingestion.polymarket_client import PolymarketAPIError, PolymarketClient

GAMMA_BASE = "https://gamma-api.polymarket.com"
SAMPLE_SPORTS = [
    {
        "id": "100381",
        "name": "Soccer",
        "slug": "soccer",
    }
]
SAMPLE_MARKET = {
    "id": "mkt-001",
    "conditionId": "cond-001",
    "clobTokenIds": ["0xYES", "0xNO"],
    "tags": [{"id": "100381"}],
    "spread": 0.02,
    "liquidity": 50000.0,
    "volume24hr": 10000.0,
    "endDate": "2026-04-01T00:00:00Z",
    "bestBid": 0.63,
    "bestAsk": 0.65,
}


@respx.mock
@pytest.mark.asyncio
async def test_fetch_sports_markets_success() -> None:
    sports_route = respx.get(f"{GAMMA_BASE}/sports").mock(
        return_value=httpx.Response(200, json=SAMPLE_SPORTS),
    )
    markets_route = respx.get(f"{GAMMA_BASE}/markets").mock(
        return_value=httpx.Response(200, json=[SAMPLE_MARKET]),
    )

    client = PolymarketClient()
    markets = await client.fetch_sports_markets()

    assert sports_route.called
    assert markets_route.called
    request = markets_route.calls[0].request
    assert request.url.params.get("active") == "true"
    assert request.url.params.get("closed") == "false"

    assert len(markets) == 1
    assert markets[0].market_id == "mkt-001"
    assert markets[0].sport == "soccer"
    assert markets[0].implied_prob_yes == pytest.approx(0.64, abs=0.01)


@respx.mock
@pytest.mark.asyncio
async def test_fetch_sports_markets_http_error() -> None:
    respx.get(f"{GAMMA_BASE}/sports").mock(
        return_value=httpx.Response(200, json=SAMPLE_SPORTS),
    )
    respx.get(f"{GAMMA_BASE}/markets").mock(
        return_value=httpx.Response(503),
    )
    client = PolymarketClient()
    with pytest.raises(PolymarketAPIError):
        await client.fetch_sports_markets()


@respx.mock
@pytest.mark.asyncio
async def test_fetch_sports_markets_filters_non_sports() -> None:
    respx.get(f"{GAMMA_BASE}/sports").mock(
        return_value=httpx.Response(200, json=SAMPLE_SPORTS),
    )
    non_sports_market = {**SAMPLE_MARKET, "tags": [{"id": "999999"}]}
    respx.get(f"{GAMMA_BASE}/markets").mock(
        return_value=httpx.Response(200, json=[SAMPLE_MARKET, non_sports_market]),
    )
    client = PolymarketClient()
    markets = await client.fetch_sports_markets()
    assert len(markets) == 1


@respx.mock
@pytest.mark.asyncio
async def test_fetch_sports_markets_converts_httpx_error() -> None:
    respx.get(f"{GAMMA_BASE}/sports").mock(
        return_value=httpx.Response(200, json=SAMPLE_SPORTS),
    )
    respx.get(f"{GAMMA_BASE}/markets").mock(
        side_effect=httpx.TimeoutException("timeout"),
    )

    client = PolymarketClient()
    with pytest.raises(PolymarketAPIError, match="request failed"):
        await client.fetch_sports_markets()


@respx.mock
@pytest.mark.asyncio
async def test_fetch_sports_markets_skips_when_bid_or_ask_missing() -> None:
    respx.get(f"{GAMMA_BASE}/sports").mock(
        return_value=httpx.Response(200, json=SAMPLE_SPORTS),
    )
    missing_ask_market = {**SAMPLE_MARKET}
    missing_ask_market.pop("bestAsk")

    respx.get(f"{GAMMA_BASE}/markets").mock(
        return_value=httpx.Response(200, json=[missing_ask_market]),
    )

    client = PolymarketClient()
    markets = await client.fetch_sports_markets()
    assert markets == []
