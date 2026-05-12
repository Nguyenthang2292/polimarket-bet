from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.enrichment.data_gatherer import GatheredData
from src.enrichment.dual_signal_extractor import DualSignalExtractor, _merge, _penalty
from src.enrichment.exceptions import ExtractionFailedError, GrokRateLimitError
from src.enrichment.provider_circuit import ProviderCircuitBreaker
from src.enrichment.pytrends_adapter import TrendContext
from src.enrichment.signal_extractor import ExtractedSignal, SignalExtractor


def _sig(
    predicted_yes_probability: float = 0.6,
    agreement_ratio: float = 0.7,
    source_quality: float = 0.8,
    confidence_score: float = 0.75,
) -> ExtractedSignal:
    return ExtractedSignal(
        predicted_yes_probability=predicted_yes_probability,
        agreement_ratio=agreement_ratio,
        source_quality=source_quality,
        confidence_score=confidence_score,
    )


def _event():
    from src.events.schemas import MarketCandidateEvent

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


def _gathered() -> GatheredData:
    from src.enrichment.serp_client import SerpResult

    return GatheredData(
        serp_results=[
            SerpResult(
                title="Test",
                snippet="snippet",
                source="BBC",
                link="https://example.com",
                published_date="2026-03-29",
            )
        ],
        narrative=None,
        trend_context=TrendContext(
            keywords=["soccer"],
            summary="peak 91",
            is_empty=False,
        ),
        source_used="serp",
    )



def test_gemini_client_property_proxies_to_inner_extractor() -> None:
    gemini_extractor = MagicMock(spec=SignalExtractor)
    inner_client = MagicMock()
    gemini_extractor.gemini_client = inner_client
    extractor = DualSignalExtractor(
        gemini_extractor=gemini_extractor,
        grok_client=MagicMock(),
    )

    assert extractor.gemini_client is inner_client

    wrapped = MagicMock()
    extractor.gemini_client = wrapped
    assert gemini_extractor.gemini_client is wrapped


# ---------------------------------------------------------------------------
# _penalty unit tests
# ---------------------------------------------------------------------------


def test_penalty_no_penalty_below_threshold() -> None:
    assert _penalty(0.0) == 0.0
    assert _penalty(0.09) == 0.0


def test_penalty_medium_delta() -> None:
    assert _penalty(0.10) == 0.05
    assert _penalty(0.19) == 0.05


def test_penalty_large_delta() -> None:
    assert _penalty(0.20) == 0.15
    assert _penalty(0.34) == 0.15


def test_penalty_max_delta() -> None:
    assert _penalty(0.35) == 0.25
    assert _penalty(1.0) == 0.25


# ---------------------------------------------------------------------------
# _merge unit tests
# ---------------------------------------------------------------------------


def test_both_succeed_no_penalty() -> None:
    gemini = _sig(predicted_yes_probability=0.60, source_quality=0.8, confidence_score=0.80)
    grok = _sig(predicted_yes_probability=0.65, source_quality=0.8, confidence_score=0.70)

    merged = _merge(gemini, grok)

    # delta = 0.05 < 0.10 → no penalty
    assert merged.predicted_yes_probability == pytest.approx(0.625, abs=1e-4)
    # Equal weights → simple avg of confidence
    assert merged.confidence_score == pytest.approx(0.75, abs=1e-4)


def test_both_succeed_medium_penalty() -> None:
    gemini = _sig(predicted_yes_probability=0.50, source_quality=0.5, confidence_score=0.80)
    grok = _sig(predicted_yes_probability=0.65, source_quality=0.5, confidence_score=0.80)

    merged = _merge(gemini, grok)

    # delta = 0.15 → penalty = 0.05
    assert merged.confidence_score == pytest.approx(0.80 - 0.05, abs=1e-4)


def test_both_succeed_max_penalty() -> None:
    gemini = _sig(predicted_yes_probability=0.30, source_quality=0.5, confidence_score=0.90)
    grok = _sig(predicted_yes_probability=0.70, source_quality=0.5, confidence_score=0.90)

    merged = _merge(gemini, grok)

    # delta = 0.40 ≥ 0.35 → penalty = 0.25
    assert merged.confidence_score == pytest.approx(0.90 - 0.25, abs=1e-4)


