from __future__ import annotations

import asyncio

import structlog

from src.config import settings
from src.ingestion.polymarket_client import PolymarketAPIError, PolymarketClient
from src.messaging.sqs import SQSPublisher

logger = structlog.get_logger()

DEFAULT_CYCLE_SECONDS = 5 * 60


async def run_ingestion_cycle(
    publisher: SQSPublisher,
    client: PolymarketClient | None = None,
) -> int:
    ingestion_client = client or PolymarketClient()
    try:
        markets = await ingestion_client.fetch_sports_markets()
    except PolymarketAPIError as exc:
        logger.error("ingestion.cycle_api_error", error=str(exc))
        return 0

    published = 0
    for market in markets:
        publisher.publish(market)
        published += 1

    logger.info("ingestion.cycle_complete", published=published)
    return published


async def run_forever(
    publisher: SQSPublisher,
    client: PolymarketClient | None = None,
    cycle_seconds: int = DEFAULT_CYCLE_SECONDS,
) -> None:
    while True:
        await run_ingestion_cycle(publisher=publisher, client=client)
        await asyncio.sleep(cycle_seconds)


def main() -> None:
    publisher = SQSPublisher(queue_url=settings.sqs_market_candidates_url)
    asyncio.run(run_forever(publisher=publisher))


if __name__ == "__main__":
    main()

