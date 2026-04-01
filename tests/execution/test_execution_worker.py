from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from src.events.schemas import ExecutionResultEvent, TradeDecisionEvent
from src.execution.trade_executor import ExecutionQuote
from src.execution.worker import ExecutionWorker
from src.paper_trading.executor import PaperTradeExecutor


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


class _FakeEventBus:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    def publish(self, event_type: str, payload: dict | None = None) -> None:
        self.events.append((event_type, payload or {}))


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


@pytest.mark.asyncio
async def test_run_once_blocks_enter_when_iching_filter_rejects() -> None:
    consumer = MagicMock()
    publisher = MagicMock()

    decision = make_enter_decision()
    consumer.receive.return_value = [make_message(decision)]

    quote_resolver = MagicMock()
    quote_resolver.resolve = AsyncMock(return_value=ExecutionQuote(token_id="0xYES", price=0.5))
    trade_executor = MagicMock()
    trade_executor.execute_enter = AsyncMock()

    iching_filter = MagicMock()
    iching_filter.check_candidate = AsyncMock(return_value=False)

    worker = ExecutionWorker(
        consumer=consumer,
        publisher=publisher,
        quote_resolver=quote_resolver,
        trade_executor=trade_executor,
        iching_filter=iching_filter,
    )

    processed = await worker.run_once()

    assert processed == 1
    iching_filter.check_candidate.assert_awaited_once_with("mkt-001")
    quote_resolver.resolve.assert_not_called()
    trade_executor.execute_enter.assert_not_called()
    consumer.delete.assert_called_once_with("rh-001")
    publisher.publish.assert_called_once()
    blocked_event = publisher.publish.call_args[0][0]
    assert isinstance(blocked_event, ExecutionResultEvent)
    assert blocked_event.success is False
    assert "I-Ching" in (blocked_event.error_message or "")


@pytest.mark.asyncio
async def test_run_once_publishes_live_signal_event_from_live_worker() -> None:
    consumer = MagicMock()
    publisher = MagicMock()
    event_bus = _FakeEventBus()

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
        event_bus=event_bus,
    )

    processed = await worker.run_once()

    assert processed == 1
    live_events = [payload for event_type, payload in event_bus.events if event_type == "LIVE_SIGNAL_EVENT"]
    assert live_events
    live_event = live_events[-1]
    assert live_event["source"] == "execution.worker"
    assert live_event["market_id"] == "mkt-001"
    assert live_event["action"] == "ENTER"
    assert live_event["success"] is True
    assert live_event["order_id"] == "ord-001"


@pytest.mark.asyncio
async def test_run_once_does_not_publish_live_signal_event_when_using_paper_executor() -> None:
    class _FakePaperExecutor(PaperTradeExecutor):
        def __init__(self) -> None:
            pass

        async def execute_enter(self, decision, quote):  # type: ignore[override]
            _ = (decision, quote)
            return ExecutionResultEvent(market_id="mkt-001", success=True, order_id="paper-1")

    consumer = MagicMock()
    publisher = MagicMock()
    event_bus = _FakeEventBus()

    decision = make_enter_decision()
    consumer.receive.return_value = [make_message(decision)]

    quote_resolver = MagicMock()
    quote_resolver.resolve = AsyncMock(return_value=ExecutionQuote(token_id="0xYES", price=0.5))

    worker = ExecutionWorker(
        consumer=consumer,
        publisher=publisher,
        quote_resolver=quote_resolver,
        trade_executor=_FakePaperExecutor(),
        event_bus=event_bus,
    )

    processed = await worker.run_once()

    assert processed == 1
    live_events = [payload for event_type, payload in event_bus.events if event_type == "LIVE_SIGNAL_EVENT"]
    assert live_events == []