def test_merge_weighted_by_source_quality() -> None:
    # Grok has much higher source_quality → dominates agreement_ratio and source_quality
    gemini = _sig(agreement_ratio=0.4, source_quality=0.2, confidence_score=0.5,
                  predicted_yes_probability=0.5)
    grok = _sig(agreement_ratio=0.9, source_quality=0.8, confidence_score=0.9,
                predicted_yes_probability=0.5)

    merged = _merge(gemini, grok)

    gw, rw = 0.2 / 1.0, 0.8 / 1.0
    expected_agreement = gw * 0.4 + rw * 0.9
    assert merged.agreement_ratio == pytest.approx(expected_agreement, abs=1e-4)

    expected_confidence = gw * 0.5 + rw * 0.9  # delta=0, no penalty
    assert merged.confidence_score == pytest.approx(expected_confidence, abs=1e-4)


def test_confidence_floor_at_0_05() -> None:
    # Large penalty on already-low confidence
    gemini = _sig(predicted_yes_probability=0.0, source_quality=0.5, confidence_score=0.10)
    grok = _sig(predicted_yes_probability=1.0, source_quality=0.5, confidence_score=0.10)

    merged = _merge(gemini, grok)

    assert merged.confidence_score >= 0.05


def test_merge_zero_source_quality_uses_equal_weights() -> None:
    gemini = _sig(agreement_ratio=0.4, source_quality=0.0, confidence_score=0.6,
                  predicted_yes_probability=0.5)
    grok = _sig(agreement_ratio=0.8, source_quality=0.0, confidence_score=0.6,
                predicted_yes_probability=0.5)

    merged = _merge(gemini, grok)

    # Both source_quality=0 → equal weights (0.5 each)
    assert merged.agreement_ratio == pytest.approx(0.6, abs=1e-4)


# ---------------------------------------------------------------------------
# DualSignalExtractor.extract integration tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_grok_fail_returns_gemini_unchanged() -> None:
    gemini_signal = _sig(predicted_yes_probability=0.65, confidence_score=0.80)
    gemini_extractor = MagicMock(spec=SignalExtractor)
    gemini_extractor.extract = AsyncMock(return_value=gemini_signal)

    grok_client = MagicMock()
    grok_client.get_latest_model = AsyncMock(side_effect=RuntimeError("Grok API down"))

    extractor = DualSignalExtractor(
        gemini_extractor=gemini_extractor,
        grok_client=grok_client,
    )

    result = await extractor.extract(_gathered(), _event())

    assert result is gemini_signal
    assert extractor.last_metadata.degraded is True
    assert extractor.last_metadata.missing_sources == ("grok_operator_circuit",)
    assert extractor.last_metadata.penalty_applied > 0


@pytest.mark.asyncio
async def test_grok_timeout_returns_gemini_unchanged() -> None:
    gemini_signal = _sig(predicted_yes_probability=0.61, confidence_score=0.79)
    gemini_extractor = MagicMock(spec=SignalExtractor)
    gemini_extractor.extract = AsyncMock(return_value=gemini_signal)

    async def _slow_model() -> str:
        await asyncio.sleep(0.2)
        return "grok-3"

    grok_client = MagicMock()
    grok_client.get_latest_model = _slow_model

    extractor = DualSignalExtractor(
        gemini_extractor=gemini_extractor,
        grok_client=grok_client,
        grok_extract_timeout_sec=0.01,
    )

    with patch("src.enrichment.dual_signal_extractor.logger.warning") as warning_mock:
        result = await extractor.extract(_gathered(), _event())

    assert result is gemini_signal
    warning_mock.assert_called_once()
    assert warning_mock.call_args.args[0] == "dual_extractor.grok_timeout"
    assert extractor.last_metadata.missing_sources == ("grok_operator_circuit",)


