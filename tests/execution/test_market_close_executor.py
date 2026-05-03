from __future__ import annotations

import pytest

from src.execution.clob_client import OrderResult
from src.execution.market_close_executor import MarketCloseExecutor
from src.execution.wallet_position_provider import WalletPosition


class StubOrderBuilder:
    def __init__(self) -> None:
        self.requests: list[object] = []

    def build_limit_order(self, request: object) -> dict[str, object]:
        self.requests.append(request)
        return {"signature": "0xsig", "feeRateBps": 0}


class StubCLOBClient:
    def __init__(self, responses: list[OrderResult], *, pre_close_cancel_count: int = 0) -> None:
        self._responses = list(responses)
        self._pre_close_cancel_count = int(pre_close_cancel_count)
        self.calls: list[tuple[str, bool, str | None]] = []
        self.order_checks: list[str] = []
        self.canceled_orders: list[str] = []
        self.pre_close_cancel_tokens: list[str] = []
        self.events: list[str] = []

    async def post_signed_order(
        self,
        signed_order: dict[str, object],
        order_type: str = "GTC",
        post_only: bool = False,
        idempotency_key: str | None = None,
    ) -> OrderResult:
        self.calls.append((order_type, post_only, idempotency_key))
        self.events.append(f"post:{order_type}")
        if self._responses:
            return self._responses.pop(0)
        return OrderResult(order_id="ord-final", success=False, error="no response")

    async def get_order(self, order_id: str) -> OrderResult:
        self.order_checks.append(order_id)
        if self._responses:
            return self._responses.pop(0)
        return OrderResult(order_id=order_id, success=False, status="LIVE", fill_size=0.0)

    async def cancel_order(self, order_id: str) -> bool:
        self.canceled_orders.append(order_id)
        self.events.append(f"cancel_order:{order_id}")
        return True

    async def cancel_open_orders_for_token(self, token_id: str) -> int:
        self.pre_close_cancel_tokens.append(token_id)
        self.events.append(f"pre_close_cancel:{token_id}")
        return self._pre_close_cancel_count


def _position(mark_price: float | None = 0.62, best_bid: float | None = 0.61, best_ask: float | None = 0.63) -> WalletPosition:
    return WalletPosition(
        token_id="token-1",
        market_id="m-1",
        condition_id="c-1",
        outcome="YES",
        question="Market 1",
        net_qty=10.0,
        total_buy_qty=10.0,
        avg_entry_price=0.5,
        cost_usdc=5.0,
        mark_price=mark_price,
        best_bid=best_bid,
        best_ask=best_ask,
        quote_is_stale=False,
    )


@pytest.mark.asyncio
async def test_close_position_cancels_active_orders_before_submit() -> None:
    order_builder = StubOrderBuilder()
    clob_client = StubCLOBClient(
        responses=[
            OrderResult(order_id="ord-filled", success=True, status="MATCHED", fill_price=0.6, fill_size=10.0),
        ],
        pre_close_cancel_count=2,
    )
    executor = MarketCloseExecutor(
        clob_client=clob_client,  # type: ignore[arg-type]
        order_builder=order_builder,  # type: ignore[arg-type]
        max_retries=1,
        pre_close_settle_sec=0.0,
    )

    result = await executor.close_position(_position())

    assert result.success is True
    assert clob_client.pre_close_cancel_tokens == ["token-1"]
    assert clob_client.events[:2] == ["pre_close_cancel:token-1", "post:FOK"]


@pytest.mark.asyncio
async def test_close_position_respects_override_qty() -> None:
    order_builder = StubOrderBuilder()
    clob_client = StubCLOBClient(
        responses=[
            OrderResult(order_id="ord-partial", success=True, status="MATCHED", fill_price=0.6, fill_size=3.0),
        ],
    )
    executor = MarketCloseExecutor(
        clob_client=clob_client,  # type: ignore[arg-type]
        order_builder=order_builder,  # type: ignore[arg-type]
        max_retries=1,
        pre_close_settle_sec=0.0,
    )

    result = await executor.close_position(_position(), override_qty=3.0)

    assert result.success is True
    assert result.fill_size == 3.0
    assert float(getattr(order_builder.requests[0], "size")) == pytest.approx(3.0, abs=1e-9)


