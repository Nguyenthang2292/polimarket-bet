from __future__ import annotations

from decimal import Decimal

import pytest

from src.events.schemas import ExecutionResultEvent, TradeDecisionEvent
from src.execution.clob_client import CLOBError, OrderResult
from src.execution.trade_executor import ExecutionQuote, TradeExecutor, _resolve_buy_size_for_quote


class StubOrderBuilder:
    def __init__(self, signed_order: dict | None = None, error: Exception | None = None):
        self.signed_order = signed_order or {"signature": "0xsig", "feeRateBps": 0}
        self.error = error
        self.requests: list[object] = []

    def build_limit_order(self, request):
        self.requests.append(request)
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


@pytest.mark.asyncio
async def test_execute_enter_quantizes_buy_size_to_valid_clob_step() -> None:
    builder = StubOrderBuilder()
    executor = TradeExecutor(
        order_builder=builder,
        clob_client=StubCLOBClient(),
    )

    result = await executor.execute_enter(
        make_enter_decision(),
        ExecutionQuote(token_id="0xYES", price=0.71, tick_size="0.01"),
    )

    assert result.success is True
    assert len(builder.requests) == 1
    request = builder.requests[0]
    assert request.size == pytest.approx(140.0)


@pytest.mark.asyncio
async def test_execute_enter_skips_when_stake_cannot_reach_market_min_size() -> None:
    decision = make_enter_decision()
    decision.stake_usdc = 1.23
    builder = StubOrderBuilder()
    executor = TradeExecutor(
        order_builder=builder,
        clob_client=StubCLOBClient(),
    )

    result = await executor.execute_enter(
        decision,
        ExecutionQuote(token_id="0xYES", price=0.71, tick_size="0.01", min_size=5.0),
    )

    assert result.success is False
    assert result.order_status == "SKIPPED"
    assert result.error_message is not None
    assert "stake below minimum tradable size" in result.error_message
    assert builder.requests == []


def test_resolve_buy_size_clamps_precision_to_four_decimals() -> None:
    size, skip_reason = _resolve_buy_size_for_quote(
        stake_usdc=100.0,
        quote=ExecutionQuote(token_id="0xYES", price=0.1234, tick_size="0.0001"),
    )

    assert skip_reason is None
    assert size is not None
    size_dec = Decimal(str(size))
    assert abs(size_dec.as_tuple().exponent) <= 4
