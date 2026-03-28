from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.enrichment.enrichment_service import EnrichmentService
from src.enrichment.exceptions import ExtractionFailedError, GrokTimeoutError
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


class FakeEventBus:
    def __init__(self) -> None:
        self.events: list[tuple[str, object]] = []

    def publish(self, event_type: str, payload: object = None) -> None:
        self.events.append((event_type, payload))


@pytest.mark.asyncio
async def test_process_success_persists_and_publishes() -> None:
    grok_client = MagicMock()
    grok_client.get_latest_model = AsyncMock(return_value="grok-4")
    grok_client.chat_complete = AsyncMock(return_value="raw-analysis")

    extractor = MagicMock()
    extractor.extract = AsyncMock(
        return_value=ExtractedSignal(
            agreement_ratio=0.61,
            confidence_score=0.74,
            source_quality=0.58,
        ),
    )

    publisher = MagicMock()
    table = MagicMock()

    service = EnrichmentService(
        grok_client=grok_client,
        extractor=extractor,
        publisher=publisher,
        table=table,
        grok_search_max_results=15,
    )
    result = await service.process(make_event())

    assert result.grok_status == "success"
    assert result.agreement_ratio == pytest.approx(0.61)
    assert result.grok_model == "grok-4"
    assert result.raw_analysis == "raw-analysis"

    table.put_item.assert_called_once()
    item = table.put_item.call_args.kwargs["Item"]
    assert item["pk"] == "MARKET#mkt-001"
    assert item["grok_status"] == "success"

    publisher.publish.assert_called_once_with(result)

    called_search_params = grok_client.chat_complete.call_args.kwargs["search_parameters"]
    assert called_search_params["max_search_results"] == 15


@pytest.mark.asyncio
async def test_process_success_publishes_paper_signal_and_api_status() -> None:
    grok_client = MagicMock()
    grok_client.get_latest_model = AsyncMock(return_value="grok-4")
    grok_client.chat_complete = AsyncMock(return_value="raw-analysis")

    extractor = MagicMock()
    extractor.extract = AsyncMock(
        return_value=ExtractedSignal(
            agreement_ratio=0.61,
            confidence_score=0.74,
            source_quality=0.58,
        ),
    )

    publisher = MagicMock()
    bus = FakeEventBus()

    service = EnrichmentService(
        grok_client=grok_client,
        extractor=extractor,
        publisher=publisher,
        table=None,
        grok_search_max_results=15,
        event_bus=bus,
    )
    result = await service.process(make_event())

    assert result.grok_status == "success"

    api_events = [payload for event_type, payload in bus.events if event_type == "PAPER_API_STATUS"]
    signal_events = [payload for event_type, payload in bus.events if event_type == "PAPER_SIGNAL_EVENT"]
    log_events = [payload for event_type, payload in bus.events if event_type == "PAPER_LOG_LINE"]
    assert api_events
    assert signal_events
    assert log_events
    assert any(event["api"] == "grok" and event["status"] == "RUNNING" for event in api_events)
    assert any(event["api"] == "grok" and event["status"] == "OK" for event in api_events)
    assert signal_events[-1]["phase"] == "ENRICHED"
    assert signal_events[-1]["agreement_ratio"] == pytest.approx(0.61)
    assert signal_events[-1]["confidence_score"] == pytest.approx(0.74)


@pytest.mark.asyncio
async def test_process_publishes_gemini_status_when_fallback_is_used() -> None:
    grok_client = MagicMock()
    grok_client.get_latest_model = AsyncMock(return_value="grok-4")

    call_state = {"count": 0}

    async def chat_complete_side_effect(*args, **kwargs):
        call_state["count"] += 1
        if call_state["count"] == 1 and "response_format" not in kwargs:
            return "raw-analysis"
        if call_state["count"] == 2 and kwargs.get("response_format") == {"type": "json_object"}:
            return "not-json"
        return "still-not-json"

    grok_client.chat_complete = AsyncMock(side_effect=chat_complete_side_effect)

    from src.enrichment.signal_extractor import SignalExtractor

    gemini_client = MagicMock()
    gemini_client.complete = AsyncMock(
        return_value='{"agreement_ratio": 0.81, "confidence_score": 0.77, "source_quality": 0.66}',
    )

    extractor = SignalExtractor(grok_client=grok_client, gemini_client=gemini_client)
    publisher = MagicMock()
    bus = FakeEventBus()

    service = EnrichmentService(
        grok_client=grok_client,
        extractor=extractor,
        publisher=publisher,
        table=None,
        event_bus=bus,
    )
    result = await service.process(make_event())

    assert result.grok_status == "success"
    api_events = [payload for event_type, payload in bus.events if event_type == "PAPER_API_STATUS"]
    assert any(event["api"] == "grok" and event["status"] == "RUNNING" for event in api_events)
    assert any(event["api"] == "grok" and event["status"] == "OK" for event in api_events)
    assert any(event["api"] == "gemini" and event["status"] == "RUNNING" for event in api_events)
    assert any(event["api"] == "gemini" and event["status"] == "OK" for event in api_events)


@pytest.mark.asyncio
async def test_process_sets_error_status_when_extraction_fails() -> None:
    grok_client = MagicMock()
    grok_client.get_latest_model = AsyncMock(return_value="grok-4")
    grok_client.chat_complete = AsyncMock(return_value="raw-analysis")

    extractor = MagicMock()
    extractor.extract = AsyncMock(side_effect=ExtractionFailedError("cannot parse"))

    publisher = MagicMock()
    service = EnrichmentService(
        grok_client=grok_client,
        extractor=extractor,
        publisher=publisher,
        table=None,
    )
    result = await service.process(make_event())

    assert result.grok_status == "error"
    assert result.confidence_score is None
    assert result.raw_analysis == "raw-analysis"
    publisher.publish.assert_called_once_with(result)


@pytest.mark.asyncio
async def test_process_reraises_timeout_and_skips_publish() -> None:
    grok_client = MagicMock()
    grok_client.get_latest_model = AsyncMock(return_value="grok-4")
    grok_client.chat_complete = AsyncMock(side_effect=GrokTimeoutError("timeout"))

    extractor = MagicMock()
    extractor.extract = AsyncMock()

    publisher = MagicMock()
    table = MagicMock()
    service = EnrichmentService(
        grok_client=grok_client,
        extractor=extractor,
        publisher=publisher,
        table=table,
    )

    with pytest.raises(GrokTimeoutError):
        await service.process(make_event())

    table.put_item.assert_not_called()
    publisher.publish.assert_not_called()
