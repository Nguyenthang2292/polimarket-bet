from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any, Literal, cast
from unittest.mock import AsyncMock, MagicMock, call, patch

import pytest

from src.enrichment.data_gatherer import GatheredData
from src.enrichment.dual_signal_extractor import DualSignalExtractor
from src.enrichment.enrichment_service import EnrichmentService
from src.enrichment.exceptions import ExtractionFailedError
from src.enrichment.provider_circuit import ProviderCircuitBreaker
from src.enrichment.provider_mesh.models import DegradeMetadata
from src.enrichment.pytrends_adapter import TrendContext
from src.enrichment.serp_client import SerpResult
from src.enrichment.signal_extractor import ExtractedSignal, SignalExtractor
from src.events.schemas import MarketCandidateEvent


def make_event(market_id: str = "mkt-001") -> MarketCandidateEvent:
    return MarketCandidateEvent(
        market_id=market_id,
        condition_id=f"cond-{market_id}",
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
    *,
    degraded: bool = False,
    fallback_used: bool = False,
    penalty_applied: float = 0.0,
    missing_sources: list[str] | None = None,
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
        degraded=degraded,
        missing_sources=list(missing_sources or []),
        penalty_applied=penalty_applied,
        fallback_used=fallback_used,
    )


class FakeEventBus:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    def publish(self, event_type: str, payload: dict[str, Any] | None = None) -> None:
        self.events.append((event_type, payload or {}))


class _ClientHolder:
    pass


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
async def test_lifecycle_dedupes_shared_client_behind_telemetry_wrappers() -> None:
    shared_client = _ClientHolder()
    shared_client.astart = AsyncMock()
    shared_client.aclose = AsyncMock()

    data_gatherer = _ClientHolder()
    data_gatherer.gemini_client = shared_client
    extractor = _ClientHolder()
    extractor.gemini_client = shared_client

    service = EnrichmentService(
        data_gatherer=data_gatherer,
        extractor=extractor,
        publisher=MagicMock(),
        event_bus=FakeEventBus(),
    )

    await service.astart()
    await service.aclose()

    shared_client.astart.assert_awaited_once()
    shared_client.aclose.assert_awaited_once()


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
async def test_process_with_dual_extractor_is_event_bus_telemetry_compatible() -> None:
    data_gatherer = MagicMock()
    data_gatherer.gather = AsyncMock(return_value=make_gathered_data("serp"))

    gemini_client = MagicMock()
    gemini_client.complete = AsyncMock(
        side_effect=[
            "Narrative analysis",
            '{"agreement_ratio": 0.66, "confidence_score": 0.72, "predicted_yes_probability": 0.64, "source_quality": 0.70}',
        ]
    )
    gemini_extractor = SignalExtractor(gemini_client=gemini_client)

    grok_client = MagicMock()
    grok_client.get_latest_model = AsyncMock(side_effect=RuntimeError("grok unavailable"))

    extractor = DualSignalExtractor(
        gemini_extractor=gemini_extractor,
        grok_client=grok_client,
        grok_extract_timeout_sec=0.05,
    )
    bus = FakeEventBus()

    service = EnrichmentService(
        data_gatherer=data_gatherer,
        extractor=cast(Any, extractor),
        publisher=MagicMock(),
        table=None,
        event_bus=bus,
    )
    result = await service.process(make_event())

    assert result.enrichment_status == "success"
    assert result.enrichment_source == "serp"
    assert result.degraded is True
    assert result.missing_sources == ["grok_operator_circuit"]
    assert result.penalty_applied == pytest.approx(0.08)
    api_events = [payload for event_type, payload in bus.events if event_type == "PAPER_API_STATUS"]
    assert any(event["api"] == "gemini" and event["status"] == "RUNNING" for event in api_events)
    assert any(event["api"] == "gemini" and event["status"] == "OK" for event in api_events)


