from __future__ import annotations

import re
import time
from dataclasses import dataclass

import structlog

from src.enrichment.provider_circuit import ProviderCircuitBreaker
from src.events.schemas import EnrichedSignalEvent, MarketCandidateEvent
from src.sentiment.sentiment_data_gatherer import SentimentDataGatherer, SentimentGatheredData
from src.sentiment.sentiment_signal_extractor import SentimentSignalExtractor, SentimentSignalResult

logger = structlog.get_logger()


@dataclass(frozen=True)
class _CacheEntry:
    payload: EnrichedSignalEvent
    expires_at: float


class SentimentEnrichmentService:
    def __init__(
        self,
        data_gatherer: SentimentDataGatherer,
        extractor: SentimentSignalExtractor,
        provider_circuit: ProviderCircuitBreaker | None = None,
        signal_cache_ttl_sec: float = 300.0,
    ) -> None:
        self.data_gatherer = data_gatherer
        self.extractor = extractor
        self.provider_circuit = provider_circuit or ProviderCircuitBreaker(operator_ttl_sec=0)
        self._signal_cache_ttl = max(float(signal_cache_ttl_sec), 0.0)
        self._signal_cache: dict[str, _CacheEntry] = {}

    async def astart(self) -> None:
        await self.data_gatherer.astart()

    async def aclose(self) -> None:
        await self.data_gatherer.aclose()

    async def enrich_only(self, event: MarketCandidateEvent) -> EnrichedSignalEvent:
        cached = self._get_cached_signal(event.market_id)
        if cached is not None:
            return cached

        market_question = self._market_question(event)
        keywords = self._extract_keywords(market_question)

        try:
            gathered = await self.data_gatherer.gather(market_question, keywords)
            result = await self.extractor.extract(
                market_question=market_question,
                implied_prob_yes=float(event.implied_prob_yes),
                raw_texts=gathered.raw_texts,
            )
        except Exception as exc:
            logger.warning("sentiment.enrich_failed", market_id=event.market_id, error=str(exc))
            return self._make_error_event(event.market_id, reason=str(exc))

        enriched = self._map_result(event.market_id, gathered, result)
        self._maybe_store_cached_signal(enriched)
        return enriched

    def _map_result(
        self,
        market_id: str,
        gathered: SentimentGatheredData,
        result: SentimentSignalResult,
    ) -> EnrichedSignalEvent:
        source_quality = None
        if result.source_count > 0:
            source_quality = min(result.source_count / 20.0, 1.0)
        if result.enrichment_status != "success" or result.predicted_yes_probability is None or result.confidence_score is None:
            # "degraded": có data từ fallback sources (Reddit+RSS) nhưng thiếu Twitter hoặc
            #             Gemini/Comprehend partial fail — signal có thể vẫn có giá trị
            # "failed": không thu thập được data nào (0 sources), signal hoàn toàn vô dụng
            effective_status = "degraded" if gathered.fallback_used and result.source_count > 0 else "failed"
            return EnrichedSignalEvent(
                market_id=market_id,
                enrichment_status=effective_status,
                enrichment_source="sentiment",
                agreement_ratio=result.bullish_ratio,
                confidence_score=None,
                predicted_yes_probability=None,
                source_quality=source_quality,
                raw_analysis=result.raw_analysis,
                degraded=True,
                missing_sources=[source for source, count in gathered.source_counts.items() if count == 0],
                penalty_applied=0.0,
                fallback_used=True,
            )

        return EnrichedSignalEvent(
            market_id=market_id,
            enrichment_status="success",
            enrichment_source="sentiment",
            agreement_ratio=result.bullish_ratio,
            confidence_score=result.confidence_score,
            predicted_yes_probability=result.predicted_yes_probability,
            source_quality=source_quality,
            raw_analysis=result.raw_analysis,
            degraded=gathered.degraded or result.fallback_used,
            missing_sources=[source for source, count in gathered.source_counts.items() if count == 0],
            penalty_applied=0.0,
            fallback_used=gathered.fallback_used or result.fallback_used,
        )

    def _get_cached_signal(self, market_id: str) -> EnrichedSignalEvent | None:
        if self._signal_cache_ttl <= 0:
            return None
        entry = self._signal_cache.get(market_id)
        if entry is None:
            return None
        if time.monotonic() >= entry.expires_at:
            self._signal_cache.pop(market_id, None)
            return None
        return entry.payload

    def _maybe_store_cached_signal(self, enriched: EnrichedSignalEvent) -> None:
        if self._signal_cache_ttl <= 0:
            return
        if enriched.enrichment_status != "success":
            return
        self._signal_cache[enriched.market_id] = _CacheEntry(
            payload=enriched,
            expires_at=time.monotonic() + self._signal_cache_ttl,
        )

    def _make_error_event(self, market_id: str, *, reason: str) -> EnrichedSignalEvent:
        return EnrichedSignalEvent(
            market_id=market_id,
            enrichment_status="failed",
            enrichment_source="sentiment",
            agreement_ratio=None,
            confidence_score=None,
            predicted_yes_probability=None,
            source_quality=None,
            raw_analysis=reason,
            degraded=True,
            missing_sources=["sentiment"],
            penalty_applied=0.0,
            fallback_used=True,
        )

    @staticmethod
    def _market_question(event: MarketCandidateEvent) -> str:
        return str(event.market_question or event.market_title or event.event_title or event.market_id).strip()

    @staticmethod
    def _extract_keywords(question: str) -> list[str]:
        phrases = re.findall(r"(?:[A-Z][\w.&'-]*(?:\s+[A-Z][\w.&'-]*)+)", question)
        if phrases:
            return list(dict.fromkeys(phrases))
        tokens = [token for token in re.findall(r"[A-Za-z0-9][A-Za-z0-9'&.-]+", question) if len(token) >= 4]
        return list(dict.fromkeys(tokens[:6]))