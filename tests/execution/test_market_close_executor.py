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
    def __init__(self, responses: list[OrderResult]) -> None:
        self._responses = list(responses)
        self.calls: list[tuple[str, bool]] = []

    async def post_signed_order(self, signed_order: dict[str, object], order_type: str = "GTC", post_only: bool = False) -> OrderResult:
        self.calls.append((order_type, post_only))
        if self._responses:
            return self._responses.pop(0)
        return OrderResult(order_id="ord-final", success=False, error="no response")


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
async def test_close_position_retries_until_success() -> None:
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
async def test_close_position_fails_after_max_retries() -> None:
    order_builder = StubOrderBuilder()
    clob_client = StubCLOBClient(
        responses=[
            OrderResult(order_id="ord-1", success=False, status="REJECTED", error="no fill"),
            OrderResult(order_id="ord-2", success=False, status="REJECTED", error="still no fill"),
            OrderResult(order_id="ord-3", success=False, status="REJECTED", error="final failure"),
        ]
    )
    executor = MarketCloseExecutor(
        clob_client=clob_client,  # type: ignore[arg-type]
        order_builder=order_builder,  # type: ignore[arg-type]
        max_retries=3,
        retry_backoff_sec=0.001,
    )

    result = await executor.close_position(_position())

    assert result.success is False
    assert result.retry_count == 3
    assert result.error is not None
    assert len(clob_client.calls) == 3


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
