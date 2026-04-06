from __future__ import annotations

import asyncio
from typing import Any, Callable

from pydantic import ValidationError
import structlog

from src.config import settings
from src.db.engine import get_table
from src.enrichment.data_gatherer import DataGatherer
from src.enrichment.enrichment_service import EnrichmentService
from src.enrichment.exceptions import DataGatheringError
from src.enrichment.gemini_text_client import GeminiTextClient
from src.enrichment.grok_client import GrokClient
from src.enrichment.pytrends_adapter import PyTrendsAdapter
from src.enrichment.serp_client import SerpApiClient
from src.enrichment.signal_extractor import SignalExtractor
from src.events.schemas import MarketCandidateEvent
from src.messaging.sqs import SQSConsumer, SQSPublisher
from src.events.schemas import utc_now
from src.utils.signal_api_lock import build_default_open_position_counter, evaluate_signal_api_lock

logger = structlog.get_logger()

DEFAULT_POLL_SECONDS = 30


def _publish_paper_log_line(event_bus: Any | None, *, level: str, message: str, market_id: str | None = None) -> None:
    if event_bus is None:
        return

    event_bus.publish(
        "PAPER_LOG_LINE",
        {
            "level": level,
            "message": message,
            "scope": "paper",
            "market_id": market_id,
            "timestamp": utc_now().isoformat(),
        },
    )


async def run_enrichment_cycle(
    consumer: SQSConsumer,
    service: EnrichmentService,
    event_bus: Any | None = None,
    open_position_counter: Callable[[], int] | None = None,
) -> int:
    messages = consumer.receive()
    processed = 0
    lock_state = evaluate_signal_api_lock(counter=open_position_counter)

    _publish_paper_log_line(event_bus, level="info", message="paper enrichment cycle started")
    if lock_state.locked:
        _publish_paper_log_line(
            event_bus,
            level="info",
            message=(
                f"paper enrichment skipped: {lock_state.reason}; "
                f"deferred_messages={len(messages)}"
            ),
        )
        return 0

    for message in messages:
        body = message.get("Body")
        receipt_handle = message.get("ReceiptHandle")
        if not body or not receipt_handle:
            logger.warning("enrichment.skip_message_missing_fields", message=message)
            _publish_paper_log_line(
                event_bus,
                level="warning",
                message="paper enrichment skipped message with missing fields",
            )
            continue

        try:
            event = MarketCandidateEvent.model_validate_json(body)
        except ValidationError as exc:
            logger.error("enrichment.invalid_event_payload", error=str(exc))
            _publish_paper_log_line(
                event_bus,
                level="error",
                message=f"paper enrichment invalid payload: {exc}",
            )
            continue

        try:
            await service.process(event)
        except DataGatheringError:
            # Keep message in queue for visibility-timeout retry.
            _publish_paper_log_line(
                event_bus,
                level="warning",
                message=f"paper enrichment data gathering failed for {event.market_id}",
                market_id=event.market_id,
            )
            continue
        except Exception as exc:
            # Keep message for retry/DLQ according to queue policy.
            logger.error(
                "enrichment.api_error",
                market_id=event.market_id,
                error=str(exc),
            )
            _publish_paper_log_line(
                event_bus,
                level="error",
                message=f"paper enrichment api error for {event.market_id}: {exc}",
                market_id=event.market_id,
            )
            continue

        consumer.delete(receipt_handle)
        processed += 1
        _publish_paper_log_line(
            event_bus,
            level="info",
            message=f"paper enrichment processed {event.market_id}",
            market_id=event.market_id,
        )

    _publish_paper_log_line(
        event_bus,
        level="info",
        message=f"paper enrichment cycle complete processed={processed}",
    )
    return processed


async def run_forever(
    consumer: SQSConsumer,
    service: EnrichmentService,
    cycle_seconds: int = DEFAULT_POLL_SECONDS,
    event_bus: Any | None = None,
    open_position_counter: Callable[[], int] | None = None,
) -> None:
    counter = open_position_counter or build_default_open_position_counter()
    while True:
        processed = await run_enrichment_cycle(
            consumer=consumer,
            service=service,
            event_bus=event_bus,
            open_position_counter=counter,
        )
        logger.info("enrichment.cycle_complete", processed=processed)
        await asyncio.sleep(cycle_seconds)


def build_default_service(event_bus: Any | None = None) -> EnrichmentService:
    grok_client = GrokClient(
        api_key=settings.grok_api_key,
        base_url=settings.grok_base_url,
        timeout=settings.grok_timeout,
        max_retries=settings.grok_max_retries,
    )

    provider_mesh = None
    if settings.provider_mesh_enabled:
        from src.enrichment.provider_mesh import ProviderMeshFacade

        provider_mesh = ProviderMeshFacade.from_settings(settings)

    gemini_client: Any
    if provider_mesh is not None and provider_mesh.has_gemini_pool():
        gemini_client = provider_mesh.build_gemini_client(cache_namespace="enrichment")
    else:
        if not settings.gemini_text_api_key:
            raise ValueError("GEMINI_TEXT_API_KEY is required for enrichment extraction")
        gemini_client = GeminiTextClient(
            api_key=settings.gemini_text_api_key,
            model=settings.gemini_text_model,
        )

    serp_client: Any
    if provider_mesh is not None and provider_mesh.has_serp_pool():
        serp_client = provider_mesh.build_serp_client()
    else:
        serp_client = SerpApiClient(
            api_key=settings.serpapi_api_key,
            max_results=settings.serpapi_max_results,
            timeout=settings.serpapi_timeout,
        )
    pytrends_adapter = PyTrendsAdapter(
        alpha_api_key=settings.google_trends_alpha_api_key,
        alpha_bearer_token=settings.google_trends_alpha_bearer_token,
    )
    data_gatherer = DataGatherer(
        serp_client=serp_client,
        grok_client=grok_client,
        pytrends_adapter=pytrends_adapter,
        gemini_client=gemini_client,
        grok_search_max_results=settings.grok_search_max_results,
        serp_min_results_for_primary=settings.serpapi_min_results_for_primary,
        serp_min_relevance_for_primary=settings.serpapi_min_relevance_for_primary,
    )
    extractor = SignalExtractor(gemini_client=gemini_client)
    publisher = SQSPublisher(queue_url=settings.sqs_enriched_signals_url)
    table = get_table("external_signals")

    return EnrichmentService(
        data_gatherer=data_gatherer,
        extractor=extractor,
        publisher=publisher,
        table=table,
        event_bus=event_bus,
    )


def main(event_bus: Any | None = None) -> None:
    consumer = SQSConsumer(queue_url=settings.sqs_market_candidates_url)
    service = build_default_service(event_bus=event_bus)
    asyncio.run(run_forever(consumer=consumer, service=service, event_bus=event_bus))


if __name__ == "__main__":
    main()
