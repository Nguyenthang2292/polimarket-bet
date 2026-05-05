from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.enrichment.data_gatherer import DataGatherer
from src.enrichment.exceptions import DataGatheringError, GrokAPIError, GrokRateLimitError, SerpAPIQuotaError
from src.enrichment.provider_circuit import ProviderCircuitBreaker
from src.enrichment.pytrends_adapter import TrendContext
from src.enrichment.serp_client import SerpResult
from src.events.schemas import MarketCandidateEvent


def make_event(
    *,
    market_question: str | None = None,
    market_title: str | None = None,
    event_title: str | None = None,
) -> MarketCandidateEvent:
    return MarketCandidateEvent(
        market_id="mkt-001",
        condition_id="cond-001",
        token_yes="0xYES",
        token_no="0xNO",
        sport="soccer",
        spread=0.02,
        liquidity=1000.0,
        volume=500.0,
        resolve_time=datetime(2026, 4, 1, tzinfo=timezone.utc),
        implied_prob_yes=0.63,
        market_question=market_question,
        market_title=market_title,
        event_title=event_title,
    )


def make_trend_context(is_empty: bool) -> TrendContext:
    summary = "No trend data available." if is_empty else "Google Trends (last 3 months): soccer - peak 88 at 2026-03-20, current 60"
    return TrendContext(keywords=["soccer"], summary=summary, is_empty=is_empty)


@pytest.mark.asyncio
async def test_gather_happy_path_serp_success() -> None:
    serp_client = MagicMock()
    serp_client.search_news = AsyncMock(
        return_value=[
            SerpResult(
                title="Soccer headline",
                snippet="Latest soccer injury update.",
                source="ESPN",
                link="https://example.com/news",
                published_date="2026-04-01",
            ),
            SerpResult(
                title="Soccer transfer update",
                snippet="Soccer team confirms lineup changes.",
                source="Sky Sports",
                link="https://example.com/news-2",
                published_date="2026-04-01",
            ),
            SerpResult(
                title="Soccer coach interview",
                snippet="Pre-match soccer comments and player status.",
                source="BBC",
                link="https://example.com/news-3",
                published_date="2026-04-01",
            ),
        ]
    )
    grok_client = MagicMock()
    pytrends_adapter = MagicMock()
    pytrends_adapter.get_trend_context = AsyncMock(return_value=make_trend_context(is_empty=False))

    gatherer = DataGatherer(
        serp_client=serp_client,
        grok_client=grok_client,
        pytrends_adapter=pytrends_adapter,
        serp_min_results_for_primary=0,
        serp_min_relevance_for_primary=0.0,
    )
    gathered = await gatherer.gather(make_event())

    assert gathered.source_used == "serp"
    assert len(gathered.serp_results) == 3
    assert gathered.narrative is None
    grok_client.get_latest_model.assert_not_called()


@pytest.mark.asyncio
async def test_gather_prefers_gemini_search_before_serp_and_grok() -> None:
    serp_client = MagicMock()
    serp_client.search_news = AsyncMock(
        return_value=[
            SerpResult(
                title="Soccer headline",
                snippet="Latest soccer injury update.",
                source="ESPN",
                link="https://example.com/news",
                published_date="2026-04-01",
            ),
        ]
    )
    grok_client = MagicMock()
    grok_client.get_latest_model = AsyncMock(return_value="grok-4")
    grok_client.chat_complete_with_tools = AsyncMock(return_value="Grok fallback narrative")
    gemini_client = MagicMock()
    gemini_client.complete_with_search = AsyncMock(return_value="Gemini grounded narrative")
    pytrends_adapter = MagicMock()
    pytrends_adapter.get_trend_context = AsyncMock(return_value=make_trend_context(is_empty=False))

    gatherer = DataGatherer(
        serp_client=serp_client,
        grok_client=grok_client,
        pytrends_adapter=pytrends_adapter,
        gemini_client=gemini_client,
        serp_min_results_for_primary=0,
        serp_min_relevance_for_primary=0.0,
    )
    gathered = await gatherer.gather(make_event())

    assert gathered.source_used == "gemini_search"
    assert gathered.narrative == "Gemini grounded narrative"
    assert gathered.serp_results == []
    gemini_client.complete_with_search.assert_awaited_once()
    serp_client.search_news.assert_not_awaited()
    grok_client.get_latest_model.assert_not_called()


