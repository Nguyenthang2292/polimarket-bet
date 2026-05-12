from __future__ import annotations

from decimal import Decimal

import pytest

from src.execution import trade_executor as trade_executor_module
from src.events.schemas import ExecutionResultEvent, TradeDecisionEvent
from src.execution.clob_client import CLOBError, OrderResult
from src.execution.trade_executor import (
    ExecutionQuote,
    TradeExecutor,
    _resolve_buy_size_for_quote,
    resolve_minimum_tradable_stake_usdc,
)


class StubOrderBuilder:
    def __init__(self, signed_order: dict | None = None, error: Exception | None = None):
        self.signed_order = signed_order or {"signature": "0xsig", "feeRateBps": 0}
        self.error = error
        self.requests: list[object] = []
        self.market_requests: list[object] = []

    def build_limit_order(self, request):
        self.requests.append(request)
        if self.error:
            raise self.error
        return self.signed_order

    def build_market_order(self, request):
        self.market_requests.append(request)
        if self.error:
            raise self.error
        return self.signed_order


class StubCLOBClient:
    def __init__(self, result: OrderResult | None = None, error: Exception | None = None):
        self.result = result or OrderResult(order_id="ord-001", success=True, fill_price=0.62, fill_size=10.0)
        self.error = error
        self.calls: list[dict] = []

    async def post_signed_order(self, signed_order: dict, order_type: str = "GTC", post_only: bool = False, idempotency_key: str | None = None):
        self.calls.append(
            {
                "signed_order": signed_order,
                "order_type": order_type,
                "post_only": post_only,
                "idempotency_key": idempotency_key,
            },
        )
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
    assert executor.clob_client.calls[0]["order_type"] == "GTC"
    assert executor.clob_client.calls[0]["post_only"] is True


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
    clob = StubCLOBClient(error=CLOBError("order failed"))
    executor = TradeExecutor(
        order_builder=StubOrderBuilder(),
        clob_client=clob,
    )

    result = await executor.execute_enter(
        make_enter_decision(),
        ExecutionQuote(token_id="0xYES", price=0.5),
    )

    assert result.success is False
    assert "order failed" in (result.error_message or "")
    assert len(clob.calls) == 1


@pytest.mark.asyncio
async def test_execute_enter_retries_clob_service_not_ready_then_succeeds(monkeypatch) -> None:
    sleep_calls: list[float] = []

    async def _fake_sleep(delay: float) -> None:
        sleep_calls.append(delay)

    monkeypatch.setattr(trade_executor_module.asyncio, "sleep", _fake_sleep)

    class FlakyCLOBClient:
        def __init__(self) -> None:
            self.calls: list[dict] = []

        async def post_signed_order(
            self,
            signed_order: dict,
            order_type: str = "GTC",
            post_only: bool = False,
            idempotency_key: str | None = None,
        ) -> OrderResult:
            self.calls.append(
                {
                    "signed_order": signed_order,
                    "order_type": order_type,
                    "post_only": post_only,
                    "idempotency_key": idempotency_key,
                }
            )
            if len(self.calls) == 1:
                raise CLOBError(
                    "CLOB order failed: PolyApiException[status_code=425, error_message=service not ready]"
                )
            return OrderResult(order_id="ord-retry", success=True, status="LIVE")

    clob = FlakyCLOBClient()
    executor = TradeExecutor(
        order_builder=StubOrderBuilder(),
        clob_client=clob,
    )

    result = await executor.execute_enter(
        make_enter_decision(),
        ExecutionQuote(token_id="0xYES", price=0.5),
    )

    assert result.success is True
    assert result.order_id == "ord-retry"
    assert len(clob.calls) == 2
    assert sleep_calls == [0.5]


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
async def test_execute_enter_taker_bypasses_maker_manager() -> None:
    maker_manager = StubMakerManager()
    builder = StubOrderBuilder()
    clob = StubCLOBClient()
    executor = TradeExecutor(
        order_builder=builder,
        clob_client=clob,
        maker_execution_manager=maker_manager,  # type: ignore[arg-type]
    )
    decision = make_enter_decision()
    quote = ExecutionQuote(
        token_id="0xYES",
        price=0.63,
        execution_role="TAKER",
        order_type="FAK",
        post_only=False,
    )

    result = await executor.execute_enter(decision, quote)

    assert result.success is True
    assert maker_manager.calls == 0
    assert len(builder.market_requests) == 1
    assert builder.market_requests[0].amount_usdc == pytest.approx(100.0)
    assert builder.market_requests[0].price == pytest.approx(0.63)
    assert clob.calls[0]["order_type"] == "FAK"
    assert clob.calls[0]["post_only"] is False


