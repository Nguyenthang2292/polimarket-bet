from __future__ import annotations

import asyncio

from src.enrichment.serp_client import SerpResult
from src.manual_signal.models import MatchInput
from src.manual_signal.sources import GeminiSignalSource, GrokSignalSource, SerpSignalSource


class _StubGrokClient:
    async def get_latest_model(self) -> str:
        return "grok-latest"

    async def chat_complete_with_tools(self, model: str, messages: list[dict], tools: list[dict]) -> str:
        assert model == "grok-latest"
        assert tools
        return "WINNER: Team Home\nCONFIDENCE: 78%\nREASONING: Strong recent form."


class _StubGeminiClient:
    def __init__(self, search_response: str, complete_response: str | None = None) -> None:
        self._search_response = search_response
        self._complete_response = complete_response or search_response

    async def complete_with_search(self, prompt: str) -> str:
        assert "WINNER:" in prompt
        return self._search_response

    async def complete(self, prompt: str) -> str:
        assert "WINNER:" in prompt
        return self._complete_response


class _StubSerpClient:
    async def search_news(self, query: str) -> list[SerpResult]:
        assert "prediction" in query
        return [
            SerpResult(
                title="Preview",
                snippet="Home team has momentum.",
                source="News",
                link="https://example.com",
                published_date=None,
            )
        ]


def _match() -> MatchInput:
    return MatchInput(
        raw="Team Home vs Team Away / League",
        home_team="Team Home",
        away_team="Team Away",
        league="League",
        slug="team-home-vs-team-away-league",
    )


def test_grok_signal_source_parses_response() -> None:
    source = GrokSignalSource(_StubGrokClient())
    result = asyncio.run(source.predict(_match()))

    assert result.error is None
    assert result.predicted_winner == "Team Home"
    assert result.confidence == 0.78


def test_gemini_signal_source_parses_response() -> None:
    gemini = _StubGeminiClient("WINNER: Team Away\nCONFIDENCE: 0.66\nREASONING: Better defense.")
    source = GeminiSignalSource(gemini)
    result = asyncio.run(source.predict(_match()))

    assert result.error is None
    assert result.predicted_winner == "Team Away"
    assert result.confidence == 0.66


def test_serp_signal_source_uses_serp_and_gemini_synthesis() -> None:
    gemini = _StubGeminiClient(
        search_response="",
        complete_response="WINNER: Draw\nCONFIDENCE: 55%\nREASONING: Balanced matchup.",
    )
    source = SerpSignalSource(_StubSerpClient(), gemini)
    result = asyncio.run(source.predict(_match()))

    assert result.error is None
    assert result.predicted_winner == "Draw"
    assert result.confidence == 0.55
