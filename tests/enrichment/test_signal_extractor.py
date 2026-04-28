from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.enrichment.data_gatherer import GatheredData
from src.enrichment.exceptions import ExtractionFailedError
from src.enrichment.provider_circuit import ProviderCircuitBreaker, ProviderCircuitOpenError
from src.enrichment.pytrends_adapter import TrendContext
from src.enrichment.serp_client import SerpResult
from src.enrichment.signal_extractor import SignalExtractor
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
        implied_prob_yes=0.63,
    )


def make_gathered_data() -> GatheredData:
    return GatheredData(
        serp_results=[
            SerpResult(
                title="Team update",
                snippet="Star player returns to training.",
                source="BBC",
                link="https://example.com/a",
                published_date="2026-03-29",
            )
        ],
        narrative=None,
        trend_context=TrendContext(
            keywords=["soccer"],
            summary="Google Trends (last 3 months): soccer - peak 91 at 2026-03-25, current 62",
            is_empty=False,
        ),
        source_used="serp",
    )


@pytest.mark.asyncio
async def test_extract_uses_two_gemini_calls_and_returns_signal() -> None:
    gemini_client = MagicMock()
    gemini_client.complete = AsyncMock(
        side_effect=[
            "Narrative analysis from synthesis call.",
            '{"agreement_ratio": 0.74, "confidence_score": 0.68, "predicted_yes_probability": 0.66, "source_quality": 0.79}',
        ]
    )

    extractor = SignalExtractor(gemini_client=gemini_client)
    signal = await extractor.extract(gathered_data=make_gathered_data(), event=make_event())

    assert signal.agreement_ratio == pytest.approx(0.74)
    assert signal.confidence_score == pytest.approx(0.68)
    assert signal.predicted_yes_probability == pytest.approx(0.66)
    assert signal.source_quality == pytest.approx(0.79)
    assert gemini_client.complete.await_count == 2


@pytest.mark.asyncio
async def test_extract_raises_extraction_failed_on_invalid_json_payload() -> None:
    """Call #2 (extraction) trả chuỗi không phải JSON → ExtractionFailedError."""
    gemini_client = MagicMock()
    gemini_client.complete = AsyncMock(
        side_effect=[
            "Narrative analysis from synthesis call.",
            "not a json payload",
        ]
    )
    extractor = SignalExtractor(gemini_client=gemini_client)

    with pytest.raises(ExtractionFailedError):
        await extractor.extract(gathered_data=make_gathered_data(), event=make_event())


@pytest.mark.asyncio
async def test_extract_raises_extraction_failed_when_synthesis_call_fails() -> None:
    """Call #1 (synthesis) raise exception → ExtractionFailedError ngay, call #2 không chạy.

    Đây là guard quan trọng: nếu Gemini synthesis fail, toàn bộ pipeline bị dừng
    ngay tại call #1 thay vì tiếp tục với narrative rỗng.
    """
    gemini_client = MagicMock()
    gemini_client.complete = AsyncMock(side_effect=ValueError("Gemini overloaded"))

    extractor = SignalExtractor(gemini_client=gemini_client)

    with pytest.raises(ExtractionFailedError):
        await extractor.extract(gathered_data=make_gathered_data(), event=make_event())

    # Synthesis thất bại → call #2 không được gọi
    assert gemini_client.complete.await_count == 1


@pytest.mark.asyncio
async def test_extract_raises_extraction_failed_when_signal_values_out_of_range() -> None:
    """Giá trị signal ngoài khoảng [0, 1] → ExtractionFailedError.

    `_is_valid_signal` là guard cuối cùng sau khi JSON đã parse thành công —
    cần test riêng vì một số LLM trả giá trị như 74 thay vì 0.74.
    """
    gemini_client = MagicMock()
    gemini_client.complete = AsyncMock(
        side_effect=[
            "Narrative analysis.",
            '{"agreement_ratio": 74, "confidence_score": 0.68, "predicted_yes_probability": 0.66, "source_quality": 0.79}',
        ]
    )

    extractor = SignalExtractor(gemini_client=gemini_client)

    with pytest.raises(ExtractionFailedError):
        await extractor.extract(gathered_data=make_gathered_data(), event=make_event())


@pytest.mark.asyncio
async def test_extract_blocks_when_gemini_circuit_open() -> None:
    gemini_client = MagicMock()
    gemini_client.complete = AsyncMock(return_value="should not run")
    provider_circuit = ProviderCircuitBreaker(operator_ttl_sec=3600.0)
    provider_circuit.open("gemini", kind="operator", reason="quota")
    extractor = SignalExtractor(gemini_client=gemini_client, provider_circuit=provider_circuit)

    with pytest.raises(ProviderCircuitOpenError):
        await extractor.extract(gathered_data=make_gathered_data(), event=make_event())
    gemini_client.complete.assert_not_awaited()