@pytest.mark.asyncio
async def test_gather_gemini_search_timeout_falls_back_to_serp() -> None:
    serp_client = MagicMock()
    serp_client.search_news = AsyncMock(
        return_value=[
            SerpResult(
                title="Soccer headline",
                snippet="Latest soccer injury update.",
                source="ESPN",
                link="https://example.com/news",
                published_date="2026-04-01",
            ),
            SerpResult(
                title="Soccer transfer update",
                snippet="Soccer team confirms lineup changes.",
                source="Sky Sports",
                link="https://example.com/news-2",
                published_date="2026-04-01",
            ),
            SerpResult(
                title="Soccer coach interview",
                snippet="Pre-match soccer comments and player status.",
                source="BBC",
                link="https://example.com/news-3",
                published_date="2026-04-01",
            ),
        ]
    )
    grok_client = MagicMock()
    gemini_client = MagicMock()

    async def hang(_prompt: str) -> str:
        await asyncio.sleep(10)
        return "late"

    gemini_client.complete_with_search = AsyncMock(side_effect=hang)
    pytrends_adapter = MagicMock()
    pytrends_adapter.get_trend_context = AsyncMock(return_value=make_trend_context(is_empty=False))

    gatherer = DataGatherer(
        serp_client=serp_client,
        grok_client=grok_client,
        pytrends_adapter=pytrends_adapter,
        gemini_client=gemini_client,
        gemini_search_timeout_sec=0.01,
        serp_min_results_for_primary=0,
        serp_min_relevance_for_primary=0.0,
    )

    with patch("src.enrichment.data_gatherer.logger.warning") as warning_mock:
        gathered = await gatherer.gather(make_event())

    assert gathered.source_used == "serp"
    assert len(gathered.serp_results) == 3
    assert warning_mock.call_args_list[0].args[0] == "enrichment.gemini_search_timeout"


@pytest.mark.asyncio
async def test_gather_gemini_search_timeout_fail_fast_blocks_serp_fallback() -> None:
    serp_client = MagicMock()
    serp_client.search_news = AsyncMock(return_value=[])
    grok_client = MagicMock()
    gemini_client = MagicMock()

    async def hang(_prompt: str) -> str:
        await asyncio.sleep(10)
        return "late"

    gemini_client.complete_with_search = AsyncMock(side_effect=hang)
    pytrends_adapter = MagicMock()
    pytrends_adapter.get_trend_context = AsyncMock(return_value=make_trend_context(is_empty=False))

    gatherer = DataGatherer(
        serp_client=serp_client,
        grok_client=grok_client,
        pytrends_adapter=pytrends_adapter,
        gemini_client=gemini_client,
        gemini_search_timeout_sec=0.01,
        gemini_search_fail_fast=True,
        serp_min_results_for_primary=0,
        serp_min_relevance_for_primary=0.0,
    )

    with patch("src.enrichment.data_gatherer.logger.error") as error_mock:
        with pytest.raises(DataGatheringError, match="Gemini web client failed"):
            await gatherer.gather(make_event())

    serp_client.search_news.assert_not_awaited()
    assert error_mock.call_args.args[0] == "enrichment.web_client_action_required"


@pytest.mark.asyncio
async def test_gather_serp_low_result_count_falls_back_to_grok() -> None:
    serp_client = MagicMock()
    serp_client.search_news = AsyncMock(
        return_value=[
            SerpResult(
                title="Single weak item",
                snippet="Limited coverage",
                source="Unknown",
                link="https://example.com/only",
                published_date="2026-04-01",
            )
        ]
    )
    grok_client = MagicMock()
    grok_client.get_latest_model = AsyncMock(return_value="grok-4")
    grok_client.chat_complete_with_tools = AsyncMock(return_value="Fallback narrative")
    pytrends_adapter = MagicMock()
    pytrends_adapter.get_trend_context = AsyncMock(return_value=make_trend_context(is_empty=False))

    gatherer = DataGatherer(
        serp_client=serp_client,
        grok_client=grok_client,
        pytrends_adapter=pytrends_adapter,
        serp_min_results_for_primary=2,
    )
    gathered = await gatherer.gather(make_event())

    assert gathered.source_used == "grok"
    assert gathered.narrative == "Fallback narrative"
    assert gathered.serp_results == []


@pytest.mark.asyncio
async def test_gather_serp_quota_then_grok_success() -> None:
    serp_client = MagicMock()
    serp_client.search_news = AsyncMock(side_effect=SerpAPIQuotaError("quota"))
    grok_client = MagicMock()
    grok_client.get_latest_model = AsyncMock(return_value="grok-4")
    grok_client.chat_complete_with_tools = AsyncMock(return_value="Fallback narrative")
    pytrends_adapter = MagicMock()
    pytrends_adapter.get_trend_context = AsyncMock(return_value=make_trend_context(is_empty=False))

    gatherer = DataGatherer(
        serp_client=serp_client,
        grok_client=grok_client,
        pytrends_adapter=pytrends_adapter,
        serp_min_results_for_primary=0,
        serp_min_relevance_for_primary=0.0,
    )
    gathered = await gatherer.gather(make_event())

    assert gathered.source_used == "grok"
    assert gathered.narrative == "Fallback narrative"
    assert gathered.serp_results == []