@pytest.mark.asyncio
async def test_build_enriched_event_applies_extractor_degrade_metadata() -> None:
    data_gatherer = MagicMock()
    data_gatherer.gather = AsyncMock(return_value=make_gathered_data("serp", missing_sources=["serp_cache"]))

    extractor = MagicMock()
    extractor.last_metadata = DegradeMetadata(
        degraded=True,
        missing_sources=("grok_operator_circuit",),
        penalty_applied=0.08,
        fallback_used=True,
    )
    extractor.extract = AsyncMock(return_value=_make_success_signal())

    service = EnrichmentService(
        data_gatherer=data_gatherer,
        extractor=extractor,
        publisher=MagicMock(),
        table=None,
        signal_cache_ttl_sec=0.0,
        enrichment_backoff_ttl_sec=0.0,
    )

    result = await service.enrich_only(make_event("mkt-extractor-meta"))

    assert result.degraded is True
    assert result.fallback_used is True
    assert result.missing_sources == ["serp_cache", "grok_operator_circuit"]
    assert result.penalty_applied == pytest.approx(0.08)
    assert result.confidence_score == pytest.approx(_make_success_signal().confidence_score - 0.08)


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


def _make_success_signal() -> ExtractedSignal:
    return ExtractedSignal(
        agreement_ratio=0.61,
        confidence_score=0.74,
        predicted_yes_probability=0.69,
        source_quality=0.58,
    )


@pytest.mark.asyncio
async def test_enrich_only_cache_hit_skips_gather_and_extract() -> None:
    data_gatherer = MagicMock()
    data_gatherer.gather = AsyncMock(return_value=make_gathered_data("serp"))

    extractor = MagicMock()
    extractor.extract = AsyncMock(return_value=_make_success_signal())

    table = MagicMock()
    service = EnrichmentService(
        data_gatherer=data_gatherer,
        extractor=extractor,
        publisher=MagicMock(),
        table=table,
        signal_cache_ttl_sec=300.0,
    )

    event = make_event("mkt-cache-hit")
    first = await service.enrich_only(event)
    second = await service.enrich_only(event)

    assert first.enrichment_status == "success"
    assert second.enrichment_status == "success"
    assert second is not first
    assert second.event_id == first.event_id
    data_gatherer.gather.assert_awaited_once()
    extractor.extract.assert_awaited_once()
    table.put_item.assert_called_once()


@pytest.mark.asyncio
async def test_enrich_only_first_call_populates_cache() -> None:
    data_gatherer = MagicMock()
    data_gatherer.gather = AsyncMock(return_value=make_gathered_data("serp"))

    extractor = MagicMock()
    extractor.extract = AsyncMock(return_value=_make_success_signal())

    service = EnrichmentService(
        data_gatherer=data_gatherer,
        extractor=extractor,
        publisher=MagicMock(),
        table=None,
        signal_cache_ttl_sec=300.0,
        enrichment_backoff_ttl_sec=0.0,
    )

    event = make_event("mkt-cache-store")
    await service.enrich_only(event)

    assert event.market_id in service._signal_cache


@pytest.mark.asyncio
async def test_enrich_only_cache_expires_after_ttl() -> None:
    data_gatherer = MagicMock()
    data_gatherer.gather = AsyncMock(return_value=make_gathered_data("serp"))

    extractor = MagicMock()
    extractor.extract = AsyncMock(return_value=_make_success_signal())

    service = EnrichmentService(
        data_gatherer=data_gatherer,
        extractor=extractor,
        publisher=MagicMock(),
        table=None,
        signal_cache_ttl_sec=0.01,
    )

    event = make_event("mkt-expire")
    await service.enrich_only(event)
    await asyncio.sleep(0.03)
    await service.enrich_only(event)

    assert data_gatherer.gather.await_count == 2
    assert extractor.extract.await_count == 2


