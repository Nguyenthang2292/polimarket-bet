from __future__ import annotations

import asyncio
from dataclasses import dataclass
from decimal import Decimal, ROUND_DOWN
from typing import TYPE_CHECKING, Any, cast

import structlog

from src.config import settings
from src.events.schemas import ExecutionResultEvent, TradeDecisionEvent
from src.execution.clob_client import CLOBClient, CLOBError, OrderResult
from src.execution.order_builder import LimitOrderRequest, OrderBuilderError, SignedOrderBuilder

logger = structlog.get_logger()

if TYPE_CHECKING:
    from src.execution.trade_executor import ExecutionQuote


@dataclass(frozen=True)
class MakerExecutionConfig:
    repost_timeout_sec: float = 60.0
    reprice_ticks: int = 2
    max_reposts: int = 1


class MakerExecutionManager:
    """Manage maker lifecycle: post-only order, wait, cancel, and repost."""

    def __init__(
        self,
        *,
        open_orders_fetcher: Any | None,
        config: MakerExecutionConfig | None = None,
    ) -> None:
        self._open_orders_fetcher = open_orders_fetcher
        self._config = config or MakerExecutionConfig()

    async def execute_enter(
        self,
        *,
        decision: TradeDecisionEvent,
        quote: ExecutionQuote,
        size: float,
        order_builder: SignedOrderBuilder,
        clob_client: CLOBClient,
    ) -> ExecutionResultEvent:
        try:
            signed_order = order_builder.build_limit_order(
                LimitOrderRequest(
                    token_id=quote.token_id,
                    side="BUY",
                    price=quote.price,
                    size=size,
                    tick_size=quote.tick_size,
                    neg_risk=quote.neg_risk,
                ),
            )
            result = await clob_client.post_signed_order(signed_order, post_only=True)
        except (OrderBuilderError, CLOBError, Exception) as exc:
            # Fast book moves can make a quote maker-safe at resolve time but marketable
            # at submit time. Retry once at a lower post-only price before failing.
            if _is_post_only_cross_error(exc):
                fallback_price = _compute_cross_backoff_price(quote)
                if fallback_price is not None:
                    try:
                        retry_order = order_builder.build_limit_order(
                            LimitOrderRequest(
                                token_id=quote.token_id,
                                side="BUY",
                                price=fallback_price,
                                size=size,
                                tick_size=quote.tick_size,
                                neg_risk=quote.neg_risk,
                            ),
                        )
                        result = await clob_client.post_signed_order(retry_order, post_only=True)
                        logger.warning(
                            "execution.maker_cross_book_retry",
                            market_id=decision.market_id,
                            original_price=quote.price,
                            retry_price=fallback_price,
                            error=str(exc),
                        )
                    except (OrderBuilderError, CLOBError, Exception) as retry_exc:
                        logger.error(
                            "execution.maker_initial_place_failed",
                            market_id=decision.market_id,
                            error=str(retry_exc),
                        )
                        return ExecutionResultEvent(
                            market_id=decision.market_id,
                            success=False,
                            error_message=str(retry_exc),
                        )
                else:
                    logger.error("execution.maker_initial_place_failed", market_id=decision.market_id, error=str(exc))
                    return ExecutionResultEvent(
                        market_id=decision.market_id,
                        success=False,
                        error_message=str(exc),
                    )
            else:
                logger.error("execution.maker_initial_place_failed", market_id=decision.market_id, error=str(exc))
                return ExecutionResultEvent(
                    market_id=decision.market_id,
                    success=False,
                    error_message=str(exc),
                )

        if not result.success:
            return _to_execution_result(decision.market_id, result)

        config = self._current_config()
        if self._open_orders_fetcher is None or config.max_reposts <= 0:
            return _to_execution_result(decision.market_id, result)

        await asyncio.sleep(config.repost_timeout_sec)

        is_live = await asyncio.to_thread(self._is_order_still_live, result.order_id)
        if is_live is not True:
            return _to_execution_result(decision.market_id, result)

        canceled = await asyncio.to_thread(self._open_orders_fetcher.cancel_order, result.order_id)
        if not canceled:
            cancel_reason = getattr(self._open_orders_fetcher, "last_cancel_error", None) or "unknown"
            return ExecutionResultEvent(
                market_id=decision.market_id,
                success=False,
                order_id=result.order_id,
                error_message=f"maker timeout reached but cancel failed: {cancel_reason}",
            )

        repost_price = self._compute_repost_price(quote=quote, reprice_ticks=config.reprice_ticks)
        if repost_price is None:
            reason = "maker timeout reached; order canceled but no safe repost price available"
            logger.info(
                "execution.maker_canceled_no_repost_price",
                market_id=decision.market_id,
                order_id=result.order_id,
                price=quote.price,
                best_bid=quote.best_bid,
                best_ask=quote.best_ask,
                reprice_ticks=config.reprice_ticks,
            )
            return ExecutionResultEvent(
                market_id=decision.market_id,
                success=False,
                order_id=result.order_id,
                order_status="CANCELED",
                error_message=reason,
            )

        try:
            repost_signed_order = order_builder.build_limit_order(
                LimitOrderRequest(
                    token_id=quote.token_id,
                    side="BUY",
                    price=repost_price,
                    size=size,
                    tick_size=quote.tick_size,
                    neg_risk=quote.neg_risk,
                ),
            )
            repost_result = await clob_client.post_signed_order(repost_signed_order, post_only=True)
        except (OrderBuilderError, CLOBError, Exception) as exc:
            logger.warning("execution.maker_repost_failed", market_id=decision.market_id, error=str(exc))
            return ExecutionResultEvent(
                market_id=decision.market_id,
                success=False,
                error_message=str(exc),
            )

        logger.info(
            "execution.maker_reposted",
            market_id=decision.market_id,
            old_order_id=result.order_id,
            new_order_id=repost_result.order_id,
            old_price=quote.price,
            new_price=repost_price,
            price_source=quote.price_source,
        )
        return _to_execution_result(decision.market_id, repost_result)

    def _is_order_still_live(self, order_id: str) -> bool | None:
        if self._open_orders_fetcher is None:
            return None

        candidate = str(order_id or "").strip()
        if not candidate:
            return None

        try:
            if callable(getattr(self._open_orders_fetcher, "is_order_live", None)):
                return self._open_orders_fetcher.is_order_live(candidate)
            orders = self._open_orders_fetcher.fetch_open_orders()
        except Exception as exc:
            logger.warning("execution.maker_live_check_failed", order_id=candidate, error=str(exc))
            return None

        failed = bool(getattr(self._open_orders_fetcher, "last_fetch_failed", False))
        if failed:
            return None
        if not isinstance(orders, list):
            return None

        order_rows = cast(list[object], orders)
        for order in order_rows:
            if not isinstance(order, dict):
                continue
            order_dict = cast(dict[str, object], order)
            order_id_value = str(order_dict.get("id") or order_dict.get("order_id") or "").strip()
            if order_id_value == candidate:
                return True
        return False

    @staticmethod
    def _compute_repost_price(*, quote: ExecutionQuote, reprice_ticks: int) -> float | None:
        tick = _parse_tick_size(quote.tick_size)
        ticks = max(int(reprice_ticks), 0)
        offset = tick * ticks

        target: float
        if quote.best_bid is not None:
            target = quote.best_bid + offset
            if quote.best_ask is not None:
                post_only_ceiling = quote.best_ask - tick
                if post_only_ceiling <= quote.price:
                    return None
                target = min(target, post_only_ceiling)
        elif quote.best_ask is not None:
            post_only_ceiling = quote.best_ask - tick
            if post_only_ceiling <= quote.price:
                return None
            target = post_only_ceiling
        elif quote.midpoint is not None:
            target = quote.midpoint + offset
        else:
            target = quote.price + offset

        floor = tick
        ceiling = max(1.0 - tick, floor)
        target = min(max(target, floor), ceiling)
        if target <= quote.price + 1e-9:
            return None
        if abs(target - quote.price) < 1e-9:
            target = min(max(quote.price + tick, floor), ceiling)
        return _normalize_price_to_tick(target, quote.tick_size)

    def _current_config(self) -> MakerExecutionConfig:
        timeout = _safe_float(getattr(settings, "maker_repost_timeout_sec", None))
        if timeout is None:
            timeout = self._config.repost_timeout_sec
        timeout = max(timeout, 0.1)

        ticks = _safe_int(getattr(settings, "maker_reprice_ticks", None))
        if ticks is None:
            ticks = self._config.reprice_ticks
        ticks = max(ticks, 0)

        return MakerExecutionConfig(
            repost_timeout_sec=timeout,
            reprice_ticks=ticks,
            max_reposts=self._config.max_reposts,
        )


