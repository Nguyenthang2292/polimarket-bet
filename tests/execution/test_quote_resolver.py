from __future__ import annotations

import httpx
import pytest
import respx
from typing import Literal

from src.config import settings
from src.events.schemas import TradeDecisionEvent
from src.execution.quote_resolver import PolymarketQuoteResolver, QuoteResolutionError

GAMMA_BASE = "https://gamma-api.polymarket.com"
CLOB_BASE = "https://clob.polymarket.com"

SAMPLE_MARKET = {
    "id": "mkt-001",
    "clobTokenIds": ["0xYES", "0xNO"],
    "minimum_tick_size": "0.01",
    "orderMinSize": 5,
    "neg_risk": False,
    "bestBid": 0.63,
    "bestAsk": 0.65,
}


def make_decision(side: Literal["YES", "NO"], execution_role: Literal["MAKER", "TAKER"] | None = None) -> TradeDecisionEvent:
    return TradeDecisionEvent(
        market_id="mkt-001",
        action="ENTER",
        side=side,
        stake_usdc=50.0,
        profile="balanced",
        sizing_mode="percent",
        reasons=["edge"],
        execution_role=execution_role,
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
    assert quote.price == pytest.approx(0.63)
    assert quote.best_bid == pytest.approx(0.63)
    assert quote.best_ask == pytest.approx(0.65)
    assert quote.midpoint == pytest.approx(0.61)
    assert quote.min_size == pytest.approx(5.0)
    assert quote.price_source == "best_bid"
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
    assert quote.price == pytest.approx(0.35)
    assert quote.best_bid == pytest.approx(0.35)
    assert quote.best_ask == pytest.approx(0.37)
    assert quote.midpoint == pytest.approx(0.41)
    assert quote.price_source == "best_bid"
    assert route.calls[0].request.url.params.get("token_id") == "0xNO"


@respx.mock
@pytest.mark.asyncio
async def test_resolve_taker_uses_best_ask() -> None:
    respx.get(f"{GAMMA_BASE}/markets/mkt-001").mock(
        return_value=httpx.Response(200, json=SAMPLE_MARKET),
    )
    respx.get(f"{CLOB_BASE}/midpoint").mock(
        return_value=httpx.Response(200, json={"mid": "0.61"}),
    )
    decision = make_decision("YES", execution_role="TAKER")
    decision.model_yes_probability = 0.75

    resolver = PolymarketQuoteResolver()
    quote = await resolver.resolve(decision)

    assert quote.execution_role == "TAKER"
    assert quote.order_type == "FAK"
    assert quote.post_only is False
    assert quote.price == pytest.approx(0.65)
    assert quote.price_source == "best_ask"


@respx.mock
@pytest.mark.asyncio
async def test_resolve_maker_role_preserves_maker_safe_quote() -> None:
    respx.get(f"{GAMMA_BASE}/markets/mkt-001").mock(
        return_value=httpx.Response(200, json=SAMPLE_MARKET),
    )
    respx.get(f"{CLOB_BASE}/midpoint").mock(
        return_value=httpx.Response(200, json={"mid": "0.61"}),
    )
    decision = make_decision("YES", execution_role="MAKER")

    resolver = PolymarketQuoteResolver()
    quote = await resolver.resolve(decision)

    assert quote.execution_role == "MAKER"
    assert quote.order_type == "GTC"
    assert quote.post_only is True
    assert quote.price_source == "best_bid"
    assert quote.price == pytest.approx(0.63)


@respx.mock
@pytest.mark.asyncio
async def test_resolve_no_taker_uses_complement_best_ask() -> None:
    respx.get(f"{GAMMA_BASE}/markets/mkt-001").mock(
        return_value=httpx.Response(200, json=SAMPLE_MARKET),
    )
    respx.get(f"{CLOB_BASE}/midpoint").mock(
        return_value=httpx.Response(200, json={"mid": "0.41"}),
    )
    decision = make_decision("NO", execution_role="TAKER")
    decision.model_yes_probability = 0.20

    resolver = PolymarketQuoteResolver()
    quote = await resolver.resolve(decision)

    assert quote.execution_role == "TAKER"
    assert quote.price_source == "best_ask"
    assert quote.price == pytest.approx(0.37)


@respx.mock
@pytest.mark.asyncio
async def test_resolve_taker_fallbacks_to_maker_when_best_ask_missing() -> None:
    market_payload = dict(SAMPLE_MARKET)
    market_payload.pop("bestAsk")
    respx.get(f"{GAMMA_BASE}/markets/mkt-001").mock(
        return_value=httpx.Response(200, json=market_payload),
    )
    respx.get(f"{CLOB_BASE}/midpoint").mock(
        return_value=httpx.Response(200, json={"mid": "0.61"}),
    )
    decision = make_decision("YES", execution_role="TAKER")
    decision.model_yes_probability = 0.80

    resolver = PolymarketQuoteResolver()
    quote = await resolver.resolve(decision)

    assert quote.execution_role == "MAKER"
    assert quote.post_only is True
    assert quote.price == pytest.approx(0.63)
    assert quote.price_source.startswith("nash_taker_fallback_")


@respx.mock
@pytest.mark.asyncio
async def test_resolve_taker_fallbacks_to_maker_on_low_ev_after_price(monkeypatch) -> None:
    monkeypatch.setattr(settings, "nash_taker_min_ev_after_price", 0.02)
    respx.get(f"{GAMMA_BASE}/markets/mkt-001").mock(
        return_value=httpx.Response(200, json=SAMPLE_MARKET),
    )
    respx.get(f"{CLOB_BASE}/midpoint").mock(
        return_value=httpx.Response(200, json={"mid": "0.61"}),
    )
    decision = make_decision("YES", execution_role="TAKER")
    decision.model_yes_probability = 0.60

    resolver = PolymarketQuoteResolver()
    quote = await resolver.resolve(decision)

    assert quote.execution_role == "MAKER"
    assert quote.order_type == "GTC"
    assert quote.post_only is True
    assert quote.price == pytest.approx(0.63)
    assert quote.price_source.startswith("nash_taker_fallback_")


@respx.mock
@pytest.mark.asyncio
async def test_resolve_normalizes_price_to_market_tick_size() -> None:
    market_payload = dict(SAMPLE_MARKET)
    market_payload["bestBid"] = 0.7085853852489279
    market_payload["bestAsk"] = 0.7185853852489279
    respx.get(f"{GAMMA_BASE}/markets/mkt-001").mock(
        return_value=httpx.Response(200, json=market_payload),
    )
    respx.get(f"{CLOB_BASE}/midpoint").mock(
        return_value=httpx.Response(200, json={"mid": "0.71"}),
    )

    resolver = PolymarketQuoteResolver()
    quote = await resolver.resolve(make_decision("YES"))

    assert quote.tick_size == "0.01"
    assert quote.price == pytest.approx(0.70)


@respx.mock
@pytest.mark.asyncio
async def test_resolve_caps_buy_price_below_best_ask_for_post_only() -> None:
    market_payload = dict(SAMPLE_MARKET)
    market_payload["bestBid"] = 0.64
    market_payload["bestAsk"] = 0.64
    respx.get(f"{GAMMA_BASE}/markets/mkt-001").mock(
        return_value=httpx.Response(200, json=market_payload),
    )
    respx.get(f"{CLOB_BASE}/midpoint").mock(
        return_value=httpx.Response(200, json={"mid": "0.64"}),
    )

    resolver = PolymarketQuoteResolver()
    quote = await resolver.resolve(make_decision("YES"))

    assert quote.price == pytest.approx(0.63)
    assert quote.price_source == "best_bid_post_only_cap"


@respx.mock
@pytest.mark.asyncio
async def test_resolve_falls_back_to_best_ask_when_best_bid_missing() -> None:
    market_payload = dict(SAMPLE_MARKET)
    market_payload.pop("bestBid")
    respx.get(f"{GAMMA_BASE}/markets/mkt-001").mock(
        return_value=httpx.Response(200, json=market_payload),
    )
    respx.get(f"{CLOB_BASE}/midpoint").mock(return_value=httpx.Response(503, json={"error": "down"}))

    resolver = PolymarketQuoteResolver()
    quote = await resolver.resolve(make_decision("YES"))

    assert quote.price == pytest.approx(0.64)
    assert quote.price_source == "best_ask_post_only_cap"


@respx.mock
@pytest.mark.asyncio
async def test_resolve_raises_when_top_of_book_missing_even_if_midpoint_exists() -> None:
    market_payload = dict(SAMPLE_MARKET)
    market_payload.pop("bestBid")
    market_payload.pop("bestAsk")
    respx.get(f"{GAMMA_BASE}/markets/mkt-001").mock(
        return_value=httpx.Response(200, json=market_payload),
    )
    respx.get(f"{CLOB_BASE}/midpoint").mock(
        return_value=httpx.Response(200, json={"mid": "0.61"}),
    )

    resolver = PolymarketQuoteResolver()
    with pytest.raises(QuoteResolutionError, match="maker-safe executable price"):
        await resolver.resolve(make_decision("YES"))


@respx.mock
@pytest.mark.asyncio
async def test_resolve_raises_when_market_missing_tokens() -> None:
    respx.get(f"{GAMMA_BASE}/markets/mkt-001").mock(
        return_value=httpx.Response(200, json={"id": "mkt-001", "clobTokenIds": []}),
    )

    resolver = PolymarketQuoteResolver()
    with pytest.raises(QuoteResolutionError, match="clobTokenIds"):
        await resolver.resolve(make_decision("YES"))
