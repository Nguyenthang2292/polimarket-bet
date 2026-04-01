from __future__ import annotations

import asyncio
from typing import Any, Callable

import structlog

from src.config import settings
from src.ingestion.polymarket_client import PolymarketAPIError, PolymarketClient
from src.events.schemas import utc_now
from src.messaging.sqs import SQSPublisher
from src.utils.signal_api_lock import build_default_open_position_counter, evaluate_signal_api_lock

logger = structlog.get_logger()

DEFAULT_CYCLE_SECONDS = 5 * 60
LIVE_STATUS_SOURCE = "ingestion.worker"


def _publish_live_status(
    event_bus: Any | None,
    *,
    engine_state: str,
    scan_state: str,
    grok_status: str = "IDLE",
    gemini_status: str = "IDLE",
) -> None:
    if event_bus is None:
        return

    event_bus.publish(
        "LIVE_STATUS",
        {
            "engine_state": engine_state,
            "scan_state": scan_state,
            "grok_status": grok_status,
            "gemini_status": gemini_status,
            "source": LIVE_STATUS_SOURCE,
            "timestamp": utc_now().isoformat(),
        },
    )


async def run_ingestion_cycle(
    publisher: SQSPublisher,
    client: PolymarketClient | None = None,
    *,
    event_bus: Any | None = None,
    open_position_counter: Callable[[], int] | None = None,
) -> int:
    ingestion_client = client or PolymarketClient()
    lock_state = evaluate_signal_api_lock(counter=open_position_counter)
    if lock_state.locked:
        logger.info(
            "ingestion.signal_api_lock_active",
            open_positions=lock_state.open_positions,
            reason=lock_state.reason,
        )
        _publish_live_status(
            event_bus,
            engine_state="RUNNING",
            scan_state="IDLE",
            grok_status="LOCKED",
            gemini_status="LOCKED",
        )
        return 0

    _publish_live_status(
        event_bus,
        engine_state="RUNNING",
        scan_state="SCANNING",
        grok_status="IDLE",
        gemini_status="IDLE",
    )
    try:
        markets = await ingestion_client.fetch_sports_markets()
    except PolymarketAPIError as exc:
        logger.error("ingestion.cycle_api_error", error=str(exc))
        _publish_live_status(
            event_bus,
            engine_state="RUNNING",
            scan_state="ERROR",
            grok_status="ERROR",
            gemini_status="ERROR",
        )
        return 0

    published = 0
    for market in markets:
        publisher.publish(market)
        published += 1

    logger.info("ingestion.cycle_complete", published=published)
    _publish_live_status(
        event_bus,
        engine_state="RUNNING",
        scan_state="IDLE",
        grok_status="OK",
        gemini_status="OK",
    )
    return published


async def run_forever(
    publisher: SQSPublisher,
    client: PolymarketClient | None = None,
    cycle_seconds: int = DEFAULT_CYCLE_SECONDS,
    *,
    event_bus: Any | None = None,
    open_position_counter: Callable[[], int] | None = None,
) -> None:
    counter = open_position_counter or build_default_open_position_counter()
    while True:
        await run_ingestion_cycle(
            publisher=publisher,
            client=client,
            event_bus=event_bus,
            open_position_counter=counter,
        )
        await asyncio.sleep(cycle_seconds)


def main() -> None:
    publisher = SQSPublisher(queue_url=settings.sqs_market_candidates_url)
    asyncio.run(run_forever(publisher=publisher))


if __name__ == "__main__":
    main()
