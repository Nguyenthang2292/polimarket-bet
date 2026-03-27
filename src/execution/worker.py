from __future__ import annotations

import asyncio
import json

from pydantic import ValidationError
import structlog

from src.config import settings
from src.events.schemas import ExecutionResultEvent, TradeDecisionEvent
from src.execution.clob_client import CLOBClient
from src.execution.order_builder import SignedOrderBuilder
from src.execution.quote_resolver import PolymarketQuoteResolver, QuoteResolutionError
from src.execution.trade_executor import TradeExecutor
from src.messaging.sqs import SQSConsumer, SQSPublisher
from src.paper_trading.executor import PaperTradeExecutor
from src.paper_trading.repository import PaperRepository
from src.paper_trading.session import PaperSessionManager

logger = structlog.get_logger()

DEFAULT_POLL_SECONDS = 1.0


class ExecutionWorker:
    def __init__(
        self,
        consumer: SQSConsumer,
        publisher: SQSPublisher,
        quote_resolver: PolymarketQuoteResolver,
        trade_executor: TradeExecutor | PaperTradeExecutor,
    ):
        self.consumer = consumer
        self.publisher = publisher
        self.quote_resolver = quote_resolver
        self.trade_executor = trade_executor

    async def run_once(self) -> int:
        messages = self.consumer.receive()
        processed = 0

        for message in messages:
            body = message.get("Body")
            receipt_handle = message.get("ReceiptHandle")
            if not body or not receipt_handle:
                logger.warning("execution.skip_message_missing_fields", message=message)
                continue

            try:
                decision = TradeDecisionEvent.model_validate_json(body)
            except ValidationError as exc:
                logger.error("execution.invalid_decision_payload", error=str(exc), body=body)
                # Do not delete malformed messages so DLQ/retry policy can handle them.
                continue

            try:
                quote = await self.quote_resolver.resolve(decision)
                result_event = await self.trade_executor.execute_enter(decision, quote)
            except (QuoteResolutionError, Exception) as exc:
                logger.error("execution.quote_resolution_failed", market_id=decision.market_id, error=str(exc))
                result_event = ExecutionResultEvent(
                    market_id=decision.market_id,
                    success=False,
                    error_message=str(exc),
                )

            self.publisher.publish(result_event)
            self.consumer.delete(receipt_handle)
            processed += 1

        return processed


async def run_forever(worker: ExecutionWorker, poll_seconds: float = DEFAULT_POLL_SECONDS) -> None:
    while True:
        await worker.run_once()
        await asyncio.sleep(poll_seconds)


def build_default_worker() -> ExecutionWorker:
    consumer = SQSConsumer(queue_url=settings.sqs_trade_decisions_url)
    publisher = SQSPublisher(queue_url=settings.sqs_execution_results_url)

    quote_resolver = PolymarketQuoteResolver()
    if settings.paper_mode:
        paper_repo = PaperRepository(prefix=settings.dynamodb_table_prefix)
        paper_session_manager = PaperSessionManager(repository=paper_repo)
        paper_session_manager.load_or_create()
        trade_executor: TradeExecutor | PaperTradeExecutor = PaperTradeExecutor(
            repository=paper_repo,
            session_manager=paper_session_manager,
        )
    else:
        order_builder = SignedOrderBuilder(
            host=settings.polymarket_host,
            chain_id=settings.polymarket_chain_id,
            private_key=settings.polymarket_private_key,
            api_key=settings.polymarket_api_key,
            api_secret=settings.polymarket_api_secret,
            api_passphrase=settings.polymarket_api_passphrase,
            signature_type=settings.polymarket_signature_type,
            funder_address=settings.polymarket_funder_address,
        )
        clob_client = CLOBClient(
            host=settings.polymarket_host,
            api_key=settings.polymarket_api_key,
            api_secret=settings.polymarket_api_secret,
            api_passphrase=settings.polymarket_api_passphrase,
            funder_address=settings.polymarket_funder_address,
            dry_run=settings.dry_run,
        )
        trade_executor = TradeExecutor(order_builder=order_builder, clob_client=clob_client)

    return ExecutionWorker(
        consumer=consumer,
        publisher=publisher,
        quote_resolver=quote_resolver,
        trade_executor=trade_executor,
    )


def main() -> None:
    worker = build_default_worker()
    asyncio.run(run_forever(worker))


if __name__ == "__main__":
    main()
