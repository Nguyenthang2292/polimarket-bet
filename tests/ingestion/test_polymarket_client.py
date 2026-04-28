from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, cast

import httpx
import pytest
import respx

from src.ingestion.polymarket_client import (
    PolymarketAPIError,
    PolymarketClient,
    filter_markets_by_horizon,
    filter_markets_for_live_trading,
)

GAMMA_BASE = "https://gamma-api.polymarket.com"
SAMPLE_SPORTS = [
    {
        "id": "100381",
        "name": "Soccer",
        "slug": "soccer",
    }
]
SAMPLE_MARKET: dict[str, Any] = {
    "id": "mkt-001",
    "conditionId": "cond-001",
    "clobTokenIds": ["0xYES", "0xNO"],
    "tags": [{"id": "100381"}],
    "spread": 0.02,
    "liquidity": 50000.0,
    "volume24hr": 10000.0,
    "endDate": "2026-04-01T00:00:00Z",
    "gameStartTime": "2026-03-31T22:00:00Z",
    "bestBid": 0.63,
    "bestAsk": 0.65,
}
SAMPLE_NEW_SCHEMA_SPORTS = [
    {
        "id": 1,
        "sport": "nhl",
        "tags": "1,100149,100639",
    }
]
SAMPLE_NEW_SCHEMA_MARKET: dict[str, Any] = {
    "id": "mkt-nhl-001",
    "conditionId": "cond-nhl-001",
    "clobTokenIds": "[\"0xYES2\", \"0xNO2\"]",
    "tags": None,
    "spread": 0.03,
    "liquidity": 75000.0,
    "volume24hr": 12000.0,
    "endDate": "2026-06-01T00:00:00Z",
    "bestBid": 0.54,
    "bestAsk": 0.58,
    "question": "Will the Carolina Hurricanes win the 2026 NHL Stanley Cup?",
    "events": [
        {
            "title": "2026 NHL Stanley Cup Champion",
            "slug": "2026-nhl-stanley-cup-champion",
            "ticker": "2026-nhl-stanley-cup-champion",
        }
    ],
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
    request = cast(httpx.Request, markets_route.calls[0].request)  # type: ignore[reportUnknownMemberType]
    assert request.url.params.get("active") == "true"
    assert request.url.params.get("closed") == "false"

    assert len(markets) == 1
    assert markets[0].market_id == "mkt-001"
    assert markets[0].sport == "soccer"
    assert markets[0].implied_prob_yes == pytest.approx(0.64, abs=0.01)  # type: ignore[reportUnknownMemberType]
    assert markets[0].game_start_time == datetime(2026, 3, 31, 22, 0, tzinfo=timezone.utc)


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
    non_sports_market: dict[str, Any] = {**SAMPLE_MARKET, "tags": [{"id": "999999"}]}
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
    missing_ask_market: dict[str, Any] = {**SAMPLE_MARKET}
    missing_ask_market.pop("bestAsk")

    respx.get(f"{GAMMA_BASE}/markets").mock(
        return_value=httpx.Response(200, json=[missing_ask_market]),
    )

    client = PolymarketClient()
    markets = await client.fetch_sports_markets()
    assert markets == []


@respx.mock
@pytest.mark.asyncio
async def test_fetch_sports_markets_handles_markets_pagination() -> None:
    respx.get(f"{GAMMA_BASE}/sports").mock(
        return_value=httpx.Response(200, json=SAMPLE_SPORTS),
    )

    first_page: list[dict[str, Any]] = [dict(SAMPLE_MARKET, id=f"mkt-{idx:03d}") for idx in range(500)]
    second_page: list[dict[str, Any]] = [dict(SAMPLE_MARKET, id="mkt-999")]
    call_index = {"value": 0}

    def markets_callback(request: httpx.Request) -> httpx.Response:
        offset = request.url.params.get("offset")
        limit = request.url.params.get("limit")
        assert limit == "500"

        if call_index["value"] == 0:
            assert offset == "0"
            call_index["value"] += 1
            return httpx.Response(200, json=first_page)

        assert offset == "500"
        call_index["value"] += 1
        return httpx.Response(200, json=second_page)

    respx.get(f"{GAMMA_BASE}/markets").mock(side_effect=markets_callback)

    client = PolymarketClient()
    markets = await client.fetch_sports_markets()

    assert call_index["value"] == 2
    assert len(markets) == 501


@respx.mock
@pytest.mark.asyncio
async def test_fetch_sports_markets_supports_current_gamma_schema() -> None:
    respx.get(f"{GAMMA_BASE}/sports").mock(
        return_value=httpx.Response(200, json=SAMPLE_NEW_SCHEMA_SPORTS),
    )
    respx.get(f"{GAMMA_BASE}/markets").mock(
        return_value=httpx.Response(200, json=[SAMPLE_NEW_SCHEMA_MARKET]),
    )

    client = PolymarketClient()
    markets = await client.fetch_sports_markets()

    assert len(markets) == 1
    assert markets[0].market_id == "mkt-nhl-001"
    assert markets[0].sport == "nhl"
    assert markets[0].token_yes == "0xYES2"
    assert markets[0].token_no == "0xNO2"


@respx.mock
@pytest.mark.asyncio
async def test_fetch_sports_markets_keeps_non_sports_out_when_tags_missing() -> None:
    respx.get(f"{GAMMA_BASE}/sports").mock(
        return_value=httpx.Response(200, json=SAMPLE_NEW_SCHEMA_SPORTS),
    )
    non_sports_market: dict[str, Any] = {
        **SAMPLE_NEW_SCHEMA_MARKET,
        "id": "mkt-politics-001",
        "question": "Will candidate X win the election?",
        "events": [{"title": "2028 election winner", "slug": "2028-election-winner", "ticker": "2028-election"}],
    }
    respx.get(f"{GAMMA_BASE}/markets").mock(
        return_value=httpx.Response(200, json=[non_sports_market]),
    )

    client = PolymarketClient()
    markets = await client.fetch_sports_markets()

    assert markets == []


def test_filter_markets_by_horizon_keeps_short_events_only() -> None:
    now = datetime.now(timezone.utc)
    short_market = _to_candidate(resolve_time=now + timedelta(hours=6))
    long_market = _to_candidate(resolve_time=now + timedelta(hours=72), market_id="mkt-long")

    kept, filtered = filter_markets_by_horizon(
        [short_market, long_market],
        max_horizon_hours=24,
        now=now,
    )

    assert [item.market_id for item in kept] == ["mkt-001"]
    assert filtered == 1


def test_filter_markets_by_horizon_prefers_game_start_time_over_resolve_time() -> None:
    now = datetime(2026, 4, 1, 12, 0, tzinfo=timezone.utc)
    starts_soon_resolves_late = _to_candidate(
        resolve_time=now + timedelta(hours=72),
        game_start_time=now + timedelta(hours=2),
        market_id="mkt-start-soon",
    )
    starts_late_resolves_soon = _to_candidate(
        resolve_time=now + timedelta(hours=2),
        game_start_time=now + timedelta(hours=13),
        market_id="mkt-start-late",
    )

    kept, filtered = filter_markets_by_horizon(
        [starts_soon_resolves_late, starts_late_resolves_soon],
        max_horizon_hours=3,
        now=now,
    )

    assert [item.market_id for item in kept] == ["mkt-start-soon"]
    assert filtered == 1


def test_filter_markets_for_live_trading_uses_missing_start_horizon_fallback() -> None:
    now = datetime(2026, 4, 1, 12, 0, tzinfo=timezone.utc)
    missing_start_keep = _to_candidate(
        resolve_time=now + timedelta(hours=2),
        market_id="mkt-missing-start-keep",
    )
    missing_start_drop = _to_candidate(
        resolve_time=now + timedelta(hours=5),
        market_id="mkt-missing-start-drop",
    )

    kept, filtered = filter_markets_for_live_trading(
        [missing_start_keep, missing_start_drop],
        start_window_hours=0.5,
        max_elapsed_fraction=1.0 / 3,
        missing_start_horizon_hours=3.0,
        now=now,
    )

    assert [item.market_id for item in kept] == ["mkt-missing-start-keep"]
    assert filtered == 1


def test_filter_markets_for_live_trading_uses_start_window_when_game_start_exists() -> None:
    now = datetime(2026, 4, 1, 12, 0, tzinfo=timezone.utc)
    starts_soon = _to_candidate(
        resolve_time=now + timedelta(hours=4),
        game_start_time=now + timedelta(minutes=45),
        market_id="mkt-starts-soon",
    )
    starts_late = _to_candidate(
        resolve_time=now + timedelta(hours=4),
        game_start_time=now + timedelta(hours=2),
        market_id="mkt-starts-late",
    )

    kept, filtered = filter_markets_for_live_trading(
        [starts_soon, starts_late],
        start_window_hours=1.0,
        max_elapsed_fraction=1.0 / 3,
        missing_start_horizon_hours=24.0,
        now=now,
    )

    assert [item.market_id for item in kept] == ["mkt-starts-soon"]
    assert filtered == 1


def _to_candidate(
    *,
    resolve_time: datetime,
    market_id: str = "mkt-001",
    game_start_time: datetime | None = None,
):
    from src.events.schemas import MarketCandidateEvent

    return MarketCandidateEvent(
        market_id=market_id,
        condition_id=f"cond-{market_id}",
        token_yes=f"yes-{market_id}",
        token_no=f"no-{market_id}",
        sport="soccer",
        spread=0.01,
        liquidity=1000.0,
        volume=1000.0,
        resolve_time=resolve_time,
        implied_prob_yes=0.55,
        game_start_time=game_start_time,
    )