@pytest.mark.asyncio
async def test_enrich_only_cache_disabled_when_ttl_zero() -> None:
    data_gatherer = MagicMock()
    data_gatherer.gather = AsyncMock(return_value=make_gathered_data("serp"))

    extractor = MagicMock()
    extractor.extract = AsyncMock(return_value=_make_success_signal())

    service = EnrichmentService(
        data_gatherer=data_gatherer,
        extractor=extractor,
        publisher=MagicMock(),
        table=None,
        signal_cache_ttl_sec=0.0,
    )

    event = make_event("mkt-no-cache")
    await service.enrich_only(event)
    await service.enrich_only(event)

    assert data_gatherer.gather.await_count == 2
    assert extractor.extract.await_count == 2
    assert service._signal_cache == {}


@pytest.mark.asyncio
async def test_enrich_only_does_not_cache_error_signal() -> None:
    data_gatherer = MagicMock()
    data_gatherer.gather = AsyncMock(return_value=make_gathered_data("serp"))

    extractor = MagicMock()
    extractor.extract = AsyncMock(side_effect=ExtractionFailedError("failed"))

    service = EnrichmentService(
        data_gatherer=data_gatherer,
        extractor=extractor,
        publisher=MagicMock(),
        table=None,
        signal_cache_ttl_sec=300.0,
        enrichment_backoff_ttl_sec=0.0,
    )

    event = make_event("mkt-error")
    first = await service.enrich_only(event)
    second = await service.enrich_only(event)

    assert first.enrichment_status == "error"
    assert second.enrichment_status == "error"
    assert data_gatherer.gather.await_count == 2
    assert extractor.extract.await_count == 2
    assert event.market_id not in service._signal_cache


@pytest.mark.asyncio
async def test_enrich_only_does_not_cache_degraded_success() -> None:
    data_gatherer = MagicMock()
    data_gatherer.gather = AsyncMock(return_value=make_gathered_data("serp", degraded=True, missing_sources=["serp"]))

    extractor = MagicMock()
    extractor.extract = AsyncMock(return_value=_make_success_signal())

    service = EnrichmentService(
        data_gatherer=data_gatherer,
        extractor=extractor,
        publisher=MagicMock(),
        table=None,
        signal_cache_ttl_sec=300.0,
        enrichment_backoff_ttl_sec=0.0,
    )

    event = make_event("mkt-degraded")
    await service.enrich_only(event)
    await service.enrich_only(event)

    assert data_gatherer.gather.await_count == 2
    assert extractor.extract.await_count == 2
    assert event.market_id not in service._signal_cache


@pytest.mark.asyncio
async def test_enrich_only_does_not_cache_fallback_success() -> None:
    data_gatherer = MagicMock()
    data_gatherer.gather = AsyncMock(return_value=make_gathered_data("grok", fallback_used=True))

    extractor = MagicMock()
    extractor.extract = AsyncMock(return_value=_make_success_signal())

    service = EnrichmentService(
        data_gatherer=data_gatherer,
        extractor=extractor,
        publisher=MagicMock(),
        table=None,
        signal_cache_ttl_sec=300.0,
        enrichment_backoff_ttl_sec=0.0,
    )

    event = make_event("mkt-fallback")
    await service.enrich_only(event)
    await service.enrich_only(event)

    assert data_gatherer.gather.await_count == 2
    assert extractor.extract.await_count == 2
    assert event.market_id not in service._signal_cache


@pytest.mark.asyncio
async def test_enrich_only_does_not_cache_penalized_success() -> None:
    data_gatherer = MagicMock()
    data_gatherer.gather = AsyncMock(return_value=make_gathered_data("serp", penalty_applied=0.2))

    extractor = MagicMock()
    extractor.extract = AsyncMock(return_value=_make_success_signal())

    service = EnrichmentService(
        data_gatherer=data_gatherer,
        extractor=extractor,
        publisher=MagicMock(),
        table=None,
        signal_cache_ttl_sec=300.0,
        enrichment_backoff_ttl_sec=0.0,
    )

    event = make_event("mkt-penalty")
    await service.enrich_only(event)
    await service.enrich_only(event)

    assert data_gatherer.gather.await_count == 2
    assert extractor.extract.await_count == 2
    assert event.market_id not in service._signal_cache


