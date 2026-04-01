from __future__ import annotations

from contextvars import ContextVar
from decimal import Decimal
import json
from typing import Any, Awaitable, Callable

from src.events.schemas import EnrichedSignalEvent, MarketCandidateEvent, utc_now

from src.enrichment.exceptions import ExtractionFailedError, GrokTimeoutError
from src.enrichment.grok_client import GrokClient
from src.enrichment.prompt_builder import MarketPromptBuilder
from src.enrichment.signal_extractor import SignalExtractor
from src.messaging.sqs import SQSPublisher


_paper_market_id: ContextVar[str | None] = ContextVar("paper_market_id", default=None)


class _PaperApiTelemetryClient:
    def __init__(self, api_name: str, client: Any, event_bus: Any) -> None:
        self._api_name = api_name
        self._client = client
        self._event_bus = event_bus
        self._publish_status("IDLE", message=f"{api_name} ready")

    async def get_latest_model(self, *args: Any, **kwargs: Any) -> Any:
        return await self._call("get_latest_model", self._client.get_latest_model, *args, **kwargs)

    async def chat_complete(self, *args: Any, **kwargs: Any) -> Any:
        return await self._call("chat_complete", self._client.chat_complete, *args, **kwargs)

    async def chat_complete_with_tools(self, *args: Any, **kwargs: Any) -> Any:
        return await self._call("chat_complete_with_tools", self._client.chat_complete_with_tools, *args, **kwargs)

    async def complete(self, *args: Any, **kwargs: Any) -> Any:
        return await self._call("complete", self._client.complete, *args, **kwargs)

    def __getattr__(self, item: str) -> Any:
        return getattr(self._client, item)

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


class EnrichmentService:
    def __init__(
        self,
        grok_client: GrokClient,
        extractor: SignalExtractor,
        publisher: SQSPublisher,
        table: Any | None = None,
        grok_search_max_results: int = 20,
        event_bus: Any | None = None,
    ):
        self.grok_client = grok_client
        self.extractor = extractor
        self.publisher = publisher
        self.table = table
        self.grok_search_max_results = grok_search_max_results
        self._event_bus = event_bus

        if self._event_bus is not None:
            telemetry_grok = _PaperApiTelemetryClient("grok", self.grok_client, self._event_bus)
            self.grok_client = telemetry_grok
            setattr(self.extractor, "grok_client", telemetry_grok)

            gemini_client = getattr(self.extractor, "gemini_client", None)
            if gemini_client is not None:
                telemetry_gemini = _PaperApiTelemetryClient("gemini", gemini_client, self._event_bus)
                setattr(self.extractor, "gemini_client", telemetry_gemini)

    async def enrich_only(self, event: MarketCandidateEvent) -> EnrichedSignalEvent:
        """Enrich market candidate mà KHÔNG publish lên SQS.

        Dùng cho in-process pipeline (GUI livetrade) để tránh round-trip
        qua SQS queue. Toàn bộ logic giống process() nhưng không gọi
        self.publisher.publish().
        """
        token = _paper_market_id.set(event.market_id)
        try:
            model = await self.grok_client.get_latest_model()
            messages, tools = MarketPromptBuilder.build_search_prompt(
                event=event,
                max_search_results=self.grok_search_max_results,
            )
            raw_analysis = await self.grok_client.chat_complete_with_tools(
                model=model,
                messages=messages,
                tools=tools,
            )

            try:
                signal = await self.extractor.extract(raw_analysis=raw_analysis, model=model)
                enriched = EnrichedSignalEvent(
                    market_id=event.market_id,
                    grok_status="success",
                    agreement_ratio=signal.agreement_ratio,
                    confidence_score=signal.confidence_score,
                    source_quality=signal.source_quality,
                    raw_payload_ref=raw_analysis,
                    grok_model=model,
                    raw_analysis=raw_analysis,
                )
            except ExtractionFailedError:
                enriched = EnrichedSignalEvent(
                    market_id=event.market_id,
                    grok_status="error",
                    agreement_ratio=None,
                    confidence_score=None,
                    source_quality=None,
                    raw_payload_ref=raw_analysis,
                    grok_model=model,
                    raw_analysis=raw_analysis,
                )

            self._persist(enriched)
            # NOTE: Không publish SQS — caller xử lý tiếp
            return enriched
        finally:
            _paper_market_id.reset(token)

    async def process(self, event: MarketCandidateEvent) -> EnrichedSignalEvent:
        token = _paper_market_id.set(event.market_id)
        self._publish_paper_log_line(
            level="info",
            message=f"paper enrichment started for {event.market_id}",
            market_id=event.market_id,
        )
        try:
            model = await self.grok_client.get_latest_model()
            messages, tools = MarketPromptBuilder.build_search_prompt(
                event=event,
                max_search_results=self.grok_search_max_results,
            )
            raw_analysis = await self.grok_client.chat_complete_with_tools(
                model=model,
                messages=messages,
                tools=tools,
            )

            try:
                signal = await self.extractor.extract(raw_analysis=raw_analysis, model=model)
                enriched = EnrichedSignalEvent(
                    market_id=event.market_id,
                    grok_status="success",
                    agreement_ratio=signal.agreement_ratio,
                    confidence_score=signal.confidence_score,
                    source_quality=signal.source_quality,
                    raw_payload_ref=raw_analysis,
                    grok_model=model,
                    raw_analysis=raw_analysis,
                )
                summary = "signal enrichment completed"
            except GrokTimeoutError:
                self._publish_paper_log_line(
                    level="error",
                    message=f"paper enrichment timeout for {event.market_id}",
                    market_id=event.market_id,
                )
                raise
            except ExtractionFailedError:
                enriched = EnrichedSignalEvent(
                    market_id=event.market_id,
                    grok_status="error",
                    agreement_ratio=None,
                    confidence_score=None,
                    source_quality=None,
                    raw_payload_ref=raw_analysis,
                    grok_model=model,
                    raw_analysis=raw_analysis,
                )
                summary = "signal extraction failed"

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
        finally:
            _paper_market_id.reset(token)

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
                "grok_status": enriched.grok_status,
                "grok_model": enriched.grok_model,
                "confidence_score": enriched.confidence_score,
                "agreement_ratio": enriched.agreement_ratio,
                "source_quality": enriched.source_quality,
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
