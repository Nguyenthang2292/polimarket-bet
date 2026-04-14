from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal, cast
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.enrichment.data_gatherer import GatheredData
from src.enrichment.enrichment_service import EnrichmentService
from src.enrichment.exceptions import ExtractionFailedError
from src.enrichment.pytrends_adapter import TrendContext
from src.enrichment.serp_client import SerpResult
from src.enrichment.signal_extractor import ExtractedSignal
from src.events.schemas import MarketCandidateEvent


def make_event() -> MarketCandidateEvent:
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
        implied_prob_yes=0.65,
    )


def make_gathered_data(
    source_used: Literal["serp", "grok", "gemini_search", "pytrends_only"] = "serp",
) -> GatheredData:
    return GatheredData(
        serp_results=[
            SerpResult(
                title="Headline",
                snippet="Snippet",
                source="ESPN",
                link="https://example.com/news",
                published_date="2026-04-01",
            )
        ]
        if source_used == "serp"
        else [],
        narrative="Fallback narrative" if source_used in {"grok", "gemini_search"} else None,
        trend_context=TrendContext(
            keywords=["soccer"],
            summary="Google Trends (last 3 months): soccer - peak 90 at 2026-03-20, current 61",
            is_empty=False,
        ),
        source_used=source_used,
    )


class FakeEventBus:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    def publish(self, event_type: str, payload: dict[str, Any] | None = None) -> None:
        self.events.append((event_type, payload or {}))


class _FakeExtractor:
    async def extract(self, gathered_data: GatheredData, event: MarketCandidateEvent) -> ExtractedSignal:
        assert gathered_data.source_used == "gemini_search"
        assert event.market_id == "mkt-001"
        return ExtractedSignal(
            agreement_ratio=0.61,
            confidence_score=0.74,
            predicted_yes_probability=0.69,
            source_quality=0.58,
        )


@pytest.mark.asyncio
async def test_process_success_persists_and_publishes() -> None:
    data_gatherer = MagicMock()
    data_gatherer.gather = AsyncMock(return_value=make_gathered_data("serp"))

    extractor = MagicMock()
    extractor.extract = AsyncMock(
        return_value=ExtractedSignal(
            agreement_ratio=0.61,
            confidence_score=0.74,
            predicted_yes_probability=0.69,
            source_quality=0.58,
        ),
    )

    publisher = MagicMock()
    table = MagicMock()

    service = EnrichmentService(
        data_gatherer=data_gatherer,
        extractor=extractor,
        publisher=publisher,
        table=table,
    )
    result = await service.process(make_event())

    assert result.enrichment_status == "success"
    assert result.enrichment_source == "serp"
    assert result.agreement_ratio == pytest.approx(0.61)
    assert result.predicted_yes_probability == pytest.approx(0.69)
    assert result.raw_analysis is None

    table.put_item.assert_called_once()
    item = table.put_item.call_args.kwargs["Item"]
    assert item["pk"] == "MARKET#mkt-001"
    assert item["enrichment_status"] == "success"
    assert item["enrichment_source"] == "serp"

    publisher.publish.assert_called_once_with(result)


@pytest.mark.asyncio
async def test_process_sets_error_status_when_extraction_fails() -> None:
    data_gatherer = MagicMock()
    data_gatherer.gather = AsyncMock(return_value=make_gathered_data("grok"))

    extractor = MagicMock()
    extractor.extract = AsyncMock(side_effect=ExtractionFailedError("cannot parse"))

    publisher = MagicMock()
    service = EnrichmentService(
        data_gatherer=data_gatherer,
        extractor=extractor,
        publisher=publisher,
        table=None,
    )
    result = await service.process(make_event())

    assert result.enrichment_status == "error"
    assert result.enrichment_source == "grok"
    assert result.confidence_score is None
    assert result.raw_analysis == "Fallback narrative"
    publisher.publish.assert_called_once_with(result)


