from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest

from src.manual_signal.market_lookup import PolymarketMarketLookup
from src.manual_signal.models import MarketLookupResult
from src.manual_signal.polymarket_link import PolymarketLinkMarket
from src.manual_signal.time_checker import TimeChecker


class _StubMarketLookup:
    def __init__(self, result: MarketLookupResult | None = None) -> None:
        self.calls: list[object] = []
        self._result = result or MarketLookupResult(
            market_id="mkt-1",
            market_question="Will Team Home beat Team Away?",
            market_type="binary",
            home_odds=0.61,
            away_odds=0.39,
            odds_filter="PASS",
            warning=None,
        )

    async def lookup(self, match: object) -> MarketLookupResult:
        self.calls.append(match)
        return self._result


class _StubLinkResolver:
    async def resolve(self, _link: str) -> PolymarketLinkMarket:
        now = datetime.now(timezone.utc)
        return PolymarketLinkMarket(
            input_link="https://polymarket.com/esports/dota-2/premier-series/dota2-l1ga-pi-2026-04-06",
            slug="dota2-l1ga-pi-2026-04-06",
            market_id="1881444",
            question="Dota 2: L1ga Team vs Pipsqueak+4 - PREMIER SERIES Group B",
            home_team="L1ga Team",
            away_team="Pipsqueak+4",
            league="PREMIER SERIES Group B",
            period="3/3",
            is_live=True,
            closed=False,
            game_start_time=now - timedelta(minutes=20),
            end_time=now + timedelta(minutes=100),
        )


class _FutureLinkResolver:
    async def resolve(self, _link: str) -> PolymarketLinkMarket:
        now = datetime.now(timezone.utc)
        return PolymarketLinkMarket(
            input_link="https://polymarket.com/esports/dota-2/premier-series/dota2-l1ga-pi-2026-04-06",
            slug="dota2-l1ga-pi-2026-04-06",
            market_id="1881444",
            question="Dota 2: L1ga Team vs Pipsqueak+4 - PREMIER SERIES Group B",
            home_team="L1ga Team",
            away_team="Pipsqueak+4",
            league="PREMIER SERIES Group B",
            period="3/3",
            is_live=True,
            closed=False,
            game_start_time=now + timedelta(days=7),
            end_time=None,
        )


@pytest.mark.asyncio
async def test_time_checker_check_returns_live_result_for_valid_match() -> None:
    gemini_client = AsyncMock()
    gemini_client.complete_with_search = AsyncMock(
        return_value="""
        {
          "found": true,
          "period": "2nd Half",
          "minutes_remaining": 32,
          "match_name": "Team Home vs Team Away",
          "league": "League",
          "confidence": 0.85,
          "reason": "Live match found"
        }
        """
    )
    market_lookup = _StubMarketLookup()
    checker = TimeChecker(gemini_client=gemini_client, market_lookup=market_lookup)

    result = await checker.check("Team Home vs Team Away / League")

    assert result.found is True
    assert result.period == "2nd Half"
    assert result.minutes_remaining == 32
    assert result.match_confidence == pytest.approx(0.85)
    assert result.polymarket_confirmed is True
    assert result.polymarket_market_id == "mkt-1"
    gemini_client.complete_with_search.assert_awaited_once()
    assert len(market_lookup.calls) == 1


@pytest.mark.asyncio
async def test_time_checker_check_returns_error_when_match_not_live() -> None:
    gemini_client = AsyncMock()
    gemini_client.complete_with_search = AsyncMock(
        return_value="""
        {
          "found": false,
          "period": null,
          "minutes_remaining": null,
          "match_name": null,
          "league": null,
          "confidence": 0.2,
          "reason": "No live event found"
        }
        """
    )
    market_lookup = _StubMarketLookup()
    checker = TimeChecker(gemini_client=gemini_client, market_lookup=market_lookup)

    result = await checker.check("Team Home vs Team Away / League")

    assert result.found is False
    assert "Khong tim thay" in result.error
    assert market_lookup.calls == []