@pytest.mark.asyncio
async def test_execute_enter_direct_maker_path_uses_limit_order_and_post_only() -> None:
    builder = StubOrderBuilder()
    clob = StubCLOBClient()
    executor = TradeExecutor(
        order_builder=builder,
        clob_client=clob,
        maker_execution_manager=None,
    )
    decision = make_enter_decision()
    quote = ExecutionQuote(
        token_id="0xYES",
        price=0.55,
        execution_role="MAKER",
        order_type="GTC",
        post_only=True,
    )

    result = await executor.execute_enter(decision, quote)

    assert result.success is True
    assert len(builder.requests) == 1
    assert len(builder.market_requests) == 0
    assert clob.calls[0]["order_type"] == "GTC"
    assert clob.calls[0]["post_only"] is True


@pytest.mark.asyncio
async def test_execute_enter_rejects_invalid_taker_order_type() -> None:
    builder = StubOrderBuilder()
    executor = TradeExecutor(
        order_builder=builder,
        clob_client=StubCLOBClient(),
    )
    decision = make_enter_decision()
    quote = ExecutionQuote(
        token_id="0xYES",
        price=0.63,
        execution_role="TAKER",
        order_type="GTC",  # type: ignore[arg-type]
        post_only=False,
    )

    result = await executor.execute_enter(decision, quote)

    assert result.success is False
    assert result.error_message == "Invalid taker order_type."
    assert builder.market_requests == []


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


@pytest.mark.asyncio
async def test_execute_enter_skips_taker_buy_below_one_dollar_notional() -> None:
    decision = make_enter_decision()
    decision.stake_usdc = 0.98
    builder = StubOrderBuilder()
    clob = StubCLOBClient()
    executor = TradeExecutor(
        order_builder=builder,
        clob_client=clob,
    )

    result = await executor.execute_enter(
        decision,
        ExecutionQuote(
            token_id="0xYES",
            price=0.63,
            execution_role="TAKER",
            order_type="FAK",
            post_only=False,
        ),
    )

    assert result.success is False
    assert result.order_status == "SKIPPED"
    assert result.error_message is not None
    assert "required_stake>=$1.00" in result.error_message
    assert builder.market_requests == []
    assert clob.calls == []


def test_resolve_buy_size_clamps_precision_to_four_decimals() -> None:
    size, skip_reason = _resolve_buy_size_for_quote(
        stake_usdc=100.0,
        quote=ExecutionQuote(token_id="0xYES", price=0.1234, tick_size="0.0001"),
    )

    assert skip_reason is None
    assert size is not None
    size_dec = Decimal(str(size))
    assert abs(size_dec.as_tuple().exponent) <= 4


def test_resolve_minimum_tradable_stake_uses_market_min_size() -> None:
    required = resolve_minimum_tradable_stake_usdc(
        ExecutionQuote(token_id="0xYES", price=0.79, tick_size="0.01", min_size=5.0)
    )

    assert required == pytest.approx(3.95)


def test_resolve_minimum_tradable_stake_enforces_one_dollar_floor() -> None:
    required = resolve_minimum_tradable_stake_usdc(
        ExecutionQuote(token_id="0xYES", price=0.79, tick_size="0.01")
    )

    assert required == pytest.approx(1.00)
