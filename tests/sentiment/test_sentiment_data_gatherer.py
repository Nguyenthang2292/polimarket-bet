from __future__ import annotations

import pytest

from src.sentiment.sentiment_data_gatherer import SentimentDataGatherer


# ---------------------------------------------------------------------------
# Minimal protocol stubs
# ---------------------------------------------------------------------------

class _OkTwitter:
    async def astart(self) -> None: ...
    async def aclose(self) -> None: ...
    async def search_tweets(self, query: str, max_results: int = 20) -> list[str]:
        return [f"tweet about {query}"] * min(max_results, 3)


class _OkReddit:
    async def astart(self) -> None: ...
    async def aclose(self) -> None: ...
    async def search_posts(self, query: str, max_results: int = 20) -> list[str]:
        return [f"reddit post about {query}"] * min(max_results, 5)


class _OkRSS:
    async def astart(self) -> None: ...
    async def aclose(self) -> None: ...
    async def search_items(self, query: str, max_results: int = 15) -> list[str]:
        return [f"rss item about {query}"] * min(max_results, 4)


class _FailingTwitter(_OkTwitter):
    async def search_tweets(self, query: str, max_results: int = 20) -> list[str]:
        raise RuntimeError("twitter session expired")


class _EmptyReddit(_OkReddit):
    async def search_posts(self, query: str, max_results: int = 20) -> list[str]:
        return []


# ---------------------------------------------------------------------------
# Tests: keyword extraction (_build_query)
# ---------------------------------------------------------------------------

class TestBuildQuery:
    def _gatherer(self) -> SentimentDataGatherer:
        return SentimentDataGatherer(
            twitter_client=None,
            reddit_client=_OkReddit(),  # type: ignore[arg-type]
            rss_client=_OkRSS(),  # type: ignore[arg-type]
        )

    def test_uses_keywords_when_provided(self):
        g = self._gatherer()
        query = g._build_query("Will Man United win?", ["Man United", "Premier League"])
        assert "Man United" in query
        assert "Premier League" in query

    def test_extracts_proper_nouns_from_question(self):
        g = self._gatherer()
        query = g._build_query("Will Manchester United win the Premier League?", [])
        assert "Manchester United" in query or "Premier" in query

    def test_falls_back_to_token_split_when_no_proper_nouns(self):
        g = self._gatherer()
        query = g._build_query("will team win game tonight", [])
        # Should return something non-empty
        assert query.strip()

    def test_empty_question_returns_sports_fallback(self):
        g = self._gatherer()
        query = g._build_query("", [])
        assert query == "sports"


# ---------------------------------------------------------------------------
# Tests: gather() data flow
# ---------------------------------------------------------------------------

class TestGather:
    @pytest.mark.asyncio
    async def test_all_sources_contribute(self):
        gatherer = SentimentDataGatherer(
            twitter_client=_OkTwitter(),  # type: ignore[arg-type]
            reddit_client=_OkReddit(),  # type: ignore[arg-type]
            rss_client=_OkRSS(),  # type: ignore[arg-type]
        )
        data = await gatherer.gather("Will Team A win?", ["Team A"])

        assert data.source_counts["twitter"] > 0
        assert data.source_counts["reddit"] > 0
        assert data.source_counts["rss"] > 0
        assert len(data.raw_texts) > 0
        assert not data.fallback_used

    @pytest.mark.asyncio
    async def test_twitter_failure_sets_fallback_used(self):
        gatherer = SentimentDataGatherer(
            twitter_client=_FailingTwitter(),  # type: ignore[arg-type]
            reddit_client=_OkReddit(),  # type: ignore[arg-type]
            rss_client=_OkRSS(),  # type: ignore[arg-type]
        )
        data = await gatherer.gather("Will Team A win?", ["Team A"])

        assert data.source_counts.get("twitter", 0) == 0
        assert data.fallback_used is True
        # Reddit + RSS still populated
        assert data.source_counts["reddit"] > 0
        assert data.source_counts["rss"] > 0

    @pytest.mark.asyncio
    async def test_no_twitter_client_treated_as_degraded(self):
        """twitter_client=None → no twitter entry in source_counts, fallback_used=True."""
        gatherer = SentimentDataGatherer(
            twitter_client=None,
            reddit_client=_OkReddit(),  # type: ignore[arg-type]
            rss_client=_OkRSS(),  # type: ignore[arg-type]
        )
        data = await gatherer.gather("Will Team A win?", ["Team A"])

        assert "twitter" not in data.source_counts
        assert data.fallback_used is True

    @pytest.mark.asyncio
    async def test_max_texts_total_cap_respected(self):
        gatherer = SentimentDataGatherer(
            twitter_client=_OkTwitter(),  # type: ignore[arg-type]
            reddit_client=_OkReddit(),  # type: ignore[arg-type]
            rss_client=_OkRSS(),  # type: ignore[arg-type]
            max_texts_total=5,
        )
        data = await gatherer.gather("Will Team A win?", ["Team A"])
        assert len(data.raw_texts) <= 5

    @pytest.mark.asyncio
    async def test_deduplication_removes_exact_duplicates(self):
        """All sources return the same text → only 1 unique entry."""

        class _SameTextReddit(_OkReddit):
            async def search_posts(self, query: str, max_results: int = 20) -> list[str]:
                return ["duplicate text"] * 5

        class _SameTextRSS(_OkRSS):
            async def search_items(self, query: str, max_results: int = 15) -> list[str]:
                return ["duplicate text"] * 5

        gatherer = SentimentDataGatherer(
            twitter_client=None,
            reddit_client=_SameTextReddit(),  # type: ignore[arg-type]
            rss_client=_SameTextRSS(),  # type: ignore[arg-type]
        )
        data = await gatherer.gather("anything", [])
        assert data.raw_texts == ["duplicate text"]
