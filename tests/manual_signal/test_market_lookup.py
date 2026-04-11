from __future__ import annotations

from unittest.mock import AsyncMock, Mock, patch

import pytest

from src.iching.weighted_agents.market_lookup import PolymarketMarketLookup
from src.iching.weighted_agents.models import MatchInput


def _make_match(home: str = "Chiefs", away: str = "Ravens", league: str = "NFL") -> MatchInput:
    return MatchInput(
        raw=f"{home} vs {away} / {league}",
        home_team=home,
        away_team=away,
        league=league,
        slug=f"{home.lower()}-vs-{away.lower()}",
    )


def test_odds_filter_block() -> None:
    lookup = PolymarketMarketLookup()
    assert lookup._apply_odds_filter(0.30) == "BLOCK"
    assert lookup._apply_odds_filter(0.44) == "BLOCK"


def test_odds_filter_caution() -> None:
    lookup = PolymarketMarketLookup()
    assert lookup._apply_odds_filter(0.45) == "CAUTION"
    assert lookup._apply_odds_filter(0.54) == "CAUTION"


def test_odds_filter_pass() -> None:
    lookup = PolymarketMarketLookup()
    assert lookup._apply_odds_filter(0.55) == "PASS"
    assert lookup._apply_odds_filter(0.80) == "PASS"


def test_classify_binary() -> None:
    lookup = PolymarketMarketLookup()
    market = {"outcomes": '["Chiefs", "Ravens"]', "outcomePrices": '["0.72", "0.28"]'}
    assert lookup._classify_market(market) == "binary"


def test_classify_three_way() -> None:
    lookup = PolymarketMarketLookup()
    market = {"outcomes": '["Arsenal", "Draw", "Chelsea"]', "outcomePrices": '["0.40", "0.20", "0.40"]'}
    assert lookup._classify_market(market) == "three_way"


def test_classify_unknown_on_bad_data() -> None:
    lookup = PolymarketMarketLookup()
    market = {"outcomes": None}
    assert lookup._classify_market(market) == "unknown"


def test_score_exact_team_match() -> None:
    lookup = PolymarketMarketLookup()
    match = _make_match(home="Chiefs", away="Ravens")
    market = {"question": "Will the Chiefs beat the Ravens?"}
    score = lookup._score_market_match(market, match)
    assert score > 0.5


def test_score_no_match() -> None:
    lookup = PolymarketMarketLookup()
    match = _make_match(home="Chiefs", away="Ravens")
    market = {"question": "Will it rain in Paris tomorrow?"}
    score = lookup._score_market_match(market, match)
    assert score == 0.0


@pytest.mark.asyncio
async def test_lookup_returns_not_found_on_empty_response() -> None:
    lookup = PolymarketMarketLookup()
    with patch("src.iching.weighted_agents.market_lookup.httpx.AsyncClient") as mock_client_cls:
        mock_client = AsyncMock()
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.raise_for_status = Mock()
        mock_response.json = Mock(return_value=[])

        mock_client.get = AsyncMock(return_value=mock_response)
        mock_client_cls.return_value = mock_client

        result = await lookup.lookup(_make_match())

    assert result.market_id is None
    assert result.odds_filter == "PASS"


@pytest.mark.asyncio
async def test_lookup_returns_block_when_odds_low() -> None:
    lookup = PolymarketMarketLookup()
    fake_market = {
        "id": "mkt-123",
        "question": "Will the Chiefs beat the Ravens in NFL?",
        "outcomes": '["Chiefs", "Ravens"]',
        "outcomePrices": '["0.30", "0.70"]',
    }
    with patch("src.iching.weighted_agents.market_lookup.httpx.AsyncClient") as mock_client_cls:
        mock_client = AsyncMock()
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.raise_for_status = Mock()
        mock_response.json = Mock(return_value=[fake_market])

        mock_client.get = AsyncMock(return_value=mock_response)
        mock_client_cls.return_value = mock_client

        result = await lookup.lookup(_make_match())

    assert result.odds_filter == "BLOCK"
    assert result.home_odds == pytest.approx(0.30)