@pytest.mark.asyncio
async def test_grok_rate_limit_logs_operator_error_and_returns_gemini() -> None:
    gemini_signal = _sig(predicted_yes_probability=0.61, confidence_score=0.79)
    gemini_extractor = MagicMock(spec=SignalExtractor)
    gemini_extractor.extract = AsyncMock(return_value=gemini_signal)

    grok_client = MagicMock()
    grok_client.get_latest_model = AsyncMock(side_effect=GrokRateLimitError("insufficient credits"))

    extractor = DualSignalExtractor(
        gemini_extractor=gemini_extractor,
        grok_client=grok_client,
        provider_circuit=ProviderCircuitBreaker(operator_ttl_sec=3600.0, transient_ttl_sec=120.0),
    )

    with patch("src.enrichment.dual_signal_extractor.logger.error") as error_mock:
        result = await extractor.extract(_gathered(), _event())

    assert result is gemini_signal
    error_mock.assert_called_once()
    assert error_mock.call_args.args[0] == "provider_circuit.opened"
    assert extractor.last_metadata.degraded is True
    assert extractor.last_metadata.missing_sources == ("grok_operator_circuit",)


@pytest.mark.asyncio
async def test_gemini_fail_reraises() -> None:
    gemini_extractor = MagicMock(spec=SignalExtractor)
    gemini_extractor.extract = AsyncMock(side_effect=ExtractionFailedError("Gemini synthesis failed"))

    grok_client = MagicMock()
    grok_client.get_latest_model = AsyncMock(return_value="grok-3")
    grok_client.chat_complete_with_tools = AsyncMock(return_value="narrative")
    grok_client.chat_complete = AsyncMock(return_value="{}")

    extractor = DualSignalExtractor(
        gemini_extractor=gemini_extractor,
        grok_client=grok_client,
    )

    with pytest.raises(ExtractionFailedError, match="Gemini"):
        await extractor.extract(_gathered(), _event())


@pytest.mark.asyncio
async def test_grok_extract_pipeline_order() -> None:
    call_log: list[str] = []

    grok_client = MagicMock()
    grok_client.get_latest_model = AsyncMock(return_value="grok-3")

    async def _tools_call(**_kwargs) -> str:
        call_log.append("chat_complete_with_tools")
        return "narrative text"

    async def _plain_call(**_kwargs) -> str:
        call_log.append("chat_complete")
        return '{"agreement_ratio":0.7,"confidence_score":0.7,"predicted_yes_probability":0.6,"source_quality":0.8}'

    grok_client.chat_complete_with_tools = _tools_call
    grok_client.chat_complete = _plain_call

    gemini_extractor = MagicMock(spec=SignalExtractor)
    gemini_signal = _sig()
    gemini_extractor.extract = AsyncMock(return_value=gemini_signal)
    gemini_extractor._parse_signal_payload = MagicMock(
        return_value={
            "agreement_ratio": 0.7,
            "confidence_score": 0.7,
            "predicted_yes_probability": 0.6,
            "source_quality": 0.8,
        }
    )

    extractor = DualSignalExtractor(
        gemini_extractor=gemini_extractor,
        grok_client=grok_client,
    )

    with patch(
        "src.enrichment.dual_signal_extractor.SignalExtractor._is_valid_signal",
        return_value=True,
    ):
        await extractor.extract(_gathered(), _event())

    assert call_log == ["chat_complete_with_tools", "chat_complete"]


@pytest.mark.asyncio
async def test_both_run_in_parallel() -> None:
    """Verify asyncio.gather runs both pipelines concurrently.

    If sequential, blocking_gemini would deadlock waiting for grok_started
    which would never be set (grok hasn't started yet).
    """
    grok_started = asyncio.Event()

    grok_client = MagicMock()
    grok_client.get_latest_model = AsyncMock(side_effect=RuntimeError("expected grok fail"))

    async def _grok_get_model() -> str:
        grok_started.set()
        raise RuntimeError("expected grok fail")

    grok_client.get_latest_model = _grok_get_model

    gemini_extractor = MagicMock(spec=SignalExtractor)

    async def _blocking_gemini(*_args, **_kwargs) -> ExtractedSignal:
        # Will deadlock if grok never starts (sequential execution)
        await asyncio.wait_for(grok_started.wait(), timeout=1.0)
        return _sig()

    gemini_extractor.extract = _blocking_gemini

    extractor = DualSignalExtractor(
        gemini_extractor=gemini_extractor,
        grok_client=grok_client,
    )

    # Grok fails, returns Gemini-only result — but both must have started
    result = await extractor.extract(_gathered(), _event())

    assert result.predicted_yes_probability == pytest.approx(0.6)
    assert grok_started.is_set()