@pytest.mark.asyncio
async def test_enrich_only_cache_isolated_per_market_id() -> None:
    data_gatherer = MagicMock()
    data_gatherer.gather = AsyncMock(return_value=make_gathered_data("serp"))

    extractor = MagicMock()
    extractor.extract = AsyncMock(return_value=_make_success_signal())

    service = EnrichmentService(
        data_gatherer=data_gatherer,
        extractor=extractor,
        publisher=MagicMock(),
        table=None,
        signal_cache_ttl_sec=300.0,
    )

    event_a = make_event("mkt-a")
    event_b = make_event("mkt-b")

    await service.enrich_only(event_a)
    await service.enrich_only(event_b)
    await service.enrich_only(event_a)

    assert data_gatherer.gather.await_count == 2
    assert extractor.extract.await_count == 2
    assert set(service._signal_cache) == {"mkt-a", "mkt-b"}


@pytest.mark.asyncio
async def test_enrich_only_returns_fresh_object_from_cache() -> None:
    data_gatherer = MagicMock()
    data_gatherer.gather = AsyncMock(return_value=make_gathered_data("serp"))

    extractor = MagicMock()
    extractor.extract = AsyncMock(return_value=_make_success_signal())

    service = EnrichmentService(
        data_gatherer=data_gatherer,
        extractor=extractor,
        publisher=MagicMock(),
        table=None,
        signal_cache_ttl_sec=300.0,
    )

    event = make_event("mkt-fresh")
    first = await service.enrich_only(event)
    second = await service.enrich_only(event)

    second.missing_sources.append("mutated")
    second.degraded = True

    third = await service.enrich_only(event)

    assert second is not first
    assert third is not second
    assert third.missing_sources == first.missing_sources
    assert third.degraded is False
    assert data_gatherer.gather.await_count == 1
    assert extractor.extract.await_count == 1


@pytest.mark.asyncio
async def test_process_path_not_affected_by_cache() -> None:
    data_gatherer = MagicMock()
    data_gatherer.gather = AsyncMock(return_value=make_gathered_data("serp"))

    extractor = MagicMock()
    extractor.extract = AsyncMock(return_value=_make_success_signal())

    publisher = MagicMock()
    table = MagicMock()
    service = EnrichmentService(
        data_gatherer=data_gatherer,
        extractor=extractor,
        publisher=publisher,
        table=table,
        signal_cache_ttl_sec=300.0,
    )

    event = make_event("mkt-process")
    await service.process(event)
    await service.process(event)

    assert data_gatherer.gather.await_count == 2
    assert extractor.extract.await_count == 2
    assert publisher.publish.call_count == 2
    assert table.put_item.call_count == 2


@pytest.mark.asyncio
async def test_enrich_only_emits_cache_miss_store_and_hit_logs() -> None:
    data_gatherer = MagicMock()
    data_gatherer.gather = AsyncMock(return_value=make_gathered_data("serp"))

    extractor = MagicMock()
    extractor.extract = AsyncMock(return_value=_make_success_signal())

    service = EnrichmentService(
        data_gatherer=data_gatherer,
        extractor=extractor,
        publisher=MagicMock(),
        table=None,
        signal_cache_ttl_sec=300.0,
    )

    event = make_event("mkt-log-hit")
    with patch("src.enrichment.enrichment_service.logger.info") as log_info:
        await service.enrich_only(event)
        await service.enrich_only(event)

    assert call("enrich_only.cache_miss", market_id="mkt-log-hit", reason="not_found") in log_info.call_args_list
    assert call("enrich_only.cache_store", market_id="mkt-log-hit", ttl_sec=300.0) in log_info.call_args_list
    assert call("enrich_only.cache_hit", market_id="mkt-log-hit") in log_info.call_args_list