@pytest.mark.asyncio
async def test_gather_serp_quota_and_grok_failure_falls_back_to_pytrends_only() -> None:
    serp_client = MagicMock()
    serp_client.search_news = AsyncMock(side_effect=SerpAPIQuotaError("quota"))
    grok_client = MagicMock()
    grok_client.get_latest_model = AsyncMock(return_value="grok-4")
    grok_client.chat_complete_with_tools = AsyncMock(side_effect=GrokAPIError("grok failed"))
    pytrends_adapter = MagicMock()
    pytrends_adapter.get_trend_context = AsyncMock(return_value=make_trend_context(is_empty=False))

    gatherer = DataGatherer(
        serp_client=serp_client,
        grok_client=grok_client,
        pytrends_adapter=pytrends_adapter,
        serp_min_results_for_primary=0,
        serp_min_relevance_for_primary=0.0,
    )
    gathered = await gatherer.gather(make_event())

    assert gathered.source_used == "pytrends_only"
    assert gathered.narrative is None
    assert gathered.serp_results == []


@pytest.mark.asyncio
async def test_gather_grok_quota_failure_logs_operator_error_before_pytrends_fallback() -> None:
    serp_client = MagicMock()
    serp_client.search_news = AsyncMock(side_effect=SerpAPIQuotaError("quota"))
    grok_client = MagicMock()
    grok_client.get_latest_model = AsyncMock(side_effect=GrokRateLimitError("insufficient credits"))
    pytrends_adapter = MagicMock()
    pytrends_adapter.get_trend_context = AsyncMock(return_value=make_trend_context(is_empty=False))

    gatherer = DataGatherer(
        serp_client=serp_client,
        grok_client=grok_client,
        pytrends_adapter=pytrends_adapter,
        provider_circuit=ProviderCircuitBreaker(operator_ttl_sec=3600.0, transient_ttl_sec=120.0),
        serp_min_results_for_primary=0,
        serp_min_relevance_for_primary=0.0,
    )

    with patch("src.enrichment.data_gatherer.logger.error") as error_mock:
        gathered = await gatherer.gather(make_event())

    assert gathered.source_used == "pytrends_only"
    error_mock.assert_called_once()
    assert error_mock.call_args.args[0] == "provider_circuit.opened"


@pytest.mark.asyncio
async def test_grok_fallback_skips_when_circuit_open() -> None:
    serp_client = MagicMock()
    serp_client.search_news = AsyncMock(side_effect=SerpAPIQuotaError("quota"))
    grok_client = MagicMock()
    grok_client.get_latest_model = AsyncMock(return_value="grok-4")
    pytrends_adapter = MagicMock()
    pytrends_adapter.get_trend_context = AsyncMock(return_value=make_trend_context(is_empty=False))
    provider_circuit = ProviderCircuitBreaker(operator_ttl_sec=3600.0)
    provider_circuit.open("grok", kind="operator", reason="quota")

    gatherer = DataGatherer(
        serp_client=serp_client,
        grok_client=grok_client,
        pytrends_adapter=pytrends_adapter,
        provider_circuit=provider_circuit,
        serp_min_results_for_primary=0,
        serp_min_relevance_for_primary=0.0,
    )
    gathered = await gatherer.gather(make_event())

    assert gathered.source_used == "pytrends_only"
    grok_client.get_latest_model.assert_not_called()


@pytest.mark.asyncio
async def test_gather_when_gemini_fails_then_serp_quota_and_grok_failure_falls_back_to_pytrends() -> None:
    serp_client = MagicMock()
    serp_client.search_news = AsyncMock(side_effect=SerpAPIQuotaError("quota"))
    grok_client = MagicMock()
    grok_client.get_latest_model = AsyncMock(return_value="grok-4")
    grok_client.chat_complete_with_tools = AsyncMock(side_effect=GrokAPIError("grok failed"))
    gemini_client = MagicMock()
    gemini_client.complete_with_search = AsyncMock(side_effect=RuntimeError("gemini failed"))
    pytrends_adapter = MagicMock()
    pytrends_adapter.get_trend_context = AsyncMock(return_value=make_trend_context(is_empty=False))

    gatherer = DataGatherer(
        serp_client=serp_client,
        grok_client=grok_client,
        pytrends_adapter=pytrends_adapter,
        gemini_client=gemini_client,
        serp_min_results_for_primary=0,
        serp_min_relevance_for_primary=0.0,
    )
    gathered = await gatherer.gather(make_event())

    assert gathered.source_used == "pytrends_only"
    assert gathered.narrative is None
    assert gathered.serp_results == []
    gemini_client.complete_with_search.assert_awaited_once()


