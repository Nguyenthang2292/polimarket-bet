from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from src.config import settings
from src.events.schemas import TradeDecisionEvent
from src.execution.clob_client import CLOBError
from src.execution.clob_client import OrderResult
from src.execution.maker_execution_manager import MakerExecutionManager
from src.execution.trade_executor import ExecutionQuote


class _StubOrderBuilder:
    def __init__(self) -> None:
        self.prices: list[float] = []

    def build_limit_order(self, request):
        self.prices.append(float(request.price))
        return {"signature": "0xsig", "feeRateBps": 0, "price": request.price}


class _StubCLOBClient:
    def __init__(self) -> None:
        self.calls: list[dict] = []
        self._counter = 0

    async def post_signed_order(self, signed_order: dict, post_only: bool = False):
        self._counter += 1
        self.calls.append({"signed_order": signed_order, "post_only": post_only})
        return OrderResult(order_id=f"ord-{self._counter}", success=True)


class _StubCLOBClientCrossFirst:
    def __init__(self) -> None:
        self.calls: list[dict] = []
        self._counter = 0

    async def post_signed_order(self, signed_order: dict, post_only: bool = False):
        self._counter += 1
        self.calls.append({"signed_order": signed_order, "post_only": post_only})
        if self._counter == 1:
            raise CLOBError(
                "CLOB order failed: PolyApiException[status_code=400, error_message={'error': 'invalid post-only order: order crosses book'}]"
            )
        return OrderResult(order_id=f"ord-{self._counter}", success=True)


class _StubOpenOrdersFetcher:
    def __init__(
        self,
        *,
        is_live: bool = True,
        cancel_ok: bool = True,
        cancel_error: str | None = None,
    ) -> None:
        self._is_live = is_live
        self._cancel_ok = cancel_ok
        self.last_cancel_error: str | None = cancel_error
        self.cancelled: list[str] = []

    def is_order_live(self, _order_id: str) -> bool:
        return self._is_live

    def cancel_order(self, order_id: str) -> bool:
        self.cancelled.append(order_id)
        return self._cancel_ok


def _decision() -> TradeDecisionEvent:
    return TradeDecisionEvent(
        market_id="mkt-1",
        action="ENTER",
        side="YES",
        stake_usdc=50.0,
        profile="balanced",
        sizing_mode="percent",
        reasons=["edge"],
    )


@pytest.mark.asyncio
async def test_maker_manager_reposts_after_timeout(monkeypatch) -> None:
    monkeypatch.setattr(settings, "maker_repost_timeout_sec", 0.1)
    monkeypatch.setattr(settings, "maker_reprice_ticks", 2)
    monkeypatch.setattr("src.execution.maker_execution_manager.asyncio.sleep", AsyncMock(return_value=None))

    manager = MakerExecutionManager(open_orders_fetcher=_StubOpenOrdersFetcher(is_live=True, cancel_ok=True))
    builder = _StubOrderBuilder()
    clob = _StubCLOBClient()

    result = await manager.execute_enter(
        decision=_decision(),
        quote=ExecutionQuote(
            token_id="token-yes",
            price=0.50,
            tick_size="0.01",
            best_bid=0.50,
            best_ask=0.55,
            midpoint=0.525,
            price_source="best_bid",
        ),
        size=100.0,
        order_builder=builder,  # type: ignore[arg-type]
        clob_client=clob,  # type: ignore[arg-type]
    )

    assert builder.prices == [0.50, 0.52]
    assert [call["post_only"] for call in clob.calls] == [True, True]
    assert result.success is True
    assert result.order_id == "ord-2"


@pytest.mark.asyncio
async def test_maker_manager_repost_price_respects_tick_size(monkeypatch) -> None:
    monkeypatch.setattr(settings, "maker_repost_timeout_sec", 0.1)
    monkeypatch.setattr(settings, "maker_reprice_ticks", 2)
    monkeypatch.setattr("src.execution.maker_execution_manager.asyncio.sleep", AsyncMock(return_value=None))

    manager = MakerExecutionManager(open_orders_fetcher=_StubOpenOrdersFetcher(is_live=True, cancel_ok=True))
    builder = _StubOrderBuilder()
    clob = _StubCLOBClient()

    result = await manager.execute_enter(
        decision=_decision(),
        quote=ExecutionQuote(
            token_id="token-yes",
            price=0.70,
            tick_size="0.01",
            best_bid=0.7085853852489279,
            best_ask=0.7585853852489279,
            midpoint=0.7335,
            price_source="best_bid",
        ),
        size=100.0,
        order_builder=builder,  # type: ignore[arg-type]
        clob_client=clob,  # type: ignore[arg-type]
    )

    assert builder.prices == [0.70, 0.72]
    assert result.success is True
    assert result.order_id == "ord-2"


