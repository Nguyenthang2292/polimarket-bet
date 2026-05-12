from __future__ import annotations

import asyncio
import time
from typing import Any, cast

import structlog

from src.config import settings
from src.enrichment.data_gatherer import GatheredData
from src.enrichment.exceptions import (
    ExtractionFailedError,
    GrokAPIError,
    GrokAuthError,
    GrokBrowserRateLimitError,
    GrokRateLimitError,
    GrokTimeoutError,
)
from src.enrichment.grok_client import GrokClient
from src.enrichment.prompt_builder import MarketPromptBuilder
from src.enrichment.provider_circuit import (
    AllProvidersCircuitOpenError,
    ProviderCircuitBreaker,
    ProviderCircuitOpenError,
    classify_provider_operator_reason,
    is_provider_operator_error,
)
from src.enrichment.provider_mesh.models import DegradeMetadata
from src.enrichment.signal_extractor import ExtractedSignal, SignalExtractor
from src.events.schemas import MarketCandidateEvent

logger = structlog.get_logger()
DEFAULT_GROK_EXTRACT_TIMEOUT_SEC = 45.0
GROK_MISSING_PENALTY = 0.08


from src.enrichment.protocols import GrokLike


class DualSignalExtractor:
    def __init__(
        self,
        gemini_extractor: SignalExtractor,
        grok_client: GrokLike,
        grok_search_max_results: int = 20,
        grok_extract_timeout_sec: float | None = DEFAULT_GROK_EXTRACT_TIMEOUT_SEC,
        provider_circuit: ProviderCircuitBreaker | None = None,
    ) -> None:
        self._gemini = gemini_extractor
        self._grok_client = grok_client
        self._grok_search_max_results = grok_search_max_results
        if grok_extract_timeout_sec is None:
            self._grok_extract_timeout_sec = None
        else:
            timeout = float(grok_extract_timeout_sec)
            self._grok_extract_timeout_sec = timeout if timeout > 0 else None
        self.provider_circuit = provider_circuit or ProviderCircuitBreaker(operator_ttl_sec=0)
        self.last_metadata = DegradeMetadata()

    @property
    def gemini_client(self):
        return self._gemini.gemini_client

    @gemini_client.setter
    def gemini_client(self, client) -> None:
        self._gemini.gemini_client = client

    async def extract(
        self,
        gathered_data: GatheredData,
        event: MarketCandidateEvent,
    ) -> ExtractedSignal:
        self.last_metadata = DegradeMetadata()

        # Grok disabled — delegate to Gemini extractor only, no penalty
        if self._grok_client is None:
            return await self._gemini.extract(gathered_data, event)

        grok_state = self.provider_circuit.get("grok")
        gemini_state = self.provider_circuit.get("gemini")

        if grok_state is not None and gemini_state is not None:
            raise AllProvidersCircuitOpenError({"grok": grok_state, "gemini": gemini_state})

        if grok_state is not None:
            logger.info(
                "provider_circuit.hit",
                provider="grok",
                reason=grok_state.reason,
                retry_after_sec=self.provider_circuit.retry_after_sec("grok"),
                call_site="dual_extractor.extract",
            )
            gemini_only_result = await self._gemini.extract(gathered_data, event)
            self.last_metadata = DegradeMetadata(
                degraded=True,
                missing_sources=("grok_operator_circuit",),
                penalty_applied=GROK_MISSING_PENALTY,
                fallback_used=True,
            )
            return gemini_only_result

        if gemini_state is not None:
            logger.info(
                "provider_circuit.hit",
                provider="gemini",
                reason=gemini_state.reason,
                retry_after_sec=self.provider_circuit.retry_after_sec("gemini"),
                call_site="dual_extractor.extract",
            )
            grok_only_result = await self._grok_extract_with_timeout(event)
            self.last_metadata = DegradeMetadata(
                degraded=True,
                missing_sources=("gemini_operator_circuit",),
                penalty_applied=0.08,
                fallback_used=True,
            )
            return grok_only_result

        gemini_result, grok_result = await asyncio.gather(
            self._gemini.extract(gathered_data, event),
            self._grok_extract_with_timeout(event),
            return_exceptions=True,
        )
        if isinstance(gemini_result, BaseException):
            raise gemini_result
        gemini_signal = cast(ExtractedSignal, gemini_result)
        if isinstance(grok_result, BaseException):
            _log_grok_exception(grok_result, timeout_sec=self._grok_extract_timeout_sec, market_id=event.market_id)
            self.last_metadata = DegradeMetadata(
                degraded=True,
                missing_sources=("grok_operator_circuit",),
                penalty_applied=GROK_MISSING_PENALTY,
                fallback_used=True,
            )
            return gemini_signal

        grok_signal = cast(ExtractedSignal, grok_result)
        self.last_metadata = DegradeMetadata()
        return _merge(gemini_signal, grok_signal)

    async def _grok_extract_with_timeout(self, event: MarketCandidateEvent) -> ExtractedSignal:
        if self._grok_extract_timeout_sec is None:
            return await self._grok_extract(event)
        return await asyncio.wait_for(
            self._grok_extract(event),
            timeout=self._grok_extract_timeout_sec,
        )

    async def _grok_extract(self, event: MarketCandidateEvent) -> ExtractedSignal:
        state = self.provider_circuit.get("grok")
        if state is not None:
            raise ProviderCircuitOpenError(provider="grok", state=state)

        # Handle transport pinning if client supports it
        reset_pin = getattr(self._grok_client, "reset_pin", None)
        if callable(reset_pin):
            reset_pin()

        try:
            model = await self._grok_client.get_latest_model()
            messages, tools = MarketPromptBuilder.build_search_prompt(
                event=event,
                max_search_results=self._grok_search_max_results,
            )
            narrative = await self._grok_client.chat_complete_with_tools(
                model=model,
                messages=messages,
                tools=tools,
            )
            extraction_messages = MarketPromptBuilder.build_extraction_prompt(narrative)
            raw_json = await self._grok_client.chat_complete(
                model=model,
                messages=extraction_messages,
            )
            parsed = SignalExtractor._parse_signal_payload(raw_json)
            if not SignalExtractor._is_valid_signal(parsed):
                raise ExtractionFailedError("Grok extraction returned invalid signal values")
            return ExtractedSignal(**parsed)
        except Exception as exc:
            self._maybe_open_grok_operator_circuit(exc)
            raise
        finally:
            # Reset pin after the request scope
            reset_pin = getattr(self._grok_client, "reset_pin", None)
            if callable(reset_pin):
                reset_pin()

    def _maybe_open_grok_operator_circuit(self, exc: BaseException) -> None:
        if not bool(settings.grok_disable_on_operator_error):
            return
        if not is_provider_operator_error(exc):
            return
        reason = classify_provider_operator_reason(exc)
        kind = "transient" if isinstance(exc, (GrokBrowserRateLimitError, GrokRateLimitError)) else "operator"
        state = self.provider_circuit.open(
            "grok",
            kind=kind,
            reason=reason,
            detail=str(exc),
        )
        if state is not None:
            logger.error(
                "provider_circuit.opened",
                provider="grok",
                kind=state.kind,
                reason=state.reason,
                retry_after_sec=max(state.retry_at - time.monotonic(), 0.0),
                error=str(exc),
            )