@pytest.mark.asyncio
async def test_gather_raises_when_all_sources_fail() -> None:
    serp_client = MagicMock()
    serp_client.search_news = AsyncMock(side_effect=SerpAPIQuotaError("quota"))
    grok_client = MagicMock()
    grok_client.get_latest_model = AsyncMock(return_value="grok-4")
    grok_client.chat_complete_with_tools = AsyncMock(side_effect=GrokAPIError("grok failed"))
    pytrends_adapter = MagicMock()
    pytrends_adapter.get_trend_context = AsyncMock(return_value=make_trend_context(is_empty=True))

    gatherer = DataGatherer(
        serp_client=serp_client,
        grok_client=grok_client,
        pytrends_adapter=pytrends_adapter,
    )

    with pytest.raises(DataGatheringError):
        await gatherer.gather(make_event())


@pytest.mark.asyncio
async def test_gather_runs_pytrends_in_parallel_with_serp() -> None:
    started = asyncio.Event()
    release = asyncio.Event()

    async def pytrends_side_effect(*_args, **_kwargs) -> TrendContext:
        started.set()
        await release.wait()
        return make_trend_context(is_empty=False)

    async def serp_side_effect(*_args, **_kwargs) -> list[SerpResult]:
        await asyncio.wait_for(started.wait(), timeout=0.5)
        release.set()
        return []

    serp_client = MagicMock()
    serp_client.search_news = AsyncMock(side_effect=serp_side_effect)
    grok_client = MagicMock()
    pytrends_adapter = MagicMock()
    pytrends_adapter.get_trend_context = AsyncMock(side_effect=pytrends_side_effect)

    gatherer = DataGatherer(
        serp_client=serp_client,
        grok_client=grok_client,
        pytrends_adapter=pytrends_adapter,
        serp_min_results_for_primary=0,
        serp_min_relevance_for_primary=0.0,
    )
    gathered = await gatherer.gather(make_event())

    assert gathered.source_used == "serp"
    assert pytrends_adapter.get_trend_context.await_count == 1
    assert serp_client.search_news.await_count == 1


# ---------------------------------------------------------------------------
# _build_search_query / _build_keywords
# ---------------------------------------------------------------------------


def test_build_search_query_no_exact_phrase_quotes() -> None:
    """SerpAPI query must never contain quoted phrases — exact-phrase matching
    kills recall because market questions use betting language not found in news."""
    event = make_event(
        event_title="Napoli vs Juventus Serie A 2025",
        market_question="Will Napoli win against Juventus?",
    )
    query = DataGatherer._build_search_query(event)
    assert '"' not in query


def test_build_search_query_uses_event_title_before_market_question() -> None:
    """event_title (team names / competition) should lead the query so SerpAPI
    finds real news articles, not betting-language phrases."""
    event = make_event(
        event_title="Napoli vs Juventus",
        market_question="Will Napoli win the Serie A title this season?",
    )
    query = DataGatherer._build_search_query(event)
    assert "Napoli vs Juventus" in query
    # event_title must come before market_question in the query string
    assert query.index("Napoli vs Juventus") < query.index("Will Napoli")


def test_build_search_query_falls_back_to_sport_when_no_terms() -> None:
    event = make_event()  # only sport="soccer" set
    query = DataGatherer._build_search_query(event)
    assert "soccer" in query
    assert '"' not in query


def test_build_keywords_uses_event_title_as_first_keyword() -> None:
    """pytrends keywords should start with team/event names for better
    trend relevance, not with betting-language from market_question."""
    event = make_event(
        event_title="Napoli vs Juventus",
        market_question="Will Napoli win the Serie A title?",
    )
    keywords = DataGatherer._build_keywords(event)
    assert keywords[0] == "Napoli vs Juventus"


def test_build_keywords_excludes_market_question_when_enough_terms() -> None:
    """With event_title + market_title + sport, market_question should not
    appear in the first 3 keywords."""
    event = make_event(
        event_title="Napoli vs Juventus",
        market_title="Napoli Serie A Championship",
        market_question="Will Napoli win the Serie A title this season?",
    )
    keywords = DataGatherer._build_keywords(event)
    first_three = keywords[:3]
    assert not any("Will" in kw for kw in first_three)
