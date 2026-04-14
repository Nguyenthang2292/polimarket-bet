from __future__ import annotations

import asyncio
from typing import Any, cast

from src.enrichment.serp_client import SerpResult
from src.iching.weighted_agents.models import MatchInput
from src.iching.weighted_agents.sources import (
    GeminiSignalSource,
    GrokSignalSource,
    SerpSignalSource,
    _build_analysis_prompt,
)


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


class _TimeoutThenSuccessGeminiClient:
    def __init__(self) -> None:
        self.search_calls = 0

    async def complete_with_search(self, prompt: str) -> str:
        assert "WINNER:" in prompt
        self.search_calls += 1
        if self.search_calls == 1:
            raise asyncio.TimeoutError()
        return "WINNER: Team Home\nCONFIDENCE: 0.71\nREASONING: Recovered on retry."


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


def _make_match(home: str = "T1", away: str = "G2", league: str = "LCK") -> MatchInput:
    return MatchInput(
        raw=f"{home} vs {away} / {league}",
        home_team=home,
        away_team=away,
        league=league,
        slug=f"{home.lower()}-vs-{away.lower()}",
    )


def test_binary_prompt_excludes_draw() -> None:
    prompt = _build_analysis_prompt(_make_match(), is_binary=True)
    assert "Draw" not in prompt
    assert "draw" not in prompt.lower() or "no draw" in prompt.lower()


def test_binary_prompt_excludes_football_hardcode() -> None:
    prompt = _build_analysis_prompt(_make_match(), is_binary=True)
    assert "football match" not in prompt.lower()


def test_binary_prompt_includes_both_teams() -> None:
    prompt = _build_analysis_prompt(_make_match(home="Chiefs", away="Ravens"), is_binary=True)
    assert "Chiefs" in prompt
    assert "Ravens" in prompt


def test_binary_prompt_winner_options_no_draw() -> None:
    prompt = _build_analysis_prompt(_make_match(home="Djokovic", away="Alcaraz"), is_binary=True)
    assert '"Djokovic" or "Alcaraz"' in prompt


def test_three_way_prompt_includes_draw() -> None:
    prompt = _build_analysis_prompt(_make_match(home="Arsenal", away="Chelsea"), is_binary=False)
    assert "Draw" in prompt


def test_sport_label_injected() -> None:
    prompt = _build_analysis_prompt(_make_match(), is_binary=True, sport="esports")
    assert "esports" in prompt


def test_default_is_binary_true() -> None:
    prompt = _build_analysis_prompt(_make_match())
    assert "Draw" not in prompt


def test_grok_signal_source_parses_response() -> None:
    source = GrokSignalSource(cast(Any, _StubGrokClient()))
    result = asyncio.run(source.predict(_match()))

    assert result.error is None
    assert result.predicted_winner == "Team Home"
    assert result.confidence == 0.78


def test_gemini_signal_source_parses_response() -> None:
    gemini = _StubGeminiClient("WINNER: Team Away\nCONFIDENCE: 0.66\nREASONING: Better defense.")
    source = GeminiSignalSource(cast(Any, gemini))
    result = asyncio.run(source.predict(_match()))

    assert result.error is None
    assert result.predicted_winner == "Team Away"
    assert result.confidence == 0.66


def test_gemini_signal_source_retries_after_timeout() -> None:
    gemini = _TimeoutThenSuccessGeminiClient()
    source = GeminiSignalSource(cast(Any, gemini))

    result = asyncio.run(source.predict(_match()))

    assert gemini.search_calls == 2
    assert result.error is None
    assert result.predicted_winner == "Team Home"
    assert result.confidence == 0.71


def test_serp_signal_source_uses_serp_and_gemini_synthesis() -> None:
    gemini = _StubGeminiClient(
        search_response="",
        complete_response="WINNER: Draw\nCONFIDENCE: 55%\nREASONING: Balanced matchup.",
    )
    source = SerpSignalSource(cast(Any, _StubSerpClient()), cast(Any, gemini))
    result = asyncio.run(source.predict(_match()))

    assert result.error is None
    assert result.predicted_winner == "Draw"
    assert result.confidence == 0.55


def test_market_lookup_result_importable() -> None:
    from src.iching.weighted_agents.models import MarketLookupResult

    result = MarketLookupResult(
        market_id="abc123",
        market_question="Chiefs vs Ravens?",
        market_type="binary",
        home_odds=0.72,
        away_odds=0.28,
        odds_filter="PASS",
        warning=None,
    )
    assert result.odds_filter == "PASS"

