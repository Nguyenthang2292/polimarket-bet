from __future__ import annotations

from datetime import datetime, timezone

import pytest

from src.events.schemas import MarketCandidateEvent
from src.sentiment.comprehend_client import AggregatedSentiment
from src.sentiment.sentiment_data_gatherer import SentimentGatheredData
from src.sentiment.sentiment_enrichment_service import SentimentEnrichmentService
from src.sentiment.sentiment_signal_extractor import SentimentSignalResult


# ---------------------------------------------------------------------------
# Stub helpers
# ---------------------------------------------------------------------------

def _make_candidate(*, market_id: str = "mkt-1", implied_prob_yes: float = 0.45) -> MarketCandidateEvent:
    return MarketCandidateEvent(
        market_id=market_id,
        condition_id="cond-1",
        token_yes="yes-token",
        token_no="no-token",
        sport="soccer",
        market_question="Will Team A win?",
        spread=0.02,
        liquidity=50_000.0,
        volume=100_000.0,
        resolve_time=datetime(2026, 5, 10, tzinfo=timezone.utc),
        implied_prob_yes=implied_prob_yes,
    )


class _OkGatherer:
    """Returns 5 texts, Twitter + Reddit + RSS all present."""

    async def astart(self) -> None: ...
    async def aclose(self) -> None: ...

    async def gather(self, market_question: str, search_keywords: list[str]) -> SentimentGatheredData:
        return SentimentGatheredData(
            raw_texts=["tweet1", "reddit1", "rss1", "tweet2", "reddit2"],
            source_counts={"twitter": 2, "reddit": 2, "rss": 1},
            degraded=False,
            fallback_used=False,
        )


class _FallbackGatherer:
    """Twitter down — Reddit + RSS only."""

    async def astart(self) -> None: ...
    async def aclose(self) -> None: ...

    async def gather(self, market_question: str, search_keywords: list[str]) -> SentimentGatheredData:
        return SentimentGatheredData(
            raw_texts=["reddit1", "rss1", "reddit2"],
            source_counts={"twitter": 0, "reddit": 2, "rss": 1},
            degraded=True,
            fallback_used=True,
        )


class _EmptyGatherer:
    """All sources returned nothing."""

    async def astart(self) -> None: ...
    async def aclose(self) -> None: ...

    async def gather(self, market_question: str, search_keywords: list[str]) -> SentimentGatheredData:
        return SentimentGatheredData(
            raw_texts=[],
            source_counts={"twitter": 0, "reddit": 0, "rss": 0},
            degraded=True,
            fallback_used=False,
        )


class _OkExtractor:
    async def extract(self, market_question, implied_prob_yes, raw_texts) -> SentimentSignalResult:
        return SentimentSignalResult(
            predicted_yes_probability=0.62,
            confidence_score=0.75,
            bullish_ratio=0.70,
            source_count=len(raw_texts),
            enrichment_status="success",
            fallback_used=False,
        )


class _FailedExtractor:
    """Simulates Gemini timeout → no probability computed."""

    async def extract(self, market_question, implied_prob_yes, raw_texts) -> SentimentSignalResult:
        return SentimentSignalResult(
            predicted_yes_probability=None,
            confidence_score=None,
            bullish_ratio=0.40,
            source_count=len(raw_texts),
            enrichment_status="failed",
            fallback_used=True,
        )


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestSentimentEnrichmentServiceSuccess:
    @pytest.mark.asyncio
    async def test_success_path_maps_all_fields(self):
        svc = SentimentEnrichmentService(
            data_gatherer=_OkGatherer(),  # type: ignore[arg-type]
            extractor=_OkExtractor(),  # type: ignore[arg-type]
        )
        event = _make_candidate()
        result = await svc.enrich_only(event)

        assert result.enrichment_status == "success"
        assert result.enrichment_source == "sentiment"
        assert result.predicted_yes_probability == pytest.approx(0.62)
        assert result.confidence_score == pytest.approx(0.75)
        assert result.agreement_ratio == pytest.approx(0.70)
        # source_quality = min(5 / 20, 1.0)
        assert result.source_quality == pytest.approx(0.25)

    @pytest.mark.asyncio
    async def test_success_result_is_cached(self):
        call_count = 0

        class _CountingGatherer(_OkGatherer):
            async def gather(self, *args, **kwargs) -> SentimentGatheredData:
                nonlocal call_count
                call_count += 1
                return await super().gather(*args, **kwargs)

        svc = SentimentEnrichmentService(
            data_gatherer=_CountingGatherer(),  # type: ignore[arg-type]
            extractor=_OkExtractor(),  # type: ignore[arg-type]
            signal_cache_ttl_sec=300.0,
        )
        event = _make_candidate()
        await svc.enrich_only(event)
        await svc.enrich_only(event)

        assert call_count == 1  # second call served from cache