@pytest.mark.asyncio
async def test_time_checker_check_handles_malformed_json_response() -> None:
    gemini_client = AsyncMock()
    gemini_client.complete_with_search = AsyncMock(return_value="not-json")
    checker = TimeChecker(gemini_client=gemini_client, market_lookup=_StubMarketLookup())

    result = await checker.check("Team Home vs Team Away / League")

    assert result.found is False
    assert result.error is not None


@pytest.mark.asyncio
async def test_time_checker_check_treats_low_confidence_as_not_found() -> None:
    gemini_client = AsyncMock()
    gemini_client.complete_with_search = AsyncMock(
        return_value="""
        {
          "found": true,
          "period": "Q3",
          "minutes_remaining": 5,
          "match_name": "Team Home vs Team Away",
          "league": "League",
          "confidence": 0.49,
          "reason": "Uncertain result"
        }
        """
    )
    market_lookup = _StubMarketLookup()
    checker = TimeChecker(gemini_client=gemini_client, market_lookup=market_lookup)

    result = await checker.check("Team Home vs Team Away / League")

    assert result.found is False
    assert "Khong tim thay" in result.error
    assert market_lookup.calls == []


def test_parse_gemini_response_handles_common_edge_cases() -> None:
    checker = TimeChecker(gemini_client=AsyncMock(), market_lookup=_StubMarketLookup())

    fenced = checker._parse_gemini_response(
        """
        ```json
        {
          "found": true,
          "period": "1st Half",
          "minutes_remaining": 11,
          "confidence": 87
        }
        ```
        """
    )
    assert fenced["found"] is True
    assert fenced["period"] == "1st Half"
    assert fenced["minutes_remaining"] == 11
    assert fenced["confidence"] == pytest.approx(0.87)

    payload = checker._parse_gemini_response(
        """

        [
          {
            "found": true,
            "period": "Q1",
            "minutes_remaining": 8,
            "confidence": "0.75"
          }
        ]
        """
    )
    assert payload["period"] == "Q1"
    assert payload["minutes_remaining"] == 8
    assert payload["confidence"] == pytest.approx(0.75)


def test_time_checker_uses_same_polymarket_odds_filter_helper() -> None:
    assert PolymarketMarketLookup._apply_odds_filter(0.61) == "PASS"


@pytest.mark.asyncio
async def test_time_checker_check_uses_link_resolver_without_gemini_search() -> None:
    gemini_client = AsyncMock()
    gemini_client.complete_with_search = AsyncMock()
    market_lookup = _StubMarketLookup()
    checker = TimeChecker(
        gemini_client=gemini_client,
        market_lookup=market_lookup,
        link_resolver=_StubLinkResolver(),
    )

    result = await checker.check("https://polymarket.com/esports/dota-2/premier-series/dota2-l1ga-pi-2026-04-06")

    assert result.found is True
    assert result.period == "3/3"
    assert result.polymarket_market_id == "1881444"
    assert result.polymarket_confirmed is True
    gemini_client.complete_with_search.assert_not_called()
    assert market_lookup.calls == []


@pytest.mark.asyncio
async def test_time_checker_check_returns_not_found_for_future_link_start_time() -> None:
    gemini_client = AsyncMock()
    gemini_client.complete_with_search = AsyncMock()
    market_lookup = _StubMarketLookup()
    checker = TimeChecker(
        gemini_client=gemini_client,
        market_lookup=market_lookup,
        link_resolver=_FutureLinkResolver(),
    )

    result = await checker.check("https://polymarket.com/esports/dota-2/premier-series/dota2-l1ga-pi-2026-04-06")

    assert result.found is False
    assert "Khong tim thay" in (result.error or "")
    assert result.polymarket_confirmed is True
    assert result.polymarket_market_id == "1881444"
    gemini_client.complete_with_search.assert_not_called()
    assert market_lookup.calls == []
