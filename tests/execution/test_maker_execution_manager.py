from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from src.config import settings
from src.events.schemas import TradeDecisionEvent
from src.execution.clob_client import CLOBError
from src.execution.clob_client import OrderResult
from src.execution.maker_execution_manager import (
    MakerExecutionManager,
    _compute_cross_backoff_price,
)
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
        return OrderResult(order_id=f"ord-{self._counter}", success=True, status="LIVE")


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
async def test_maker_manager_reports_canceled_when_no_safe_repost_price(monkeypatch) -> None:
    monkeypatch.setattr(settings, "maker_repost_timeout_sec", 0.1)
    monkeypatch.setattr(settings, "maker_reprice_ticks", 2)
    monkeypatch.setattr("src.execution.maker_execution_manager.asyncio.sleep", AsyncMock(return_value=None))

    fetcher = _StubOpenOrdersFetcher(is_live=True, cancel_ok=True)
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
    assert fetcher.cancelled == ["ord-1"]
    assert result.success is False
    assert result.order_id == "ord-1"
    assert result.order_status == "CANCELED"
    assert result.error_message is not None
    assert "no safe repost price" in result.error_message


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
    assert builder.prices == [0.50, 0.47]  # 3-tick backoff from 0.50
    assert [call["post_only"] for call in clob.calls] == [True, True]


# ---------------------------------------------------------------------------
# _compute_cross_backoff_price unit tests
# ---------------------------------------------------------------------------


def _quote(price: float, tick_size: str = "0.01", best_ask: float | None = None) -> ExecutionQuote:
    return ExecutionQuote(
        token_id="tok",
        price=price,
        tick_size=tick_size,
        best_ask=best_ask,
    )


def test_cross_backoff_default_three_ticks() -> None:
    # Standard case: back off 3 ticks (0.03) from quote price
    assert _compute_cross_backoff_price(_quote(0.50)) == pytest.approx(0.47)


def test_cross_backoff_ignores_best_ask_for_calculation() -> None:
    # wide spread: best_ask far above quote.price should not be used as anchor
    # (anchoring to stale best_ask can produce fallback >= quote.price when spread is wide)
    result = _compute_cross_backoff_price(_quote(0.50, best_ask=0.80))
    assert result == pytest.approx(0.47)


def test_cross_backoff_tight_spread_best_ask() -> None:
    # tight spread: best_ask = quote.price + 1 tick; backoff still 3 ticks from price
    result = _compute_cross_backoff_price(_quote(0.50, best_ask=0.51))
    assert result == pytest.approx(0.47)


def test_cross_backoff_custom_tick_count() -> None:
    result = _compute_cross_backoff_price(_quote(0.50), ticks=5)
    assert result == pytest.approx(0.45)


def test_cross_backoff_returns_none_when_price_near_floor() -> None:
    # price = 0.03 → floor = 0.01, fallback = max(0.03 - 0.03, 0.01) = 0.01
    # 0.01 < 0.03 → valid
    result = _compute_cross_backoff_price(_quote(0.03))
    assert result == pytest.approx(0.01)


def test_cross_backoff_returns_none_at_minimum_price() -> None:
    # price = 0.01 = floor → fallback = max(0.01 - 0.03, 0.01) = 0.01 = quote.price → None
    assert _compute_cross_backoff_price(_quote(0.01)) is None


def test_cross_backoff_fine_tick_size() -> None:
    # tick_size=0.001, price=0.500 → fallback = 0.500 - 0.003 = 0.497
    result = _compute_cross_backoff_price(_quote(0.500, tick_size="0.001"))
    assert result == pytest.approx(0.497)


# ---------------------------------------------------------------------------
# Cross-book retry: both attempts fail → failure returned
# ---------------------------------------------------------------------------


class _StubCLOBClientCrossAlways:
    """Always raises the post-only cross error."""

    async def post_signed_order(self, signed_order: dict, post_only: bool = False):
        raise CLOBError(
            "CLOB order failed: PolyApiException[status_code=400, "
            "error_message={'error': 'invalid post-only order: order crosses book'}]"
        )


@pytest.mark.asyncio
async def test_maker_manager_both_cross_attempts_fail_returns_failure() -> None:
    manager = MakerExecutionManager(open_orders_fetcher=None)
    builder = _StubOrderBuilder()
    clob = _StubCLOBClientCrossAlways()

    result = await manager.execute_enter(
        decision=_decision(),
        quote=ExecutionQuote(
            token_id="token-yes",
            price=0.50,
            tick_size="0.01",
            best_bid=0.50,
            best_ask=0.51,
            price_source="best_bid",
        ),
        size=100.0,
        order_builder=builder,  # type: ignore[arg-type]
        clob_client=clob,  # type: ignore[arg-type]
    )

    assert result.success is False
    assert result.error_message is not None
    assert "crosses book" in result.error_message
    # Both prices attempted: original then 3-tick fallback
    assert builder.prices == [0.50, 0.47]


@pytest.mark.asyncio
async def test_maker_manager_cross_retry_wide_spread_uses_price_not_ask() -> None:
    """When spread is wide, retry must still anchor to quote.price, not stale best_ask."""
    clob = _StubCLOBClientCrossFirst()
    builder = _StubOrderBuilder()
    manager = MakerExecutionManager(open_orders_fetcher=None)

    result = await manager.execute_enter(
        decision=_decision(),
        quote=ExecutionQuote(
            token_id="token-yes",
            price=0.50,
            tick_size="0.01",
            best_bid=0.50,
            best_ask=0.80,  # wide spread at snapshot time
            price_source="best_bid",
        ),
        size=100.0,
        order_builder=builder,  # type: ignore[arg-type]
        clob_client=clob,  # type: ignore[arg-type]
    )

    assert result.success is True
    # fallback = 0.50 - 3*0.01 = 0.47, NOT anchored to 0.80 (which would exceed quote.price)
    assert builder.prices == [0.50, 0.47]