def _to_execution_result(market_id: str, result: OrderResult) -> ExecutionResultEvent:
    return ExecutionResultEvent(
        market_id=market_id,
        order_id=result.order_id,
        order_status=result.status,
        success=result.success,
        fill_price=result.fill_price,
        fill_size=result.fill_size,
        error_message=result.error,
    )


def _parse_tick_size(value: Any) -> float:
    parsed = _safe_float(value)
    if parsed is None or parsed <= 0:
        return 0.01
    return parsed


def _safe_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _safe_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _normalize_price_to_tick(price: float, tick_size: str) -> float:
    try:
        tick = Decimal(str(tick_size).strip())
    except Exception:
        tick = Decimal("0.01")
    if tick <= 0:
        tick = Decimal("0.01")
    value = Decimal(str(price))
    return float(value.quantize(tick, rounding=ROUND_DOWN))


def _is_post_only_cross_error(exc: BaseException) -> bool:
    text = str(exc).lower()
    return "invalid post-only order" in text and "crosses book" in text


def _compute_cross_backoff_price(quote: ExecutionQuote, ticks: int = 3) -> float | None:
    # The book moved at least 1 tick against us since quote resolution.
    # Back off N ticks from quote.price to stay below the (unknown) new best_ask.
    # Anchoring to the stale best_ask would be wrong: the new best_ask is
    # below quote.price by definition (otherwise no cross), while the snapshot
    # best_ask was above it.
    tick = _parse_tick_size(quote.tick_size)
    floor = tick
    fallback = max(float(quote.price) - tick * ticks, floor)
    fallback = _normalize_price_to_tick(fallback, quote.tick_size)
    if fallback <= 0 or fallback >= float(quote.price):
        return None
    return fallback