@pytest.mark.asyncio
async def test_grok_extract_uses_static_parser_contract() -> None:
    gemini_extractor = MagicMock(spec=SignalExtractor)
    gemini_extractor.extract = AsyncMock(return_value=_sig())
    gemini_extractor._parse_signal_payload = MagicMock(side_effect=AssertionError("must not be called"))

    grok_client = MagicMock()
    grok_client.get_latest_model = AsyncMock(return_value="grok-3")
    grok_client.chat_complete_with_tools = AsyncMock(return_value="narrative")
    grok_client.chat_complete = AsyncMock(return_value="{\"ignored\": true}")

    extractor = DualSignalExtractor(
        gemini_extractor=gemini_extractor,
        grok_client=grok_client,
    )

    parsed = {
        "agreement_ratio": 0.68,
        "confidence_score": 0.73,
        "predicted_yes_probability": 0.64,
        "source_quality": 0.72,
    }
    with (
        patch(
            "src.enrichment.dual_signal_extractor.SignalExtractor._parse_signal_payload",
            return_value=parsed,
        ) as parser_mock,
        patch(
            "src.enrichment.dual_signal_extractor.SignalExtractor._is_valid_signal",
            return_value=True,
        ),
    ):
        result = await extractor._grok_extract(_event())

    parser_mock.assert_called_once()
    gemini_extractor._parse_signal_payload.assert_not_called()
    assert result == ExtractedSignal(**parsed)


@pytest.mark.asyncio
async def test_process_with_dual_extractor_is_event_bus_telemetry_compatible() -> None:
    from src.enrichment.enrichment_service import EnrichmentService

    inner_client = MagicMock()
    gemini_extractor = MagicMock(spec=SignalExtractor)
    gemini_extractor.gemini_client = inner_client

    extractor = DualSignalExtractor(
        gemini_extractor=gemini_extractor,
        grok_client=MagicMock(),
    )

    event_bus = MagicMock()
    wrapped_client = MagicMock()

    service = EnrichmentService(
        data_gatherer=MagicMock(),
        extractor=extractor,
        publisher=MagicMock(),
        table=None,
        event_bus=event_bus,
    )

    # EnrichmentService wires telemetry by setting extractor.gemini_client
    extractor.gemini_client = wrapped_client

    assert extractor.gemini_client is wrapped_client
    assert gemini_extractor.gemini_client is wrapped_client


@pytest.mark.asyncio
async def test_grok_invalid_signal_logs_info_and_returns_gemini() -> None:
    gemini_signal = _sig(predicted_yes_probability=0.62, confidence_score=0.77)
    gemini_extractor = MagicMock(spec=SignalExtractor)
    gemini_extractor.extract = AsyncMock(return_value=gemini_signal)

    grok_client = MagicMock()
    grok_client.get_latest_model = AsyncMock(return_value="grok-3")
    grok_client.chat_complete_with_tools = AsyncMock(return_value="narrative")
    grok_client.chat_complete = AsyncMock(return_value='{"ignored": true}')

    extractor = DualSignalExtractor(
        gemini_extractor=gemini_extractor,
        grok_client=grok_client,
    )

    with (
        patch(
            "src.enrichment.dual_signal_extractor.SignalExtractor._parse_signal_payload",
            return_value={"agreement_ratio": -1.0, "confidence_score": 2.0},
        ),
        patch(
            "src.enrichment.dual_signal_extractor.SignalExtractor._is_valid_signal",
            return_value=False,
        ),
        patch("src.enrichment.dual_signal_extractor.logger.info") as info_mock,
        patch("src.enrichment.dual_signal_extractor.logger.warning") as warning_mock,
    ):
        result = await extractor.extract(_gathered(), _event())

    assert result is gemini_signal
    info_mock.assert_called_once()
    assert info_mock.call_args.args[0] == "dual_extractor.grok_invalid_signal"
    warning_mock.assert_not_called()


@pytest.mark.asyncio
async def test_grok_circuit_returns_gemini_only() -> None:
    gemini_signal = _sig(predicted_yes_probability=0.62, confidence_score=0.77)
    gemini_extractor = MagicMock(spec=SignalExtractor)
    gemini_extractor.extract = AsyncMock(return_value=gemini_signal)

    provider_circuit = ProviderCircuitBreaker(operator_ttl_sec=3600.0)
    provider_circuit.open("grok", kind="operator", reason="quota")

    extractor = DualSignalExtractor(
        gemini_extractor=gemini_extractor,
        grok_client=MagicMock(),
        provider_circuit=provider_circuit,
    )

    result = await extractor.extract(_gathered(), _event())
    assert result is gemini_signal
    assert extractor.last_metadata.missing_sources == ("grok_operator_circuit",)


