from __future__ import annotations

import asyncio

import structlog

from src.enrichment.data_gatherer import GatheredData
from src.enrichment.exceptions import (
    ExtractionFailedError,
    GrokAPIError,
    GrokAuthError,
    GrokRateLimitError,
    GrokTimeoutError,
)
from src.enrichment.grok_client import GrokClient
from src.enrichment.prompt_builder import MarketPromptBuilder
from src.enrichment.provider_mesh.models import DegradeMetadata
from src.enrichment.signal_extractor import ExtractedSignal, SignalExtractor
from src.events.schemas import MarketCandidateEvent

logger = structlog.get_logger()
DEFAULT_GROK_EXTRACT_TIMEOUT_SEC = 45.0
GROK_MISSING_PENALTY = 0.08
_GROK_OPERATOR_ERROR_MARKERS = (
    "billing",
    "balance",
    "credit",
    "credits",
    "exhausted",
    "insufficient",
    "payment",
    "quota",
    "rate limit",
    "spend limit",
)


class DualSignalExtractor:
    def __init__(
        self,
        gemini_extractor: SignalExtractor,
        grok_client: GrokClient,
        grok_search_max_results: int = 20,
        grok_extract_timeout_sec: float | None = DEFAULT_GROK_EXTRACT_TIMEOUT_SEC,
    ) -> None:
        self._gemini = gemini_extractor
        self._grok_client = grok_client
        self._grok_search_max_results = grok_search_max_results
        if grok_extract_timeout_sec is None:
            self._grok_extract_timeout_sec = None
        else:
            timeout = float(grok_extract_timeout_sec)
            self._grok_extract_timeout_sec = timeout if timeout > 0 else None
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
        gemini_result, grok_result = await asyncio.gather(
            self._gemini.extract(gathered_data, event),
            self._grok_extract_with_timeout(event),
            return_exceptions=True,
        )
        if isinstance(gemini_result, BaseException):
            raise gemini_result
        if isinstance(grok_result, BaseException):
            log_event, log_fn = _classify_grok_exception(grok_result)
            log_fn(
                log_event,
                market_id=event.market_id,
                error=str(grok_result),
                timeout_sec=self._grok_extract_timeout_sec,
            )
            self.last_metadata = DegradeMetadata(
                degraded=True,
                missing_sources=("grok",),
                penalty_applied=GROK_MISSING_PENALTY,
                fallback_used=True,
            )
            return gemini_result
        self.last_metadata = DegradeMetadata()
        return _merge(gemini_result, grok_result)

    async def _grok_extract_with_timeout(self, event: MarketCandidateEvent) -> ExtractedSignal:
        if self._grok_extract_timeout_sec is None:
            return await self._grok_extract(event)
        return await asyncio.wait_for(
            self._grok_extract(event),
            timeout=self._grok_extract_timeout_sec,
        )

    async def _grok_extract(self, event: MarketCandidateEvent) -> ExtractedSignal:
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


def _classify_grok_exception(exc: BaseException):
    if isinstance(exc, TimeoutError | GrokTimeoutError):
        return "dual_extractor.grok_timeout", logger.warning
    if isinstance(exc, ExtractionFailedError):
        return "dual_extractor.grok_invalid_signal", logger.info
    if isinstance(exc, GrokAuthError | GrokRateLimitError):
        return "dual_extractor.grok_operator_error", logger.error
    if isinstance(exc, GrokAPIError) and _looks_like_operator_grok_error(exc):
        return "dual_extractor.grok_operator_error", logger.error
    return "dual_extractor.grok_failed", logger.warning


def _looks_like_operator_grok_error(exc: BaseException) -> bool:
    text = str(exc).lower()
    return any(marker in text for marker in _GROK_OPERATOR_ERROR_MARKERS)

