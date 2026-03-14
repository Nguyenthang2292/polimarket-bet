from __future__ import annotations

from decimal import Decimal
import json
from typing import Any

from src.enrichment.exceptions import ExtractionFailedError, GrokTimeoutError
from src.enrichment.grok_client import GrokClient
from src.enrichment.prompt_builder import MarketPromptBuilder
from src.enrichment.signal_extractor import SignalExtractor
from src.events.schemas import EnrichedSignalEvent, MarketCandidateEvent
from src.messaging.sqs import SQSPublisher


class EnrichmentService:
    def __init__(
        self,
        grok_client: GrokClient,
        extractor: SignalExtractor,
        publisher: SQSPublisher,
        table: Any | None = None,
        grok_search_max_results: int = 20,
    ):
        self.grok_client = grok_client
        self.extractor = extractor
        self.publisher = publisher
        self.table = table
        self.grok_search_max_results = grok_search_max_results

    async def process(self, event: MarketCandidateEvent) -> EnrichedSignalEvent:
        model = await self.grok_client.get_latest_model()
        messages, search_parameters = MarketPromptBuilder.build_search_prompt(
            event=event,
            max_search_results=self.grok_search_max_results,
        )
        raw_analysis = await self.grok_client.chat_complete(
            model=model,
            messages=messages,
            search_parameters=search_parameters,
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
        except GrokTimeoutError:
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

        self._persist(enriched)
        self.publisher.publish(enriched)
        return enriched

    def _persist(self, event: EnrichedSignalEvent) -> None:
        if self.table is None:
            return

        item = json.loads(event.model_dump_json(), parse_float=Decimal)
        item["pk"] = f"MARKET#{event.market_id}"
        item["sk"] = f"SIGNAL#{event.created_at.isoformat()}"
        self.table.put_item(Item=item)
