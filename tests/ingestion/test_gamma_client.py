from __future__ import annotations

import asyncio
from typing import Any, cast

import httpx
import pytest
import respx

from src.ingestion.gamma_client import GAMMA_BASE, GammaAPIError, PolymarketGammaClient


@respx.mock
@pytest.mark.asyncio
async def test_fetch_markets_parses_raw_market_from_outcome_prices() -> None:
    sample = {
        "id": "mkt-1",
        "conditionId": "cond-1",
        "question": "Will BTC be above 100k?",
        "outcomePrices": "[0.61, 0.39]",
        "liquidity": 1200,
        "volume": 5400,
        "endDate": "2026-05-01T00:00:00Z",
        "clobTokenIds": "[\"yes-token\", \"no-token\"]",
        "tags": [{"slug": "crypto"}, {"id": "100001"}],
    }

    route = respx.get(f"{GAMMA_BASE}/markets").mock(return_value=httpx.Response(200, json=[sample]))

    client = PolymarketGammaClient()
    markets = await client.fetch_markets(active_only=True, order="endDate")

    assert route.called
    request = cast(httpx.Request, route.calls[0].request)  # type: ignore[reportUnknownMemberType]
    assert request.url.params.get("active") == "true"
    assert request.url.params.get("closed") == "false"
    assert request.url.params.get("order") == "endDate"
    assert request.url.params.get("offset") == "0"
    assert request.url.params.get("limit") == "500"

    assert len(markets) == 1
    market = markets[0]
    assert market.market_id == "mkt-1"
    assert market.condition_id == "cond-1"
    assert market.question == "Will BTC be above 100k?"
    assert market.yes_price == pytest.approx(0.61)
    assert market.no_price == pytest.approx(0.39)
    assert market.best_bid == pytest.approx(0.0)
    assert market.best_ask == pytest.approx(0.0)
    assert market.token_yes == "yes-token"
    assert market.token_no == "no-token"
    assert market.tags == frozenset({"crypto", "100001"})


@respx.mock
@pytest.mark.asyncio
async def test_fetch_markets_falls_back_to_best_bid_ask() -> None:
    sample = {
        "id": "mkt-2",
        "conditionId": "cond-2",
        "question": "Will ETH be up?",
        "bestBid": 0.54,
        "bestAsk": 0.58,
        "liquidity": 5000,
        "volume24hr": 900,
        "endDate": "2026-05-02T00:00:00Z",
        "clobTokenIds": ["yes-2", "no-2"],
        "tags": [],
    }

    respx.get(f"{GAMMA_BASE}/markets").mock(return_value=httpx.Response(200, json=[sample]))

    client = PolymarketGammaClient()
    markets = await client.fetch_markets(limit=1)

    assert len(markets) == 1
    assert markets[0].yes_price == pytest.approx(0.56)
    assert markets[0].no_price == pytest.approx(0.44)
    assert markets[0].best_bid == pytest.approx(0.54)
    assert markets[0].best_ask == pytest.approx(0.58)
    assert markets[0].volume == pytest.approx(900.0)


@respx.mock
@pytest.mark.asyncio
async def test_fetch_markets_uses_requested_limit_as_page_size_when_smaller_than_default() -> None:
    sample = {
        "id": "mkt-limit",
        "conditionId": "cond-limit",
        "question": "Will gamma respect smaller page size?",
        "outcomePrices": "[0.55, 0.45]",
        "liquidity": 2500,
        "volume": 1200,
        "endDate": "2026-05-05T00:00:00Z",
        "clobTokenIds": "[\"yes-limit\", \"no-limit\"]",
    }
    route = respx.get(f"{GAMMA_BASE}/markets").mock(return_value=httpx.Response(200, json=[sample]))

    client = PolymarketGammaClient()
    markets = await client.fetch_markets(limit=50)

    assert len(markets) == 1
    request = cast(httpx.Request, route.calls[0].request)  # type: ignore[reportUnknownMemberType]
    assert request.url.params.get("limit") == "50"


@respx.mock
@pytest.mark.asyncio
async def test_fetch_markets_falls_back_no_price_when_second_outcome_missing() -> None:
    sample = {
        "id": "mkt-3",
        "conditionId": "cond-3",
        "question": "Will SOL be up?",
        "outcomePrices": [0.37],
        "liquidity": 2100,
        "volume": 400,
        "endDate": "2026-05-03T00:00:00Z",
        "clobTokenIds": ["yes-3", "no-3"],
    }
    respx.get(f"{GAMMA_BASE}/markets").mock(return_value=httpx.Response(200, json=[sample]))

    client = PolymarketGammaClient()
    markets = await client.fetch_markets(limit=1)

    assert len(markets) == 1
    assert markets[0].yes_price == pytest.approx(0.37)
    assert markets[0].no_price == pytest.approx(0.63)


@respx.mock
@pytest.mark.asyncio
async def test_fetch_markets_raises_on_http_error() -> None:
    respx.get(f"{GAMMA_BASE}/markets").mock(return_value=httpx.Response(503, text="unavailable"))
    client = PolymarketGammaClient()

    with pytest.raises(GammaAPIError, match="returned 503"):
        await client.fetch_markets()


@respx.mock
@pytest.mark.asyncio
async def test_fetch_markets_http_error_without_message_includes_exception_type() -> None:
    request = httpx.Request("GET", f"{GAMMA_BASE}/markets")
    respx.get(f"{GAMMA_BASE}/markets").mock(side_effect=httpx.ReadTimeout("", request=request))
    client = PolymarketGammaClient()

    with pytest.raises(GammaAPIError, match="ReadTimeout"):
        await client.fetch_markets()


def test_fetch_markets_limit_zero_short_circuit() -> None:
    client = PolymarketGammaClient()

    async def _run() -> list[Any]:
        return await client.fetch_markets(limit=0)

    assert asyncio.run(_run()) == []


@respx.mock
@pytest.mark.asyncio
async def test_fetch_market_by_id_returns_market_when_found() -> None:
    sample = {
        "id": "mkt-one",
        "conditionId": "cond-one",
        "question": "Will this happen?",
        "outcomePrices": [0.42, 0.58],
        "liquidity": 3000,
        "volume": 800,
        "endDate": "2026-05-10T00:00:00Z",
        "clobTokenIds": ["yes-token", "no-token"],
    }
    route = respx.get(f"{GAMMA_BASE}/markets").mock(return_value=httpx.Response(200, json=[sample]))

    client = PolymarketGammaClient()
    market = await client.fetch_market_by_id("mkt-one")

    assert route.called
    request = cast(httpx.Request, route.calls[0].request)  # type: ignore[reportUnknownMemberType]
    assert request.url.params.get("id") == "mkt-one"
    assert request.url.params.get("limit") == "1"
    assert market is not None
    assert market.market_id == "mkt-one"
    assert market.yes_price == pytest.approx(0.42)


@respx.mock
@pytest.mark.asyncio
async def test_fetch_market_by_id_returns_none_for_non_200() -> None:
    respx.get(f"{GAMMA_BASE}/markets").mock(return_value=httpx.Response(404, json={"detail": "not found"}))

    client = PolymarketGammaClient()
    assert await client.fetch_market_by_id("missing") is None


@respx.mock
@pytest.mark.asyncio
async def test_fetch_market_by_id_raises_on_http_error() -> None:
    respx.get(f"{GAMMA_BASE}/markets").mock(side_effect=httpx.ReadTimeout("timeout"))

    client = PolymarketGammaClient()
    with pytest.raises(GammaAPIError, match="Gamma /markets\\?id= request failed"):
        await client.fetch_market_by_id("mkt-timeout")