class TestSentimentEnrichmentServiceDegraded:
    @pytest.mark.asyncio
    async def test_fallback_used_with_data_yields_degraded_status(self):
        """Twitter down but Reddit+RSS returned texts → extractor fails → 'degraded', not 'failed'."""
        svc = SentimentEnrichmentService(
            data_gatherer=_FallbackGatherer(),  # type: ignore[arg-type]
            extractor=_FailedExtractor(),  # type: ignore[arg-type]
        )
        result = await svc.enrich_only(_make_candidate())

        assert result.enrichment_status == "degraded"
        assert result.predicted_yes_probability is None
        assert result.fallback_used is True
        assert "twitter" in result.missing_sources

    @pytest.mark.asyncio
    async def test_no_texts_yields_failed_status(self):
        """0 texts from all sources → 'failed', not 'degraded'."""
        svc = SentimentEnrichmentService(
            data_gatherer=_EmptyGatherer(),  # type: ignore[arg-type]
            extractor=_FailedExtractor(),  # type: ignore[arg-type]
        )
        result = await svc.enrich_only(_make_candidate())

        assert result.enrichment_status == "failed"
        assert result.predicted_yes_probability is None


class TestSentimentEnrichmentServiceErrorHandling:
    @pytest.mark.asyncio
    async def test_gatherer_exception_returns_failed_event(self):
        class _BrokenGatherer(_OkGatherer):
            async def gather(self, *args, **kwargs):
                raise RuntimeError("network timeout")

        svc = SentimentEnrichmentService(
            data_gatherer=_BrokenGatherer(),  # type: ignore[arg-type]
            extractor=_OkExtractor(),  # type: ignore[arg-type]
        )
        result = await svc.enrich_only(_make_candidate())

        assert result.enrichment_status == "failed"
        assert result.enrichment_source == "sentiment"
        assert result.predicted_yes_probability is None

    @pytest.mark.asyncio
    async def test_failed_result_not_cached(self):
        call_count = 0

        class _CountingGatherer(_EmptyGatherer):
            async def gather(self, *args, **kwargs) -> SentimentGatheredData:
                nonlocal call_count
                call_count += 1
                return await super().gather(*args, **kwargs)

        svc = SentimentEnrichmentService(
            data_gatherer=_CountingGatherer(),  # type: ignore[arg-type]
            extractor=_FailedExtractor(),  # type: ignore[arg-type]
            signal_cache_ttl_sec=300.0,
        )
        event = _make_candidate()
        await svc.enrich_only(event)
        await svc.enrich_only(event)

        assert call_count == 2  # failed results should NOT be cached


class TestKeywordExtraction:
    def test_extracts_proper_nouns(self):
        result = SentimentEnrichmentService._extract_keywords(
            "Will Manchester United win the Premier League?"
        )
        # Regex captures consecutive capitalized tokens — "Will Manchester United" and
        # "Premier League" are both valid matches depending on sentence position.
        joined = " ".join(result)
        assert "Manchester United" in joined
        assert "Premier League" in joined

    def test_deduplicates_keywords(self):
        result = SentimentEnrichmentService._extract_keywords("Manchester United vs Manchester City")
        assert len(result) == len(set(result))
