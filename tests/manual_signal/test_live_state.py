from __future__ import annotations

from unittest.mock import AsyncMock

import httpx
import pytest
import respx

from src.manual_signal.live_state import (
    ChainLiveStateVerifier,
    GeminiSearchLiveStateVerifier,
    SportradarLiveStateVerifier,
)
from src.manual_signal.models import LiveBetCandidate


@pytest.mark.asyncio
async def test_gemini_live_state_verifier_matches_live_event_from_grounded_search() -> None:
    gemini_client = AsyncMock()
    gemini_client.complete_with_search = AsyncMock(
        return_value="""
        [
          {
            "market_id": "mkt-1",
            "is_live": true,
            "confidence": 0.91,
            "reason": "The match is currently in progress."
          }
        ]
        """
    )

    verifier = GeminiSearchLiveStateVerifier(gemini_client)
    candidate = LiveBetCandidate(
        market_id="mkt-1",
        question="Tomas Barrios vs Iker Velasco",
        home_team="Tomas Barrios",
        away_team="Iker Velasco",
        sport="tennis",
        home_odds=0.14,
        away_odds=0.86,
        leading_team="Iker Velasco",
        leading_odds=0.86,
        elapsed_pct=0.8,
        liquidity=1000.0,
    )

    results = await verifier.filter_live_candidates([candidate])

    assert results == {"mkt-1": True}
    gemini_client.complete_with_search.assert_awaited_once()


@respx.mock
@pytest.mark.asyncio
async def test_chain_live_state_verifier_uses_sportradar_only_for_unresolved_gemini_candidates() -> None:
    route = respx.get(
        "https://api.sportradar.com/tennis/trial/v3/en/schedules/live/summaries.json"
    ).mock(
        return_value=httpx.Response(
            200,
            json={
                "summaries": [
                    {
                        "sport_event": {
                            "competitors": [
                                {"name": "Other Player", "qualifier": "home"},
                                {"name": "Another Player", "qualifier": "away"},
                            ]
                        },
                        "sport_event_status": {"status": "live", "match_status": "2nd_set"},
                    }
                ]
            },
        )
    )

    gemini_client = AsyncMock()
    gemini_client.complete_with_search = AsyncMock(
        return_value="""
        [
          {
            "market_id": "gemini-live",
            "is_live": true,
            "confidence": 0.95,
            "reason": "This match is in progress."
          },
          {
            "market_id": "needs-fallback",
            "is_live": null,
            "confidence": 0.20,
            "reason": "Search results are inconclusive."
          }
        ]
        """
    )

    verifier = ChainLiveStateVerifier(
        [
            GeminiSearchLiveStateVerifier(gemini_client),
            SportradarLiveStateVerifier(api_key="demo-key"),
        ]
    )
    candidates = [
        LiveBetCandidate(
            market_id="gemini-live",
            question="Tomas Barrios vs Iker Velasco",
            home_team="Tomas Barrios",
            away_team="Iker Velasco",
            sport="tennis",
            home_odds=0.14,
            away_odds=0.86,
            leading_team="Iker Velasco",
            leading_odds=0.86,
            elapsed_pct=0.8,
            liquidity=1000.0,
        ),
        LiveBetCandidate(
            market_id="needs-fallback",
            question="Other Player vs Another Player",
            home_team="Other Player",
            away_team="Another Player",
            sport="tennis",
            home_odds=0.45,
            away_odds=0.55,
            leading_team="Another Player",
            leading_odds=0.55,
            elapsed_pct=0.8,
            liquidity=1000.0,
        ),
    ]

    results = await verifier.filter_live_candidates(candidates)

    assert results == {
        "gemini-live": True,
        "needs-fallback": True,
    }
    assert verifier.get_last_verification_sources() == {
        "gemini-live": "gemini_search",
        "needs-fallback": "sportradar",
    }
    gemini_client.complete_with_search.assert_awaited_once()
    assert route.called


@respx.mock
@pytest.mark.asyncio
async def test_sportradar_verifier_matches_live_tennis_event() -> None:
    route = respx.get(
        "https://api.sportradar.com/tennis/trial/v3/en/schedules/live/summaries.json"
    ).mock(
        return_value=httpx.Response(
            200,
            json={
                "summaries": [
                    {
                        "sport_event": {
                            "competitors": [
                                {"name": "Tomas Barrios Vera", "qualifier": "home"},
                                {"name": "Iker Velasco", "qualifier": "away"},
                            ]
                        },
                        "sport_event_status": {"status": "live", "match_status": "3rd_set"},
                    }
                ]
            },
        )
    )

    verifier = SportradarLiveStateVerifier(api_key="demo-key")
    candidate = LiveBetCandidate(
        market_id="mkt-1",
        question="Tomas Barrios vs Iker Velasco",
        home_team="Tomas Barrios",
        away_team="Iker Velasco",
        sport="tennis",
        home_odds=0.14,
        away_odds=0.86,
        leading_team="Iker Velasco",
        leading_odds=0.86,
        elapsed_pct=0.8,
        liquidity=1000.0,
    )

    results = await verifier.filter_live_candidates([candidate])

    assert route.called
    assert results == {"mkt-1": True}


@respx.mock
@pytest.mark.asyncio
async def test_sportradar_verifier_marks_missing_live_match_as_not_live() -> None:
    respx.get(
        "https://api.sportradar.com/tennis/trial/v3/en/schedules/live/summaries.json"
    ).mock(
        return_value=httpx.Response(
            200,
            json={
                "summaries": [
                    {
                        "sport_event": {
                            "competitors": [
                                {"name": "Someone Else", "qualifier": "home"},
                                {"name": "Another Player", "qualifier": "away"},
                            ]
                        },
                        "sport_event_status": {"status": "live", "match_status": "2nd_set"},
                    }
                ]
            },
        )
    )

    verifier = SportradarLiveStateVerifier(api_key="demo-key")
    candidate = LiveBetCandidate(
        market_id="mkt-2",
        question="Tomas Barrios vs Iker Velasco",
        home_team="Tomas Barrios",
        away_team="Iker Velasco",
        sport="tennis",
        home_odds=0.14,
        away_odds=0.86,
        leading_team="Iker Velasco",
        leading_odds=0.86,
        elapsed_pct=0.8,
        liquidity=1000.0,
    )

    results = await verifier.filter_live_candidates([candidate])

    assert results == {"mkt-2": False}


@pytest.mark.asyncio
async def test_sportradar_verifier_returns_none_for_unsupported_sport() -> None:
    verifier = SportradarLiveStateVerifier(api_key="demo-key")
    candidate = LiveBetCandidate(
        market_id="mkt-3",
        question="Chiefs vs Ravens",
        home_team="Chiefs",
        away_team="Ravens",
        sport="nfl",
        home_odds=0.65,
        away_odds=0.35,
        leading_team="Chiefs",
        leading_odds=0.65,
        elapsed_pct=0.7,
        liquidity=1000.0,
    )

    results = await verifier.filter_live_candidates([candidate])

    assert results == {"mkt-3": None}
