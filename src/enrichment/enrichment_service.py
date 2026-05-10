from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass
from decimal import Decimal
import json
import time
from typing import Any, Awaitable, Callable

import structlog

from src.enrichment.call_telemetry import reset_call_source, set_call_source
from src.enrichment.data_gatherer import DataGatherer, GatheredData
from src.enrichment.exceptions import DataGatheringError, ExtractionFailedError
from src.enrichment.provider_circuit import (
    ProviderCircuitBreaker,
    ProviderCircuitState,
)
from src.enrichment.provider_mesh.models import DegradeMetadata
from src.enrichment.protocols import EnrichmentExtractorLike
from src.events.schemas import EnrichedSignalEvent, MarketCandidateEvent, utc_now
from src.messaging.sqs import SQSPublisher


_paper_market_id: ContextVar[str | None] = ContextVar("paper_market_id", default=None)
logger = structlog.get_logger()


@dataclass(frozen=True)
class _EnrichmentBackoffState:
    retry_at: float
    reason: str
    detail: str | None = None


class _PaperApiTelemetryClient:
    def __init__(self, api_name: str, client: Any, event_bus: Any) -> None:
        self._api_name = api_name
        self._client = client
        self._event_bus = event_bus
        self._publish_status("IDLE", message=f"{api_name} ready")

    async def astart(self) -> None:
        if hasattr(self._client, "astart") and callable(self._client.astart):
            await self._client.astart()

    async def aclose(self) -> None:
        if hasattr(self._client, "aclose") and callable(self._client.aclose):
            await self._client.aclose()

    async def gather(self, *args: Any, **kwargs: Any) -> Any:
        return await self._call("gather", self._client.gather, *args, **kwargs)

    async def extract(self, *args: Any, **kwargs: Any) -> Any:
        return await self._call("extract", self._client.extract, *args, **kwargs)

    async def complete(self, *args: Any, **kwargs: Any) -> Any:
        return await self._call("complete", self._client.complete, *args, **kwargs)

    async def complete_with_search(self, *args: Any, **kwargs: Any) -> Any:
        return await self._call("complete_with_search", self._client.complete_with_search, *args, **kwargs)

    def __getattr__(self, item: str) -> Any:
        return getattr(self._client, item)

    @property
    def lifecycle_identity(self) -> Any:
        return _lifecycle_identity(self._client)

    async def _call(
        self,
        method_name: str,
        func: Callable[..., Awaitable[Any]],
        *args: Any,
        **kwargs: Any,
    ) -> Any:
        self._publish_status("RUNNING", message=f"{self._api_name}.{method_name} running")
        try:
            result = await func(*args, **kwargs)
        except Exception as exc:
            self._publish_status("ERROR", message=str(exc))
            raise
        self._publish_status("OK", message=f"{self._api_name}.{method_name} ok")
        return result

    def _publish_status(self, status: str, message: str | None = None) -> None:
        self._event_bus.publish(
            "PAPER_API_STATUS",
            {
                "api": self._api_name,
                "status": status,
                "message": message,
                "market_id": _paper_market_id.get(),
                "updated_at": utc_now().isoformat(),
            },
        )


def _lifecycle_identity(client: Any) -> Any:
    if isinstance(client, _PaperApiTelemetryClient):
        return client.lifecycle_identity
    return client