@pytest.mark.asyncio
async def test_close_position_uses_progressive_fok_and_stops_on_success() -> None:
    order_builder = StubOrderBuilder()
    clob_client = StubCLOBClient(
        responses=[
            OrderResult(order_id="ord-1", success=False, status="REJECTED", error="no fill"),
            OrderResult(order_id="ord-2", success=True, status="MATCHED", fill_price=0.6, fill_size=10.0),
        ]
    )
    executor = MarketCloseExecutor(
        clob_client=clob_client,  # type: ignore[arg-type]
        order_builder=order_builder,  # type: ignore[arg-type]
        max_retries=3,
        retry_backoff_sec=0.001,
    )

    result = await executor.close_position(_position())

    assert result.success is True
    assert result.retry_count == 2
    assert len(clob_client.calls) == 2
    assert all(call[0] == "FOK" for call in clob_client.calls)


@pytest.mark.asyncio
async def test_close_position_fails_without_reference_price() -> None:
    order_builder = StubOrderBuilder()
    clob_client = StubCLOBClient(responses=[])
    executor = MarketCloseExecutor(
        clob_client=clob_client,  # type: ignore[arg-type]
        order_builder=order_builder,  # type: ignore[arg-type]
    )

    result = await executor.close_position(_position(mark_price=None, best_bid=None, best_ask=None))

    assert result.success is False
    assert "reference price" in (result.error or "")
    assert clob_client.calls == []


@pytest.mark.asyncio
async def test_close_position_fails_after_fok_ioc_and_chunk_fallbacks() -> None:
    order_builder = StubOrderBuilder()
    clob_client = StubCLOBClient(
        responses=[OrderResult(order_id=f"ord-{idx}", success=False, status="REJECTED", error=f"no fill-{idx}") for idx in range(1, 8)]
    )
    executor = MarketCloseExecutor(
        clob_client=clob_client,  # type: ignore[arg-type]
        order_builder=order_builder,  # type: ignore[arg-type]
        max_retries=7,
        retry_backoff_sec=0.001,
    )

    result = await executor.close_position(_position())

    assert result.success is False
    assert result.retry_count == 7
    assert result.error is not None
    assert len(clob_client.calls) == 7
    assert clob_client.calls[0][0] == "FOK"
    assert clob_client.calls[1][0] == "FOK"
    assert clob_client.calls[2][0] == "IOC"


@pytest.mark.asyncio
async def test_close_position_accepts_dry_run_success() -> None:
    order_builder = StubOrderBuilder()
    clob_client = StubCLOBClient(
        responses=[
            OrderResult(order_id="ord-dry", success=True, status="DRY_RUN"),
        ]
    )
    executor = MarketCloseExecutor(
        clob_client=clob_client,  # type: ignore[arg-type]
        order_builder=order_builder,  # type: ignore[arg-type]
        max_retries=2,
        retry_backoff_sec=0.001,
    )

    result = await executor.close_position(_position())

    assert result.success is True
    assert result.retry_count == 1
    assert result.status == "DRY_RUN"
    assert len(clob_client.calls) == 1


@pytest.mark.asyncio
async def test_close_position_sets_fill_timestamps_when_filled() -> None:
    order_builder = StubOrderBuilder()
    clob_client = StubCLOBClient(
        responses=[
            OrderResult(order_id="ord-filled", success=True, status="MATCHED", fill_price=0.6, fill_size=10.0),
        ]
    )
    executor = MarketCloseExecutor(
        clob_client=clob_client,  # type: ignore[arg-type]
        order_builder=order_builder,  # type: ignore[arg-type]
    )

    result = await executor.close_position(_position())

    assert result.success is True
    assert result.t_submit_ack is not None
    assert result.t_first_fill is not None
    assert result.t_full_fill is not None


@pytest.mark.asyncio
async def test_close_position_waits_for_terminal_fill_after_ack() -> None:
    order_builder = StubOrderBuilder()
    clob_client = StubCLOBClient(
        responses=[
            OrderResult(order_id="ord-live", success=True, status="LIVE", fill_size=0.0),
            OrderResult(order_id="ord-live", success=True, status="MATCHED", fill_price=0.6, fill_size=10.0),
        ]
    )
    executor = MarketCloseExecutor(
        clob_client=clob_client,  # type: ignore[arg-type]
        order_builder=order_builder,  # type: ignore[arg-type]
        fill_wait_timeout_sec=0.5,
        fill_poll_interval_sec=0.01,
    )

    result = await executor.close_position(_position(), idempotency_key="token-1:1")

    assert result.success is True
    assert result.order_id == "ord-live"
    assert result.t_submit_ack is not None
    assert result.t_full_fill is not None
    assert clob_client.order_checks == ["ord-live"]
    assert clob_client.calls[0][2] == "token-1:1:fok1"