@pytest.mark.asyncio
async def test_process_publishes_data_gatherer_and_gemini_api_status_events() -> None:
    data_gatherer = MagicMock()
    data_gatherer.gather = AsyncMock(return_value=make_gathered_data("serp"))

    gemini_client = MagicMock()
    gemini_client.complete = AsyncMock(
        side_effect=[
            "Narrative analysis",
            '{"agreement_ratio": 0.72, "confidence_score": 0.71, "predicted_yes_probability": 0.67, "source_quality": 0.69}',
        ]
    )
    from src.enrichment.signal_extractor import SignalExtractor

    extractor = SignalExtractor(gemini_client=gemini_client)
    publisher = MagicMock()
    bus = FakeEventBus()

    service = EnrichmentService(
        data_gatherer=data_gatherer,
        extractor=extractor,
        publisher=publisher,
        table=None,
        event_bus=bus,
    )
    result = await service.process(make_event())

    assert result.enrichment_status == "success"
    api_events = [payload for event_type, payload in bus.events if event_type == "PAPER_API_STATUS"]
    assert any(event["api"] == "data_gatherer" and event["status"] == "RUNNING" for event in api_events)
    assert any(event["api"] == "data_gatherer" and event["status"] == "OK" for event in api_events)
    assert any(event["api"] == "gemini" and event["status"] == "RUNNING" for event in api_events)
    assert any(event["api"] == "gemini" and event["status"] == "OK" for event in api_events)


@pytest.mark.asyncio
async def test_process_publishes_gemini_status_for_search_grounding_fallback() -> None:
    gemini_client = MagicMock()
    gemini_client.complete_with_search = AsyncMock(return_value="Grounded narrative")

    class _GathererWithGeminiSearch:
        def __init__(self) -> None:
            self.gemini_client = gemini_client

        async def gather(self, _event: MarketCandidateEvent) -> GatheredData:
            await self.gemini_client.complete_with_search("search prompt")
            return make_gathered_data("gemini_search")

    bus = FakeEventBus()
    service = EnrichmentService(
        data_gatherer=cast(Any, _GathererWithGeminiSearch()),
        extractor=cast(Any, _FakeExtractor()),
        publisher=MagicMock(),
        table=None,
        event_bus=bus,
    )

    result = await service.process(make_event())

    assert result.enrichment_status == "success"
    assert result.enrichment_source == "gemini_search"
    api_events = [payload for event_type, payload in bus.events if event_type == "PAPER_API_STATUS"]
    assert any(event["api"] == "gemini" and event["status"] == "RUNNING" for event in api_events)
    assert any(event["api"] == "gemini" and event["status"] == "OK" for event in api_events)


@pytest.mark.asyncio
async def test_process_pytrends_only_path() -> None:
    """Khi tất cả sources khác fail, pipeline vẫn hoạt động với pytrends_only.

    raw_payload_ref phải chứa trend summary; raw_analysis phải None vì không có narrative.
    """
    trend_summary = "Google Trends (last 3 months): soccer - peak 80 at 2026-03-15, current 55"
    data_gatherer = MagicMock()
    data_gatherer.gather = AsyncMock(
        return_value=GatheredData(
            serp_results=[],
            narrative=None,
            trend_context=TrendContext(
                keywords=["soccer"],
                summary=trend_summary,
                is_empty=False,
            ),
            source_used="pytrends_only",
        )
    )
    extractor = MagicMock()
    extractor.extract = AsyncMock(
        return_value=ExtractedSignal(
            agreement_ratio=0.50,
            confidence_score=0.30,
            predicted_yes_probability=0.55,
            source_quality=0.25,
        ),
    )
    publisher = MagicMock()
    service = EnrichmentService(
        data_gatherer=data_gatherer,
        extractor=extractor,
        publisher=publisher,
        table=None,
    )
    result = await service.process(make_event())

    assert result.enrichment_status == "success"
    assert result.enrichment_source == "pytrends_only"
    assert result.raw_analysis is None
    assert result.raw_payload_ref == trend_summary
    assert result.agreement_ratio == pytest.approx(0.50)
    publisher.publish.assert_called_once_with(result)
