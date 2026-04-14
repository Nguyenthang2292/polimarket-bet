from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, cast
from unittest.mock import AsyncMock, Mock, patch

import pytest

from src.hedge.resolver import HedgeResolver, HedgeResolverError
from src.iching.weighted_agents.polymarket_link import PolymarketLinkMarket


def _linked_market() -> PolymarketLinkMarket:
    return PolymarketLinkMarket(
        input_link="https://polymarket.com/event/test-market",
        slug="test-market",
        market_id="mkt-001",
        question="Will Team A win?",
        home_team="Team A",
        away_team="Team B",
        league="Test League",
        period=None,
        is_live=True,
        closed=False,
        game_start_time=datetime.now(timezone.utc),
        end_time=None,
    )


class _StubLinkResolver:
    async def resolve(self, _link: str) -> PolymarketLinkMarket:
        return _linked_market()


@pytest.mark.asyncio
async def test_resolver_accepts_2_outcome_market() -> None:
    resolver = HedgeResolver(link_resolver=cast(Any, _StubLinkResolver()))
    with patch("src.hedge.resolver.httpx.AsyncClient") as mock_client_cls:
        mock_client = AsyncMock()
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        response = Mock()
        response.status_code = 200
        response.json = Mock(
            return_value={
                "question": "Will Team A win?",
                "slug": "test-market",
                "outcomes": '["YES","NO"]',
                "clobTokenIds": '["tok-yes","tok-no"]',
                "outcomePrices": '["0.58","0.42"]',
            }
        )
        mock_client.get = AsyncMock(return_value=response)
        mock_client_cls.return_value = mock_client

        market = await resolver.resolve("https://polymarket.com/event/test-market")

    assert market.market_id == "mkt-001"
    assert market.outcome_labels == ("YES", "NO")
    assert market.token_for_outcome("YES") == "tok-yes"
    assert market.token_for_outcome("NO") == "tok-no"


@pytest.mark.asyncio
async def test_resolver_rejects_3_outcome_market() -> None:
    resolver = HedgeResolver(link_resolver=cast(Any, _StubLinkResolver()))
    with patch("src.hedge.resolver.httpx.AsyncClient") as mock_client_cls:
        mock_client = AsyncMock()
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        response = Mock()
        response.status_code = 200
        response.json = Mock(
            return_value={
                "question": "Will Team A win?",
                "slug": "test-market",
                "outcomes": '["YES","NO","DRAW"]',
                "clobTokenIds": '["tok-yes","tok-no","tok-draw"]',
                "outcomePrices": '["0.50","0.30","0.20"]',
            }
        )
        mock_client.get = AsyncMock(return_value=response)
        mock_client_cls.return_value = mock_client

        with pytest.raises(HedgeResolverError):
            await resolver.resolve("https://polymarket.com/event/test-market")


@pytest.mark.asyncio
async def test_resolver_token_mapping_not_by_display_order() -> None:
    resolver = HedgeResolver(link_resolver=cast(Any, _StubLinkResolver()))
    with patch("src.hedge.resolver.httpx.AsyncClient") as mock_client_cls:
        mock_client = AsyncMock()
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        response = Mock()
        response.status_code = 200
        response.json = Mock(
            return_value={
                "question": "Will Team A win?",
                "slug": "test-market",
                "outcomes": '["NO","YES"]',
                "clobTokenIds": '["tok-no","tok-yes"]',
                "outcomePrices": '["0.45","0.55"]',
            }
        )
        mock_client.get = AsyncMock(return_value=response)
        mock_client_cls.return_value = mock_client

        market = await resolver.resolve("https://polymarket.com/event/test-market")

    assert market.token_for_outcome("YES") == "tok-yes"
    assert market.token_for_outcome("NO") == "tok-no"