@pytest.mark.asyncio
async def test_close_position_fallbacks_to_ioc_after_two_fok_rejections() -> None:
    order_builder = StubOrderBuilder()
    clob_client = StubCLOBClient(
        responses=[
            OrderResult(order_id="ord-fok-1", success=False, status="REJECTED", error="fok fail #1"),
            OrderResult(order_id="ord-fok-2", success=False, status="REJECTED", error="fok fail #2"),
            OrderResult(order_id="ord-ioc-1", success=True, status="MATCHED", fill_price=0.59, fill_size=10.0),
        ]
    )
    executor = MarketCloseExecutor(
        clob_client=clob_client,  # type: ignore[arg-type]
        order_builder=order_builder,  # type: ignore[arg-type]
        max_retries=3,
        retry_backoff_sec=0.001,
    )

    result = await executor.close_position(_position(), idempotency_key="token-1:cycle")

    assert result.success is True
    assert len(clob_client.calls) == 3
    assert [call[0] for call in clob_client.calls] == ["FOK", "FOK", "IOC"]
    assert clob_client.calls[0][2] == "token-1:cycle:fok1"
    assert clob_client.calls[1][2] == "token-1:cycle:fok2"
    assert clob_client.calls[2][2] == "token-1:cycle:ioc"


@pytest.mark.asyncio
async def test_close_position_respects_total_attempt_budget_across_fallbacks() -> None:
    order_builder = StubOrderBuilder()
    clob_client = StubCLOBClient(
        responses=[
            OrderResult(order_id="ord-fok-1", success=False, status="REJECTED", error="fok fail #1"),
        ]
    )
    executor = MarketCloseExecutor(
        clob_client=clob_client,  # type: ignore[arg-type]
        order_builder=order_builder,  # type: ignore[arg-type]
        max_retries=1,
        retry_backoff_sec=0.001,
    )

    result = await executor.close_position(_position(), idempotency_key="token-1:budget")

    assert result.success is False
    assert result.retry_count == 1
    assert len(clob_client.calls) == 1
    assert clob_client.calls[0] == ("FOK", False, "token-1:budget:fok1")


@pytest.mark.asyncio
async def test_close_position_treats_partial_ioc_fill_as_failure_when_budget_exhausted() -> None:
    order_builder = StubOrderBuilder()
    clob_client = StubCLOBClient(
        responses=[
            OrderResult(order_id="ord-fok-1", success=False, status="REJECTED", error="fok fail #1"),
            OrderResult(order_id="ord-fok-2", success=False, status="REJECTED", error="fok fail #2"),
            OrderResult(order_id="ord-ioc-1", success=True, status="MATCHED", fill_price=0.59, fill_size=2.5),
        ]
    )
    executor = MarketCloseExecutor(
        clob_client=clob_client,  # type: ignore[arg-type]
        order_builder=order_builder,  # type: ignore[arg-type]
        max_retries=3,
        retry_backoff_sec=0.001,
    )

    result = await executor.close_position(_position(), idempotency_key="token-1:partial")

    assert result.success is False
    assert result.status == "PARTIAL"
    assert result.fill_size == 2.5
    assert result.error is not None
    assert "partially filled" in result.error
    assert [call[0] for call in clob_client.calls] == ["FOK", "FOK", "IOC"]


