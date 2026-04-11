from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from src.iching.weighted_agents.polymarket_link import (
    PolymarketLinkMarket,
    PolymarketLinkResolver,
    is_supported_polymarket_link,
)


def test_is_supported_polymarket_link_accepts_polymarket_domain_only() -> None:
    assert is_supported_polymarket_link(
        "https://polymarket.com/esports/dota-2/premier-series/dota2-l1ga-pi-2026-04-06"
    )
    assert is_supported_polymarket_link("https://polymarket.com/?market_id=1881444")
    assert not is_supported_polymarket_link("https://gamma-api.polymarket.com/markets/1881444")


def test_parse_reference_accepts_polymarket_market_id_query() -> None:
    parsed = PolymarketLinkResolver._parse_reference("https://polymarket.com/?market_id=1881444")

    assert parsed.kind == "market_id"
    assert parsed.value == "1881444"


def test_parse_reference_rejects_gamma_links() -> None:
    with pytest.raises(ValueError, match="gamma-api links are not supported"):
        PolymarketLinkResolver._parse_reference("https://gamma-api.polymarket.com/markets/1881444")


def test_minutes_remaining_ignores_unreasonable_future_estimate() -> None:
    now = datetime.now(timezone.utc)
    market = PolymarketLinkMarket(
        input_link="https://polymarket.com/esports/example/future-match",
        slug="future-match",
        market_id="mkt-future",
        question="Future Team A vs Future Team B",
        home_team="Future Team A",
        away_team="Future Team B",
        league="Future League",
        period=None,
        is_live=True,
        closed=False,
        game_start_time=now + timedelta(days=7),
        end_time=None,
        sport_hint="esports",
        estimated_duration_minutes=150,
    )

    assert market.minutes_remaining(now=now) is None

