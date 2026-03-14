from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from src.events.schemas import ExecutionResultEvent, TradeDecisionEvent
from src.execution.trade_executor import ExecutionQuote
from src.execution.worker import ExecutionWorker


def make_message(decision: TradeDecisionEvent) -> dict:
    return {
        "Body": decision.model_dump_json(),
        "ReceiptHandle": "rh-001",
    }


def make_enter_decision() -> TradeDecisionEvent:
    return TradeDecisionEvent(
        market_id="mkt-001",
        action="ENTER",
        side="YES",
        stake_usdc=50.0,
        profile="balanced",
        sizing_mode="percent",
        reasons=["edge"],
    )


@pytest.mark.asyncio
async def test_run_once_processes_message_end_to_end() -> None:
    consumer = MagicMock()
    publisher = MagicMock()

    decision = make_enter_decision()
    consumer.receive.return_value = [make_message(decision)]

    quote_resolver = MagicMock()
    quote_resolver.resolve = AsyncMock(return_value=ExecutionQuote(token_id="0xYES", price=0.5))

    trade_executor = MagicMock()
    trade_executor.execute_enter = AsyncMock(
        return_value=ExecutionResultEvent(
            market_id="mkt-001",
            success=True,
            order_id="ord-001",
        ),
    )

    worker = ExecutionWorker(
        consumer=consumer,
        publisher=publisher,
        quote_resolver=quote_resolver,
        trade_executor=trade_executor,
    )

    processed = await worker.run_once()

    assert processed == 1
    consumer.delete.assert_called_once_with("rh-001")
    publisher.publish.assert_called_once()


@pytest.mark.asyncio
async def test_run_once_does_not_delete_invalid_payload() -> None:
    consumer = MagicMock()
    publisher = MagicMock()

    consumer.receive.return_value = [{"Body": "{bad-json", "ReceiptHandle": "rh-001"}]

    worker = ExecutionWorker(
        consumer=consumer,
        publisher=publisher,
        quote_resolver=MagicMock(),
        trade_executor=MagicMock(),
    )

    processed = await worker.run_once()

    assert processed == 0
    consumer.delete.assert_not_called()
    publisher.publish.assert_not_called()


@pytest.mark.asyncio
async def test_run_once_publishes_failure_when_quote_resolution_fails() -> None:
    consumer = MagicMock()
    publisher = MagicMock()

    decision = make_enter_decision()
    consumer.receive.return_value = [make_message(decision)]

    quote_resolver = MagicMock()
    quote_resolver.resolve = AsyncMock(side_effect=Exception("quote error"))

    worker = ExecutionWorker(
        consumer=consumer,
        publisher=publisher,
        quote_resolver=quote_resolver,
        trade_executor=MagicMock(),
    )

    processed = await worker.run_once()

    assert processed == 1
    consumer.delete.assert_called_once_with("rh-001")
    publisher.publish.assert_called_once()
    failure_event = publisher.publish.call_args[0][0]
    assert isinstance(failure_event, ExecutionResultEvent)
    assert failure_event.success is False
    assert "quote error" in (failure_event.error_message or "")