@pytest.mark.asyncio
async def test_enrich_only_emits_cache_expired_log() -> None:
    data_gatherer = MagicMock()
    data_gatherer.gather = AsyncMock(return_value=make_gathered_data("serp"))

    extractor = MagicMock()
    extractor.extract = AsyncMock(return_value=_make_success_signal())

    service = EnrichmentService(
        data_gatherer=data_gatherer,
        extractor=extractor,
        publisher=MagicMock(),
        table=None,
        signal_cache_ttl_sec=0.01,
    )

    event = make_event("mkt-log-expired")
    with patch("src.enrichment.enrichment_service.logger.info") as log_info:
        await service.enrich_only(event)
        await asyncio.sleep(0.03)
        await service.enrich_only(event)

    assert call("enrich_only.cache_expired", market_id="mkt-log-expired") in log_info.call_args_list
    assert call("enrich_only.cache_miss", market_id="mkt-log-expired", reason="expired") in log_info.call_args_list


@pytest.mark.asyncio
async def test_enrich_only_emits_cache_miss_disabled_log() -> None:
    data_gatherer = MagicMock()
    data_gatherer.gather = AsyncMock(return_value=make_gathered_data("serp"))

    extractor = MagicMock()
    extractor.extract = AsyncMock(return_value=_make_success_signal())

    service = EnrichmentService(
        data_gatherer=data_gatherer,
        extractor=extractor,
        publisher=MagicMock(),
        table=None,
        signal_cache_ttl_sec=0.0,
    )

    event = make_event("mkt-log-disabled")
    with patch("src.enrichment.enrichment_service.logger.info") as log_info:
        await service.enrich_only(event)

    assert call("enrich_only.cache_miss", market_id="mkt-log-disabled", reason="disabled") in log_info.call_args_list
    assert call("enrich_only.cache_store", market_id="mkt-log-disabled", ttl_sec=0.0) not in log_info.call_args_list


@pytest.mark.asyncio
async def test_enrichment_backoff_set_on_exception_and_hit_returns_synthetic_event() -> None:
    data_gatherer = MagicMock()
    data_gatherer.gather = AsyncMock(side_effect=RuntimeError("provider down"))
    extractor = MagicMock()
    extractor.extract = AsyncMock(return_value=_make_success_signal())

    service = EnrichmentService(
        data_gatherer=data_gatherer,
        extractor=extractor,
        publisher=MagicMock(),
        table=None,
        signal_cache_ttl_sec=300.0,
        enrichment_backoff_ttl_sec=60.0,
    )
    event = make_event("mkt-backoff-exc")

    with pytest.raises(RuntimeError, match="provider down"):
        await service.enrich_only(event)

    second = await service.enrich_only(event)
    assert second.enrichment_status == "error"
    assert second.missing_sources == ["enrichment_backoff"]
    assert second.degraded is True
    assert second.fallback_used is True
    assert second.raw_analysis is not None and "reason=exception" in second.raw_analysis
    assert data_gatherer.gather.await_count == 1
    assert extractor.extract.await_count == 0


@pytest.mark.asyncio
async def test_enrichment_backoff_set_on_penalized_success() -> None:
    data_gatherer = MagicMock()
    data_gatherer.gather = AsyncMock(return_value=make_gathered_data("serp", penalty_applied=0.2))
    extractor = MagicMock()
    extractor.extract = AsyncMock(return_value=_make_success_signal())

    service = EnrichmentService(
        data_gatherer=data_gatherer,
        extractor=extractor,
        publisher=MagicMock(),
        table=None,
        signal_cache_ttl_sec=300.0,
        enrichment_backoff_ttl_sec=120.0,
    )
    event = make_event("mkt-backoff-penalty")
    result = await service.enrich_only(event)

    assert result.enrichment_status == "success"
    assert event.market_id in service._enrichment_backoff
    assert service._enrichment_backoff[event.market_id].reason == "penalty"