@pytest.mark.asyncio
async def test_maker_manager_does_not_repost_across_best_ask(monkeypatch) -> None:
    monkeypatch.setattr(settings, "maker_repost_timeout_sec", 0.1)
    monkeypatch.setattr(settings, "maker_reprice_ticks", 2)
    monkeypatch.setattr("src.execution.maker_execution_manager.asyncio.sleep", AsyncMock(return_value=None))

    manager = MakerExecutionManager(open_orders_fetcher=_StubOpenOrdersFetcher(is_live=True, cancel_ok=True))
    builder = _StubOrderBuilder()
    clob = _StubCLOBClient()

    result = await manager.execute_enter(
        decision=_decision(),
        quote=ExecutionQuote(
            token_id="token-yes",
            price=0.50,
            tick_size="0.01",
            best_bid=0.50,
            best_ask=0.51,
            midpoint=0.505,
            price_source="best_bid",
        ),
        size=100.0,
        order_builder=builder,  # type: ignore[arg-type]
        clob_client=clob,  # type: ignore[arg-type]
    )

    assert builder.prices == [0.50]
    assert [call["post_only"] for call in clob.calls] == [True]
    assert result.success is True
    assert result.order_id == "ord-1"


@pytest.mark.asyncio
async def test_maker_manager_cancel_fail_includes_reason(monkeypatch) -> None:
    monkeypatch.setattr(settings, "maker_repost_timeout_sec", 0.1)
    monkeypatch.setattr(settings, "maker_reprice_ticks", 2)
    monkeypatch.setattr("src.execution.maker_execution_manager.asyncio.sleep", AsyncMock(return_value=None))

    fetcher = _StubOpenOrdersFetcher(is_live=True, cancel_ok=False, cancel_error="HTTP 403: forbidden")
    manager = MakerExecutionManager(open_orders_fetcher=fetcher)
    builder = _StubOrderBuilder()
    clob = _StubCLOBClient()

    result = await manager.execute_enter(
        decision=_decision(),
        quote=ExecutionQuote(
            token_id="token-yes",
            price=0.50,
            tick_size="0.01",
            best_bid=0.50,
            best_ask=0.55,
            midpoint=0.525,
            price_source="best_bid",
        ),
        size=100.0,
        order_builder=builder,  # type: ignore[arg-type]
        clob_client=clob,  # type: ignore[arg-type]
    )

    assert result.success is False
    assert fetcher.cancelled == ["ord-1"]
    assert result.error_message is not None
    assert "cancel failed" in result.error_message
    assert "HTTP 403" in result.error_message


@pytest.mark.asyncio
async def test_maker_manager_returns_initial_result_when_not_live(monkeypatch) -> None:
    monkeypatch.setattr(settings, "maker_repost_timeout_sec", 0.1)
    monkeypatch.setattr(settings, "maker_reprice_ticks", 2)
    monkeypatch.setattr("src.execution.maker_execution_manager.asyncio.sleep", AsyncMock(return_value=None))

    manager = MakerExecutionManager(open_orders_fetcher=_StubOpenOrdersFetcher(is_live=False))
    builder = _StubOrderBuilder()
    clob = _StubCLOBClient()

    result = await manager.execute_enter(
        decision=_decision(),
        quote=ExecutionQuote(
            token_id="token-yes",
            price=0.50,
            tick_size="0.01",
            best_bid=0.50,
            best_ask=0.55,
            midpoint=0.525,
            price_source="best_bid",
        ),
        size=100.0,
        order_builder=builder,  # type: ignore[arg-type]
        clob_client=clob,  # type: ignore[arg-type]
    )

    assert builder.prices == [0.50]
    assert result.success is True
    assert result.order_id == "ord-1"


@pytest.mark.asyncio
async def test_maker_manager_retries_once_when_crosses_book() -> None:
    manager = MakerExecutionManager(open_orders_fetcher=None)
    builder = _StubOrderBuilder()
    clob = _StubCLOBClientCrossFirst()

    result = await manager.execute_enter(
        decision=_decision(),
        quote=ExecutionQuote(
            token_id="token-yes",
            price=0.50,
            tick_size="0.01",
            best_bid=0.50,
            best_ask=0.55,
            midpoint=0.525,
            price_source="best_bid",
        ),
        size=100.0,
        order_builder=builder,  # type: ignore[arg-type]
        clob_client=clob,  # type: ignore[arg-type]
    )

    assert result.success is True
    assert result.order_id == "ord-2"
    assert builder.prices == [0.50, 0.49]
    assert [call["post_only"] for call in clob.calls] == [True, True]
