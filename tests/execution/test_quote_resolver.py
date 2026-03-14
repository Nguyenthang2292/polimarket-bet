from __future__ import annotations

import httpx
import pytest
import respx

from src.events.schemas import TradeDecisionEvent
from src.execution.quote_resolver import PolymarketQuoteResolver, QuoteResolutionError

GAMMA_BASE = "https://gamma-api.polymarket.com"
CLOB_BASE = "https://clob.polymarket.com"

SAMPLE_MARKET = {
    "id": "mkt-001",
    "clobTokenIds": ["0xYES", "0xNO"],
    "minimum_tick_size": "0.01",
    "neg_risk": False,
    "bestBid": 0.63,
    "bestAsk": 0.65,
}


def make_decision(side: str) -> TradeDecisionEvent:
    return TradeDecisionEvent(
        market_id="mkt-001",
        action="ENTER",
        side=side,
        stake_usdc=50.0,
        profile="balanced",
        sizing_mode="percent",
        reasons=["edge"],
    )


@respx.mock
@pytest.mark.asyncio
async def test_resolve_yes_token_and_midpoint() -> None:
    respx.get(f"{GAMMA_BASE}/markets/mkt-001").mock(
        return_value=httpx.Response(200, json=SAMPLE_MARKET),
    )
    route = respx.get(f"{CLOB_BASE}/midpoint").mock(
        return_value=httpx.Response(200, json={"mid": "0.61"}),
    )

    resolver = PolymarketQuoteResolver()
    quote = await resolver.resolve(make_decision("YES"))

    assert quote.token_id == "0xYES"
    assert quote.price == pytest.approx(0.61)
    assert route.calls[0].request.url.params.get("token_id") == "0xYES"


@respx.mock
@pytest.mark.asyncio
async def test_resolve_no_token_and_midpoint() -> None:
    respx.get(f"{GAMMA_BASE}/markets/mkt-001").mock(
        return_value=httpx.Response(200, json=SAMPLE_MARKET),
    )
    route = respx.get(f"{CLOB_BASE}/midpoint").mock(
        return_value=httpx.Response(200, json={"midpoint": 0.41}),
    )

    resolver = PolymarketQuoteResolver()
    quote = await resolver.resolve(make_decision("NO"))

    assert quote.token_id == "0xNO"
    assert quote.price == pytest.approx(0.41)
    assert route.calls[0].request.url.params.get("token_id") == "0xNO"


@respx.mock
@pytest.mark.asyncio
async def test_resolve_fallback_when_midpoint_unavailable() -> None:
    respx.get(f"{GAMMA_BASE}/markets/mkt-001").mock(
        return_value=httpx.Response(200, json=SAMPLE_MARKET),
    )
    respx.get(f"{CLOB_BASE}/midpoint").mock(
        return_value=httpx.Response(503, json={"error": "down"}),
    )

    resolver = PolymarketQuoteResolver()
    quote = await resolver.resolve(make_decision("YES"))

    assert quote.price == pytest.approx(0.65)


@respx.mock
@pytest.mark.asyncio
async def test_resolve_raises_when_market_missing_tokens() -> None:
    respx.get(f"{GAMMA_BASE}/markets/mkt-001").mock(
        return_value=httpx.Response(200, json={"id": "mkt-001", "clobTokenIds": []}),
    )

    resolver = PolymarketQuoteResolver()
    with pytest.raises(QuoteResolutionError, match="clobTokenIds"):
        await resolver.resolve(make_decision("YES"))