def _merge(gemini: ExtractedSignal, grok: ExtractedSignal) -> ExtractedSignal:
    delta = abs(gemini.predicted_yes_probability - grok.predicted_yes_probability)
    penalty = _penalty(delta)

    gw = gemini.source_quality
    rw = grok.source_quality
    total = gw + rw
    if total == 0.0:
        gw = rw = 0.5
    else:
        gw, rw = gw / total, rw / total

    confidence = gw * gemini.confidence_score + rw * grok.confidence_score
    return ExtractedSignal(
        predicted_yes_probability=round(
            (gemini.predicted_yes_probability + grok.predicted_yes_probability) / 2.0, 4
        ),
        agreement_ratio=round(gw * gemini.agreement_ratio + rw * grok.agreement_ratio, 4),
        source_quality=round(gw * gemini.source_quality + rw * grok.source_quality, 4),
        confidence_score=round(max(0.05, min(0.99, confidence - penalty)), 4),
    )


def _penalty(delta: float) -> float:
    if delta < 0.10:
        return 0.0
    if delta < 0.20:
        return 0.05
    if delta < 0.35:
        return 0.15
    return 0.25


def _log_grok_exception(exc: BaseException, *, timeout_sec: float | None, market_id: str) -> None:
    event, log_fn = _classify_grok_exception(exc)
    log_fn(
        event,
        market_id=market_id,
        error=str(exc),
        timeout_sec=timeout_sec,
    )


def _classify_grok_exception(exc: BaseException) -> tuple[str, Any]:
    if isinstance(exc, ProviderCircuitOpenError):
        return "provider_circuit.hit", logger.info
    if isinstance(exc, TimeoutError | GrokTimeoutError):
        return "dual_extractor.grok_timeout", logger.warning
    if isinstance(exc, ExtractionFailedError):
        return "dual_extractor.grok_invalid_signal", logger.info
    if isinstance(exc, GrokAuthError | GrokRateLimitError):
        return "provider_circuit.opened_source", logger.info
    if isinstance(exc, GrokAPIError) and is_provider_operator_error(exc):
        return "provider_circuit.opened_source", logger.info
    return "dual_extractor.grok_failed", logger.warning