class EnrichmentService:
    def __init__(
        self,
        data_gatherer: DataGatherer,
        extractor: EnrichmentExtractorLike,
        publisher: Any,
        table: Any | None = None,
        event_bus: Any | None = None,
        signal_cache_ttl_sec: float = 300.0,
        enrichment_backoff_ttl_sec: float = 120.0,
        provider_circuit: ProviderCircuitBreaker | None = None,
    ):
        self.data_gatherer: Any = data_gatherer
        self.extractor = extractor
        self.publisher: Any = publisher
        self.table = table
        self._event_bus = event_bus
        self.provider_circuit = provider_circuit or ProviderCircuitBreaker(operator_ttl_sec=0)
        self._signal_cache_ttl = max(float(signal_cache_ttl_sec), 0.0)
        self._signal_cache: dict[str, tuple[dict[str, Any], float]] = {}
        self._enrichment_backoff_ttl = max(float(enrichment_backoff_ttl_sec), 0.0)
        self._enrichment_backoff: dict[str, _EnrichmentBackoffState] = {}

        if self._event_bus is not None:
            gatherer_gemini = getattr(self.data_gatherer, "gemini_client", None)
            if gatherer_gemini is not None:
                telemetry_gemini = _PaperApiTelemetryClient("gemini", gatherer_gemini, self._event_bus)
                setattr(self.data_gatherer, "gemini_client", telemetry_gemini)
            self.data_gatherer = _PaperApiTelemetryClient("data_gatherer", self.data_gatherer, self._event_bus)
            gemini_client = getattr(self.extractor, "gemini_client", None)
            if gemini_client is not None:
                telemetry_gemini = _PaperApiTelemetryClient("gemini", gemini_client, self._event_bus)
                setattr(self.extractor, "gemini_client", telemetry_gemini)

    async def astart(self) -> None:
        """Start all underlying clients and providers."""
        clients = self._get_unique_clients()
        for client in clients:
            astart = getattr(client, "astart", None)
            if callable(astart):
                await astart()

    async def aclose(self) -> None:
        """Close all underlying clients and providers."""
        clients = self._get_unique_clients()
        for client in clients:
            aclose = getattr(client, "aclose", None)
            if callable(aclose):
                await aclose()

    def _get_unique_clients(self) -> list[Any]:
        # Gather all possible clients from gatherer and extractor
        raw_clients = []

        # DataGatherer clients
        raw_clients.append(self.data_gatherer)
        if hasattr(self.data_gatherer, "grok_client"):
            raw_clients.append(self.data_gatherer.grok_client)
        if hasattr(self.data_gatherer, "gemini_client"):
            raw_clients.append(self.data_gatherer.gemini_client)
        if hasattr(self.data_gatherer, "serp_client"):
            raw_clients.append(self.data_gatherer.serp_client)

        # Extractor clients
        raw_clients.append(self.extractor)
        if hasattr(self.extractor, "gemini_client"):
            raw_clients.append(self.extractor.gemini_client)
        if hasattr(self.extractor, "_grok_client"):  # DualSignalExtractor uses _grok_client
            raw_clients.append(self.extractor._grok_client)
        if hasattr(self.extractor, "gemini_extractor"):
            raw_clients.append(self.extractor.gemini_extractor)

        # Deduplicate by object id to avoid starting/closing the same client twice
        unique_clients = []
        seen_ids = set()
        for client in raw_clients:
            if client is not None:
                cid = id(_lifecycle_identity(client))
                if cid not in seen_ids:
                    unique_clients.append(client)
                    seen_ids.add(cid)
        return unique_clients

    async def enrich_only(self, event: MarketCandidateEvent, call_source: str = "unspecified") -> EnrichedSignalEvent:
        token = _paper_market_id.set(event.market_id)
        source_token = set_call_source(call_source)
        try:
            cached = self._get_cached_signal(event.market_id)
            if cached is not None:
                return cached

            backoff = self._get_enrichment_backoff(event.market_id)
            if backoff is not None:
                return self._make_backoff_error_event(event.market_id, backoff)

            circuit_preflight = self._make_provider_circuit_preflight_error(event.market_id)
            if circuit_preflight is not None:
                return circuit_preflight

            try:
                gathered = await self.data_gatherer.gather(event)
                enriched = await self._build_enriched_event(event=event, gathered=gathered)
            except Exception as exc:
                self._store_enrichment_backoff(
                    event.market_id,
                    reason="exception",
                    detail=f"{type(exc).__name__}: {exc}",
                )
                raise

            self._persist(enriched)
            self._maybe_store_cached_signal(enriched)
            reason = self._non_clean_reason(enriched)
            if reason is not None:
                self._store_enrichment_backoff(
                    event.market_id,
                    reason=reason,
                    detail=self._non_clean_detail(enriched),
                )
            return enriched
        finally:
            reset_call_source(source_token)
            _paper_market_id.reset(token)

    def _get_cached_signal(self, market_id: str) -> EnrichedSignalEvent | None:
        if self._signal_cache_ttl <= 0:
            logger.info("enrich_only.cache_miss", market_id=market_id, reason="disabled")
            return None

        cached = self._signal_cache.get(market_id)
        if cached is None:
            logger.info("enrich_only.cache_miss", market_id=market_id, reason="not_found")
            return None

        payload, expires_at = cached
        if time.monotonic() >= expires_at:
            self._signal_cache.pop(market_id, None)
            logger.info("enrich_only.cache_expired", market_id=market_id)
            logger.info("enrich_only.cache_miss", market_id=market_id, reason="expired")
            return None

        logger.info("enrich_only.cache_hit", market_id=market_id)
        return EnrichedSignalEvent(**payload)

    def _maybe_store_cached_signal(self, enriched: EnrichedSignalEvent) -> None:
        if self._signal_cache_ttl <= 0:
            return
        if not self._is_cacheable_signal(enriched):
            return

        self._signal_cache[enriched.market_id] = (
            enriched.model_dump(mode="python"),
            time.monotonic() + self._signal_cache_ttl,
        )
        logger.info("enrich_only.cache_store", market_id=enriched.market_id, ttl_sec=self._signal_cache_ttl)

    @staticmethod
    def _is_cacheable_signal(enriched: EnrichedSignalEvent) -> bool:
        return (
            enriched.enrichment_status == "success"
            and not enriched.degraded
            and not enriched.fallback_used
            and enriched.penalty_applied <= 0.0
        )

    def _get_enrichment_backoff(self, market_id: str) -> _EnrichmentBackoffState | None:
        if self._enrichment_backoff_ttl <= 0:
            return None
        state = self._enrichment_backoff.get(market_id)
        if state is None:
            return None
        if time.monotonic() >= state.retry_at:
            self._enrichment_backoff.pop(market_id, None)
            logger.info("enrich_only.backoff_expired", market_id=market_id, reason=state.reason)
            return None
        return state

    def _store_enrichment_backoff(self, market_id: str, *, reason: str, detail: str | None = None) -> None:
        if self._enrichment_backoff_ttl <= 0:
            return
        self._enrichment_backoff[market_id] = _EnrichmentBackoffState(
            retry_at=time.monotonic() + self._enrichment_backoff_ttl,
            reason=reason,
            detail=detail,
        )
        logger.info(
            "enrich_only.backoff_stored",
            market_id=market_id,
            ttl_sec=self._enrichment_backoff_ttl,
            reason=reason,
            detail=detail,
        )

    @staticmethod
    def _non_clean_reason(enriched: EnrichedSignalEvent) -> str | None:
        if EnrichmentService._is_cacheable_signal(enriched):
            return None
        if enriched.enrichment_status in {"error", "failed", "degraded"}:
            return "error_status"
        if enriched.degraded:
            return "degraded"
        if enriched.fallback_used:
            return "fallback"
        if enriched.penalty_applied > 0:
            return "penalty"
        return "non_clean"

    @staticmethod
    def _non_clean_detail(enriched: EnrichedSignalEvent) -> str:
        return (
            f"status={enriched.enrichment_status}; "
            f"degraded={enriched.degraded}; "
            f"fallback_used={enriched.fallback_used}; "
            f"penalty_applied={enriched.penalty_applied}; "
            f"missing_sources={','.join(enriched.missing_sources)}"
        )

    def _make_backoff_error_event(self, market_id: str, state: _EnrichmentBackoffState) -> EnrichedSignalEvent:
        retry_after_sec = max(state.retry_at - time.monotonic(), 0.0)
        logger.info(
            "enrich_only.backoff_hit",
            market_id=market_id,
            reason=state.reason,
            retry_after_sec=retry_after_sec,
        )
        return EnrichedSignalEvent(
            market_id=market_id,
            enrichment_status="error",
            enrichment_source=None,
            agreement_ratio=None,
            confidence_score=None,
            predicted_yes_probability=None,
            source_quality=None,
            raw_payload_ref=None,
            raw_analysis=(
                f"enrichment backoff active; reason={state.reason}; "
                f"retry_after_sec={retry_after_sec:.1f}; detail={state.detail or ''}"
            ),
            degraded=True,
            missing_sources=["enrichment_backoff"],
            penalty_applied=0.0,
            fallback_used=True,
        )

    def _make_provider_circuit_preflight_error(self, market_id: str) -> EnrichedSignalEvent | None:
        grok_state = self.provider_circuit.get("grok")
        gemini_state = self.provider_circuit.get("gemini")
        if grok_state is None or gemini_state is None:
            return None

        logger.info(
            "enrich_only.provider_circuit_preflight_blocked",
            market_id=market_id,
            grok_reason=grok_state.reason,
            gemini_reason=gemini_state.reason,
        )
        return self._make_provider_circuit_error_event(
            market_id=market_id,
            grok_state=grok_state,
            gemini_state=gemini_state,
        )

    def _make_provider_circuit_error_event(
        self,
        *,
        market_id: str,
        grok_state: ProviderCircuitState,
        gemini_state: ProviderCircuitState,
    ) -> EnrichedSignalEvent:
        grok_retry_after_sec = self.provider_circuit.retry_after_sec("grok")
        gemini_retry_after_sec = self.provider_circuit.retry_after_sec("gemini")
        return EnrichedSignalEvent(
            market_id=market_id,
            enrichment_status="error",
            enrichment_source=None,
            agreement_ratio=None,
            confidence_score=None,
            predicted_yes_probability=None,
            source_quality=None,
            raw_payload_ref=None,
            raw_analysis=(
                "provider circuits active; "
                f"grok={grok_state.reason} retry_after={grok_retry_after_sec or 0.0:.1f}s; "
                f"gemini={gemini_state.reason} retry_after={gemini_retry_after_sec or 0.0:.1f}s"
            ),
            degraded=True,
            missing_sources=["grok_operator_circuit", "gemini_operator_circuit"],
            penalty_applied=0.0,
            fallback_used=True,
        )

    async def process(self, event: MarketCandidateEvent) -> EnrichedSignalEvent:
        token = _paper_market_id.set(event.market_id)
        self._publish_paper_log_line(
            level="info",
            message=f"paper enrichment started for {event.market_id}",
            market_id=event.market_id,
        )
        try:
            gathered = await self.data_gatherer.gather(event)
            enriched = await self._build_enriched_event(event=event, gathered=gathered)
            summary = "signal enrichment completed" if enriched.enrichment_status == "success" else "signal extraction failed"

            self._persist(enriched)
            self.publisher.publish(enriched)
            self._publish_paper_signal_event(
                enriched=enriched,
                phase="ENRICHED",
                summary=summary,
            )
            self._publish_paper_log_line(
                level="info",
                message=f"paper enrichment completed for {event.market_id}: {summary}",
                market_id=event.market_id,
            )
            return enriched
        except DataGatheringError:
            self._publish_paper_log_line(
                level="error",
                message=f"paper enrichment data gathering failed for {event.market_id}",
                market_id=event.market_id,
            )
            raise
        finally:
            _paper_market_id.reset(token)

    async def _build_enriched_event(
        self,
        *,
        event: MarketCandidateEvent,
        gathered: GatheredData,
    ) -> EnrichedSignalEvent:
        raw_payload_ref = self._build_raw_payload_ref(gathered)
        raw_analysis = gathered.narrative

        try:
            signal = await self.extractor.extract(gathered_data=gathered, event=event)
            extractor_meta = self._read_extractor_metadata()
            missing_sources = self._merge_missing_sources(gathered.missing_sources, extractor_meta.missing_sources)
            penalty_applied = gathered.penalty_applied + extractor_meta.penalty_applied
            confidence_score = signal.confidence_score
            if penalty_applied > 0:
                confidence_score = max(0.05, min(0.99, confidence_score - penalty_applied))
            return EnrichedSignalEvent(
                market_id=event.market_id,
                enrichment_status="success",
                enrichment_source=gathered.source_used,
                agreement_ratio=signal.agreement_ratio,
                confidence_score=confidence_score,
                predicted_yes_probability=signal.predicted_yes_probability,
                source_quality=signal.source_quality,
                raw_payload_ref=raw_payload_ref,
                raw_analysis=raw_analysis,
                degraded=gathered.degraded or extractor_meta.degraded,
                missing_sources=missing_sources,
                penalty_applied=penalty_applied,
                fallback_used=gathered.fallback_used or extractor_meta.fallback_used,
            )
        except ExtractionFailedError:
            extractor_meta = self._read_extractor_metadata()
            return EnrichedSignalEvent(
                market_id=event.market_id,
                enrichment_status="error",
                enrichment_source=gathered.source_used,
                agreement_ratio=None,
                confidence_score=None,
                predicted_yes_probability=None,
                source_quality=None,
                raw_payload_ref=raw_payload_ref,
                raw_analysis=raw_analysis,
                degraded=gathered.degraded or extractor_meta.degraded,
                missing_sources=self._merge_missing_sources(gathered.missing_sources, extractor_meta.missing_sources),
                penalty_applied=gathered.penalty_applied + extractor_meta.penalty_applied,
                fallback_used=gathered.fallback_used or extractor_meta.fallback_used,
            )

    def _read_extractor_metadata(self) -> DegradeMetadata:
        metadata = getattr(self.extractor, "last_metadata", None)
        if isinstance(metadata, DegradeMetadata):
            return metadata
        return DegradeMetadata()

    @staticmethod
    def _merge_missing_sources(first: list[str] | tuple[str, ...], second: tuple[str, ...]) -> list[str]:
        merged: list[str] = []
        for source in [*first, *second]:
            if source and source not in merged:
                merged.append(source)
        return merged

    @staticmethod
    def _build_raw_payload_ref(gathered: GatheredData) -> str | None:
        if gathered.narrative:
            return gathered.narrative
        if gathered.serp_results:
            return "\n".join(
                f"{item.title} | {item.source} | {item.link} | {item.snippet}" for item in gathered.serp_results
            )
        if not gathered.trend_context.is_empty:
            return gathered.trend_context.summary
        return None

    def _persist(self, event: EnrichedSignalEvent) -> None:
        if self.table is None:
            return

        item = json.loads(event.model_dump_json(), parse_float=Decimal)
        item["pk"] = f"MARKET#{event.market_id}"
        item["sk"] = f"SIGNAL#{event.created_at.isoformat()}"
        self.table.put_item(Item=item)

    def _publish_paper_signal_event(
        self,
        *,
        enriched: EnrichedSignalEvent,
        phase: str,
        summary: str,
    ) -> None:
        if self._event_bus is None:
            return

        self._event_bus.publish(
            "PAPER_SIGNAL_EVENT",
            {
                "market_id": enriched.market_id,
                "phase": phase,
                "action": None,
                "side": None,
                "stake_usdc": None,
                "profile": None,
                "sizing_mode": None,
                "enrichment_status": enriched.enrichment_status,
                "enrichment_source": enriched.enrichment_source,
                "confidence_score": enriched.confidence_score,
                "predicted_yes_probability": enriched.predicted_yes_probability,
                "agreement_ratio": enriched.agreement_ratio,
                "source_quality": enriched.source_quality,
                "degraded": enriched.degraded,
                "missing_sources": list(enriched.missing_sources),
                "penalty_applied": enriched.penalty_applied,
                "fallback_used": enriched.fallback_used,
                "reasons": [],
                "summary": summary,
                "timestamp": utc_now().isoformat(),
            },
        )

    def _publish_paper_log_line(self, *, level: str, message: str, market_id: str | None = None) -> None:
        if self._event_bus is None:
            return

        self._event_bus.publish(
            "PAPER_LOG_LINE",
            {
                "level": level,
                "message": message,
                "scope": "paper",
                "market_id": market_id,
                "timestamp": utc_now().isoformat(),
            },
        )