@pytest.mark.asyncio
async def test_enrichment_backoff_expires_then_retries() -> None:
    data_gatherer = MagicMock()
    data_gatherer.gather = AsyncMock(
        side_effect=[
            RuntimeError("transient fail"),
            make_gathered_data("serp"),
        ]
    )
    extractor = MagicMock()
    extractor.extract = AsyncMock(return_value=_make_success_signal())

    service = EnrichmentService(
        data_gatherer=data_gatherer,
        extractor=extractor,
        publisher=MagicMock(),
        table=None,
        signal_cache_ttl_sec=300.0,
        enrichment_backoff_ttl_sec=0.01,
    )
    event = make_event("mkt-backoff-expire")

    with pytest.raises(RuntimeError, match="transient fail"):
        await service.enrich_only(event)

    second = await service.enrich_only(event)
    assert second.enrichment_status == "error"
    assert data_gatherer.gather.await_count == 1

    await asyncio.sleep(0.03)
    third = await service.enrich_only(event)
    assert third.enrichment_status == "success"
    assert data_gatherer.gather.await_count == 2
    assert extractor.extract.await_count == 1


@pytest.mark.asyncio
async def test_signal_cache_precedence_over_enrichment_backoff() -> None:
    data_gatherer = MagicMock()
    data_gatherer.gather = AsyncMock(return_value=make_gathered_data("serp"))
    extractor = MagicMock()
    extractor.extract = AsyncMock(return_value=_make_success_signal())

    service = EnrichmentService(
        data_gatherer=data_gatherer,
        extractor=extractor,
        publisher=MagicMock(),
        table=None,
        signal_cache_ttl_sec=300.0,
        enrichment_backoff_ttl_sec=120.0,
    )
    event = make_event("mkt-cache-priority")

    first = await service.enrich_only(event)
    service._store_enrichment_backoff(event.market_id, reason="forced", detail="for test")
    second = await service.enrich_only(event)

    assert first.enrichment_status == "success"
    assert second.enrichment_status == "success"
    assert data_gatherer.gather.await_count == 1


@pytest.mark.asyncio
async def test_enrichment_backoff_disabled_when_ttl_zero() -> None:
    data_gatherer = MagicMock()
    data_gatherer.gather = AsyncMock(side_effect=RuntimeError("provider down"))
    extractor = MagicMock()
    extractor.extract = AsyncMock(return_value=_make_success_signal())

    service = EnrichmentService(
        data_gatherer=data_gatherer,
        extractor=extractor,
        publisher=MagicMock(),
        table=None,
        signal_cache_ttl_sec=300.0,
        enrichment_backoff_ttl_sec=0.0,
    )
    event = make_event("mkt-backoff-disabled")

    with pytest.raises(RuntimeError, match="provider down"):
        await service.enrich_only(event)
    with pytest.raises(RuntimeError, match="provider down"):
        await service.enrich_only(event)

    assert data_gatherer.gather.await_count == 2
    assert service._enrichment_backoff == {}


@pytest.mark.asyncio
async def test_enrich_only_both_provider_circuits_returns_synthetic_error() -> None:
    data_gatherer = MagicMock()
    data_gatherer.gather = AsyncMock(return_value=make_gathered_data("serp"))
    extractor = MagicMock()
    extractor.extract = AsyncMock(return_value=_make_success_signal())
    provider_circuit = ProviderCircuitBreaker(operator_ttl_sec=3600.0)
    provider_circuit.open("grok", kind="operator", reason="quota")
    provider_circuit.open("gemini", kind="operator", reason="auth")

    service = EnrichmentService(
        data_gatherer=data_gatherer,
        extractor=extractor,
        publisher=MagicMock(),
        table=None,
        signal_cache_ttl_sec=0.0,
        enrichment_backoff_ttl_sec=120.0,
        provider_circuit=provider_circuit,
    )
    result = await service.enrich_only(make_event("mkt-both-locked"))

    assert result.enrichment_status == "error"
    assert result.missing_sources == ["grok_operator_circuit", "gemini_operator_circuit"]
    assert "provider circuits active" in str(result.raw_analysis)
    data_gatherer.gather.assert_not_called()
    extractor.extract.assert_not_called()
    assert "mkt-both-locked" not in service._enrichment_backoff