@pytest.mark.asyncio
async def test_gemini_circuit_returns_grok_only() -> None:
    gemini_extractor = MagicMock(spec=SignalExtractor)
    gemini_extractor.extract = AsyncMock(side_effect=AssertionError("gemini should be skipped"))

    grok_client = MagicMock()
    grok_client.get_latest_model = AsyncMock(return_value="grok-3")
    grok_client.chat_complete_with_tools = AsyncMock(return_value="narrative")
    grok_client.chat_complete = AsyncMock(
        return_value='{"agreement_ratio":0.7,"confidence_score":0.8,"predicted_yes_probability":0.6,"source_quality":0.9}'
    )

    provider_circuit = ProviderCircuitBreaker(operator_ttl_sec=3600.0)
    provider_circuit.open("gemini", kind="operator", reason="quota")

    extractor = DualSignalExtractor(
        gemini_extractor=gemini_extractor,
        grok_client=grok_client,
        provider_circuit=provider_circuit,
    )

    result = await extractor.extract(_gathered(), _event())
    assert isinstance(result, ExtractedSignal)
    assert extractor.last_metadata.missing_sources == ("gemini_operator_circuit",)


# ---------------------------------------------------------------------------
# Bug-fix regression: grok_client=None must never apply a confidence penalty
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_grok_disabled_returns_gemini_with_no_penalty() -> None:
    """When grok_client is None, extract() must return the Gemini signal as-is
    and leave last_metadata in its default (no-penalty) state.

    Regression for: AttributeError on None client was caught as BaseException →
    last_metadata set to DegradeMetadata(penalty_applied=0.08, degraded=True) →
    EnrichmentService subtracted 0.08 from every confidence score → signals below
    confidence_gate=0.60 → all trades SKIPped.
    """
    gemini_signal = _sig(predicted_yes_probability=0.65, confidence_score=0.80)
    gemini_extractor = MagicMock(spec=SignalExtractor)
    gemini_extractor.extract = AsyncMock(return_value=gemini_signal)

    extractor = DualSignalExtractor(
        gemini_extractor=gemini_extractor,
        grok_client=None,
    )

    result = await extractor.extract(_gathered(), _event())

    assert result is gemini_signal
    # last_metadata must be the clean default — no penalty, not degraded
    assert extractor.last_metadata.penalty_applied == 0.0
    assert extractor.last_metadata.degraded is False
    assert extractor.last_metadata.fallback_used is False
    assert extractor.last_metadata.missing_sources == ()


@pytest.mark.asyncio
async def test_grok_disabled_gemini_called_exactly_once() -> None:
    """With grok_client=None, only the Gemini extractor is called — no parallel grok task."""
    gemini_signal = _sig()
    gemini_extractor = MagicMock(spec=SignalExtractor)
    gemini_extractor.extract = AsyncMock(return_value=gemini_signal)

    extractor = DualSignalExtractor(
        gemini_extractor=gemini_extractor,
        grok_client=None,
    )

    await extractor.extract(_gathered(), _event())

    gemini_extractor.extract.assert_awaited_once()


@pytest.mark.asyncio
async def test_grok_enabled_and_failing_still_applies_penalty() -> None:
    """Regression guard: when a real grok_client IS provided but fails,
    the GROK_MISSING_PENALTY must still be applied (existing behavior preserved)."""
    gemini_signal = _sig(predicted_yes_probability=0.65, confidence_score=0.80)
    gemini_extractor = MagicMock(spec=SignalExtractor)
    gemini_extractor.extract = AsyncMock(return_value=gemini_signal)

    grok_client = MagicMock()
    grok_client.get_latest_model = AsyncMock(side_effect=RuntimeError("API down"))

    extractor = DualSignalExtractor(
        gemini_extractor=gemini_extractor,
        grok_client=grok_client,
    )

    result = await extractor.extract(_gathered(), _event())

    assert result is gemini_signal
    assert extractor.last_metadata.degraded is True
    assert extractor.last_metadata.penalty_applied > 0.0

