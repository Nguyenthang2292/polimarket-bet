from __future__ import annotations

import pytest

from src.events.schemas import ExecutionResultEvent, TradeDecisionEvent
from src.execution.clob_client import CLOBError, OrderResult
from src.execution.trade_executor import ExecutionQuote, TradeExecutor


class StubOrderBuilder:
    def __init__(self, signed_order: dict | None = None, error: Exception | None = None):
        self.signed_order = signed_order or {"signature": "0xsig", "feeRateBps": 0}
        self.error = error

    def build_limit_order(self, request):
        if self.error:
            raise self.error
        return self.signed_order


class StubCLOBClient:
    def __init__(self, result: OrderResult | None = None, error: Exception | None = None):
        self.result = result or OrderResult(order_id="ord-001", success=True, fill_price=0.62, fill_size=10.0)
        self.error = error

    async def post_signed_order(self, signed_order: dict):
        if self.error:
            raise self.error
        return self.result


class StubMakerManager:
    def __init__(self, result: ExecutionResultEvent | None = None) -> None:
        self.result = result or ExecutionResultEvent(market_id="m1", success=True, order_id="maker-1")
        self.calls = 0

    async def execute_enter(self, **kwargs):
        self.calls += 1
        return self.result


def make_enter_decision() -> TradeDecisionEvent:
    return TradeDecisionEvent(
        market_id="m1",
        action="ENTER",
        side="YES",
        stake_usdc=100.0,
        profile="balanced",
        sizing_mode="percent",
        reasons=["test"],
    )


@pytest.mark.asyncio
async def test_execute_enter_success() -> None:
    executor = TradeExecutor(
        order_builder=StubOrderBuilder(),
        clob_client=StubCLOBClient(),
    )

    result = await executor.execute_enter(
        make_enter_decision(),
        ExecutionQuote(token_id="0xYES", price=0.5),
    )

    assert result.success is True
    assert result.order_id == "ord-001"
    assert result.fill_price == pytest.approx(0.62)


@pytest.mark.asyncio
async def test_execute_enter_invalid_action() -> None:
    executor = TradeExecutor(
        order_builder=StubOrderBuilder(),
        clob_client=StubCLOBClient(),
    )

    decision = make_enter_decision()
    decision.action = "SKIP"

    result = await executor.execute_enter(
        decision,
        ExecutionQuote(token_id="0xYES", price=0.5),
    )

    assert result.success is False
    assert "Unsupported action" in (result.error_message or "")


@pytest.mark.asyncio
async def test_execute_enter_builder_failure() -> None:
    executor = TradeExecutor(
        order_builder=StubOrderBuilder(error=Exception("builder failure")),
        clob_client=StubCLOBClient(),
    )

    result = await executor.execute_enter(
        make_enter_decision(),
        ExecutionQuote(token_id="0xYES", price=0.5),
    )

    assert result.success is False
    assert "builder failure" in (result.error_message or "")


@pytest.mark.asyncio
async def test_execute_enter_clob_failure() -> None:
    executor = TradeExecutor(
        order_builder=StubOrderBuilder(),
        clob_client=StubCLOBClient(error=CLOBError("order failed")),
    )

    result = await executor.execute_enter(
        make_enter_decision(),
        ExecutionQuote(token_id="0xYES", price=0.5),
    )

    assert result.success is False
    assert "order failed" in (result.error_message or "")


@pytest.mark.asyncio
async def test_execute_enter_uses_maker_manager_when_available() -> None:
    maker_manager = StubMakerManager()
    executor = TradeExecutor(
        order_builder=StubOrderBuilder(),
        clob_client=StubCLOBClient(),
        maker_execution_manager=maker_manager,  # type: ignore[arg-type]
    )

    result = await executor.execute_enter(
        make_enter_decision(),
        ExecutionQuote(token_id="0xYES", price=0.5),
    )

    assert maker_manager.calls == 1
    assert result.success is True
    assert result.order_id == "maker-1"
