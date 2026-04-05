from __future__ import annotations

import asyncio
from typing import Any, Protocol

from pydantic import ValidationError
import structlog

from src.config import settings
from src.enrichment.gemini_text_client import GeminiTextClient
from src.events.schemas import ExecutionResultEvent, TradeDecisionEvent, utc_now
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


class IChingFilterLike(Protocol):
    async def check_candidate(self, market_id: str) -> bool: ...


class _NullEventBus:
    def publish(self, event_type: str, payload: Any = None) -> None:
        _ = (event_type, payload)
        return None


class ExecutionWorker:
    def __init__(
        self,
        consumer: SQSConsumer,
        publisher: SQSPublisher,
        quote_resolver: PolymarketQuoteResolver,
        trade_executor: TradeExecutor | PaperTradeExecutor,
        iching_filter: IChingFilterLike | None = None,
        event_bus: Any | None = None,
    ):
        self.consumer = consumer
        self.publisher = publisher
        self.quote_resolver = quote_resolver
        self.trade_executor = trade_executor
        self.iching_filter = iching_filter
        self.event_bus = event_bus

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

            if decision.action == "ENTER" and self.iching_filter is not None:
                try:
                    iching_approved = await self.iching_filter.check_candidate(decision.market_id)
                except Exception as exc:
                    logger.error("execution.iching_filter_failed", market_id=decision.market_id, error=str(exc))
                    iching_approved = False

                if not iching_approved:
                    result_event = ExecutionResultEvent(
                        market_id=decision.market_id,
                        success=False,
                        error_message="blocked by I-Ching filter",
                    )
                    self.publisher.publish(result_event)
                    self._publish_live_signal_event(
                        decision=decision,
                        result=result_event,
                        phase="BLOCKED",
                        summary="blocked by I-Ching filter",
                    )
                    self.consumer.delete(receipt_handle)
                    processed += 1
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
            self._publish_live_signal_event(
                decision=decision,
                result=result_event,
                phase=_resolve_live_phase(result_event),
                summary=_resolve_live_summary(result_event),
            )
            self.consumer.delete(receipt_handle)
            processed += 1

        return processed

    def _publish_live_signal_event(
        self,
        *,
        decision: TradeDecisionEvent,
        result: ExecutionResultEvent,
        phase: str,
        summary: str,
    ) -> None:
        if self.event_bus is None:
            return
        if isinstance(self.trade_executor, PaperTradeExecutor):
            return

        self.event_bus.publish(
            "LIVE_SIGNAL_EVENT",
            {
                "market_id": decision.market_id,
                "phase": str(phase).upper(),
                "action": decision.action,
                "side": decision.side,
                "stake_usdc": decision.stake_usdc,
                "profile": decision.profile,
                "sizing_mode": decision.sizing_mode,
                "reasons": list(decision.reasons),
                "summary": summary,
                "success": result.success,
                "order_id": result.order_id,
                "order_status": result.order_status,
                "error_message": result.error_message,
                "source": "execution.worker",
                "timestamp": utc_now().isoformat(),
            },
        )


def _resolve_live_phase(result: ExecutionResultEvent) -> str:
    if not result.success:
        return "ERROR"
    status = str(result.order_status or "").strip().upper()
    if status == "LIVE":
        return "EXECUTED"
    if status in {"MATCHED", "MINED"}:
        return "FILLED"
    return "ACCEPTED"


def _resolve_live_summary(result: ExecutionResultEvent) -> str:
    if result.error_message:
        return result.error_message
    if not result.success:
        return "execution failed"
    status = str(result.order_status or "").strip().upper()
    if not status:
        return "order accepted"
    if status == "LIVE":
        return "order is LIVE on book"
    if status in {"MATCHED", "MINED"}:
        return "order matched immediately (not open)"
    return f"order accepted with status={status}"


async def run_forever(worker: ExecutionWorker, poll_seconds: float = DEFAULT_POLL_SECONDS) -> None:
    while True:
        await worker.run_once()
        await asyncio.sleep(poll_seconds)


def build_default_worker(event_bus: Any | None = None) -> ExecutionWorker:
    consumer = SQSConsumer(queue_url=settings.sqs_trade_decisions_url)
    publisher = SQSPublisher(queue_url=settings.sqs_execution_results_url)

    quote_resolver = PolymarketQuoteResolver()
    iching_filter: IChingFilterLike | None = None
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
            chain_id=settings.polymarket_chain_id,
            private_key=settings.polymarket_private_key,
            api_key=settings.polymarket_api_key,
            api_secret=settings.polymarket_api_secret,
            api_passphrase=settings.polymarket_api_passphrase,
            funder_address=settings.polymarket_funder_address,
            signature_type=settings.polymarket_signature_type,
            dry_run=settings.dry_run,
        )
        trade_executor = TradeExecutor(order_builder=order_builder, clob_client=clob_client)
        if settings.iching_filter_enabled:
            api_key = str(settings.gemini_text_api_key).strip()
            if not api_key:
                raise ValueError("iching_filter_enabled=True but GEMINI_TEXT_API_KEY is empty")
            from src.enrichment.rotating_gemini_client import RotatingGeminiClient
            from src.iching.filter import IChingFilter

            llm_client = RotatingGeminiClient.from_key_string(
                api_key, model=str(settings.gemini_text_model)
            )
            iching_filter = IChingFilter(llm_client=llm_client, bus=_NullEventBus())

    return ExecutionWorker(
        consumer=consumer,
        publisher=publisher,
        quote_resolver=quote_resolver,
        trade_executor=trade_executor,
        iching_filter=iching_filter,
        event_bus=event_bus,
    )


def main() -> None:
    worker = build_default_worker()
    asyncio.run(run_forever(worker))


if __name__ == "__main__":
    main()