@pytest.mark.asyncio
async def test_close_position_chunks_only_remaining_qty_after_partial_ioc_fill() -> None:
    order_builder = StubOrderBuilder()
    clob_client = StubCLOBClient(
        responses=[
            OrderResult(order_id="ord-fok-1", success=False, status="REJECTED", error="fok fail #1"),
            OrderResult(order_id="ord-fok-2", success=False, status="REJECTED", error="fok fail #2"),
            OrderResult(order_id="ord-ioc-1", success=True, status="MATCHED", fill_price=0.59, fill_size=2.5),
            OrderResult(order_id="ord-chunk-1", success=True, status="MATCHED", fill_price=0.58, fill_size=3.75),
            OrderResult(order_id="ord-chunk-2", success=True, status="MATCHED", fill_price=0.57, fill_size=3.75),
        ]
    )
    executor = MarketCloseExecutor(
        clob_client=clob_client,  # type: ignore[arg-type]
        order_builder=order_builder,  # type: ignore[arg-type]
        max_retries=5,
        retry_backoff_sec=0.001,
    )

    result = await executor.close_position(_position(), idempotency_key="token-1:chunked")

    assert result.success is True
    assert result.retry_count == 5
    assert result.fill_size == 10.0
    assert len(clob_client.calls) == 5
    assert [call[0] for call in clob_client.calls] == ["FOK", "FOK", "IOC", "IOC", "IOC"]
    assert float(getattr(order_builder.requests[3], "size")) == 3.75
    assert float(getattr(order_builder.requests[4], "size")) == 3.75


@pytest.mark.asyncio
async def test_close_position_cancels_acknowledged_but_unfilled_order() -> None:
    order_builder = StubOrderBuilder()
    clob_client = StubCLOBClient(
        responses=[
            OrderResult(order_id="ord-stuck", success=True, status="LIVE", fill_size=0.0),
            OrderResult(order_id="ord-stuck", success=True, status="LIVE", fill_size=0.0),
            OrderResult(order_id="ord-stuck", success=True, status="LIVE", fill_size=0.0),
        ]
    )
    executor = MarketCloseExecutor(
        clob_client=clob_client,  # type: ignore[arg-type]
        order_builder=order_builder,  # type: ignore[arg-type]
        max_retries=1,
        fill_wait_timeout_sec=0.03,
        fill_poll_interval_sec=0.01,
    )

    result = await executor.close_position(_position())

    assert result.success is False
    assert result.t_submit_ack is not None
    assert result.t_full_fill is None
    assert clob_client.canceled_orders == ["ord-stuck"]


@pytest.mark.asyncio
async def test_close_position_uses_cancel_order_when_available() -> None:
    order_builder = StubOrderBuilder()
    clob_client = StubCLOBClient(
        responses=[
            OrderResult(order_id="ord-stuck", success=True, status="LIVE", fill_size=0.0),
            OrderResult(order_id="ord-stuck", success=True, status="LIVE", fill_size=0.0),
            OrderResult(order_id="ord-stuck", success=True, status="LIVE", fill_size=0.0),
        ]
    )
    executor = MarketCloseExecutor(
        clob_client=clob_client,  # type: ignore[arg-type]
        order_builder=order_builder,  # type: ignore[arg-type]
        fill_wait_timeout_sec=0.05,
        fill_poll_interval_sec=0.01,
    )

    result = await executor.close_position(_position())

    assert result.success is False
    assert clob_client.canceled_orders == ["ord-stuck"]


@pytest.mark.asyncio
async def test_close_position_normalizes_limit_price_to_tick_size() -> None:
    order_builder = StubOrderBuilder()
    clob_client = StubCLOBClient(
        responses=[
            OrderResult(order_id="ord-tick", success=True, status="MATCHED", fill_price=0.92, fill_size=10.0),
        ]
    )
    executor = MarketCloseExecutor(
        clob_client=clob_client,  # type: ignore[arg-type]
        order_builder=order_builder,  # type: ignore[arg-type]
        slippage_pct=2.0,
        max_retries=1,
    )

    position = _position(mark_price=0.9470941905754567, best_bid=0.9470941905754567, best_ask=0.95)
    result = await executor.close_position(position)

    assert result.success is True
    request = order_builder.requests[0]
    assert float(getattr(request, "price")) == pytest.approx(0.92, abs=1e-9)


def test_build_limit_price_clamps_to_tick_floor() -> None:
    executor = MarketCloseExecutor(
        clob_client=StubCLOBClient([]),  # type: ignore[arg-type]
        order_builder=StubOrderBuilder(),  # type: ignore[arg-type]
        slippage_pct=2.0,
        max_retries=1,
    )

    price = executor._build_limit_price(ref_price=0.001, slippage_multiplier=1.0)  # noqa: SLF001
    assert price == pytest.approx(0.01, abs=1e-9)
