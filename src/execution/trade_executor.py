from __future__ import annotations

import asyncio
from dataclasses import dataclass
from decimal import Decimal, ROUND_DOWN, ROUND_UP
from typing import Any, Literal, Protocol

import structlog

from src.events.schemas import ExecutionResultEvent, TradeDecisionEvent
from src.execution.clob_client import CLOBError
from src.execution.order_builder import LimitOrderRequest, MarketOrderRequest, OrderBuilderError

logger = structlog.get_logger()

_MIN_BUY_NOTIONAL_USDC = Decimal("1.00")
_CLOB_POST_RETRY_ATTEMPTS = 3
_CLOB_POST_RETRY_BASE_DELAY_SEC = 0.5


@dataclass(frozen=True)
class ExecutionQuote:
    token_id: str
    price: float
    tick_size: str = "0.01"
    min_size: float = 0.0
    neg_risk: bool = False
    best_bid: float | None = None
    best_ask: float | None = None
    midpoint: float | None = None
    price_source: str = "unknown"
    execution_role: Literal["MAKER", "TAKER"] = "MAKER"
    order_type: Literal["GTC", "GTD", "FAK", "FOK"] = "GTC"
    post_only: bool = True


class _OrderBuilderLike(Protocol):
    def build_limit_order(self, request: LimitOrderRequest) -> Any: ...
    def build_market_order(self, request: MarketOrderRequest) -> Any: ...


class _CLOBClientLike(Protocol):
    async def post_signed_order(
        self,
        signed_order: Any,
        order_type: str = "GTC",
        post_only: bool = False,
        idempotency_key: str | None = None,
    ) -> Any: ...


class _MakerExecutionManagerLike(Protocol):
    async def execute_enter(
        self,
        *,
        decision: TradeDecisionEvent,
        quote: ExecutionQuote,
        size: float,
        order_builder: object,
        clob_client: object,
    ) -> ExecutionResultEvent: ...


class TradeExecutor:
    """Execute ENTER decisions by signing and posting CLOB orders."""

    def __init__(
        self,
        order_builder: _OrderBuilderLike,
        clob_client: _CLOBClientLike,
        maker_execution_manager: Any | None = None,
    ):
        self.order_builder = order_builder
        self.clob_client = clob_client
        self.maker_execution_manager = maker_execution_manager

    async def execute_enter(self, decision: TradeDecisionEvent, quote: ExecutionQuote) -> ExecutionResultEvent:
        if decision.action != "ENTER":
            return ExecutionResultEvent(
                market_id=decision.market_id,
                success=False,
                error_message=f"Unsupported action: {decision.action}",
            )

        if not decision.stake_usdc or decision.stake_usdc <= 0:
            return ExecutionResultEvent(
                market_id=decision.market_id,
                success=False,
                error_message="Invalid stake for ENTER action.",
            )

        if quote.price <= 0:
            return ExecutionResultEvent(
                market_id=decision.market_id,
                success=False,
                error_message="Invalid quote price.",
            )
        if quote.execution_role == "MAKER" and quote.order_type not in {"GTC", "GTD"}:
            return ExecutionResultEvent(
                market_id=decision.market_id,
                success=False,
                error_message="Invalid maker order_type.",
            )
        if quote.execution_role == "TAKER" and quote.order_type not in {"FAK", "FOK"}:
            return ExecutionResultEvent(
                market_id=decision.market_id,
                success=False,
                error_message="Invalid taker order_type.",
            )

        size, skip_reason = _resolve_buy_size_for_quote(
            stake_usdc=decision.stake_usdc,
            quote=quote,
        )
        if size is None:
            return ExecutionResultEvent(
                market_id=decision.market_id,
                success=False,
                order_status="SKIPPED",
                error_message=skip_reason or "stake below minimum tradable size",
            )

        if quote.execution_role == "MAKER" and self.maker_execution_manager is not None:
            return await self.maker_execution_manager.execute_enter(
                decision=decision,
                quote=quote,
                size=size,
                order_builder=self.order_builder,
                clob_client=self.clob_client,
            )

        order_side = "BUY"
        try:
            if quote.execution_role == "TAKER":
                signed_order = self.order_builder.build_market_order(
                    MarketOrderRequest(
                        token_id=quote.token_id,
                        side=order_side,
                        amount_usdc=decision.stake_usdc,
                        price=quote.price,
                        tick_size=quote.tick_size,
                        neg_risk=quote.neg_risk,
                    ),
                )
            else:
                signed_order = self.order_builder.build_limit_order(
                    LimitOrderRequest(
                        token_id=quote.token_id,
                        side=order_side,
                        price=quote.price,
                        size=size,
                        tick_size=quote.tick_size,
                        neg_risk=quote.neg_risk,
                    ),
                )
            result = await self._post_signed_order_with_transient_retry(
                signed_order=signed_order,
                quote=quote,
                market_id=decision.market_id,
            )
        except (OrderBuilderError, CLOBError, Exception) as exc:
            logger.error(
                "execution.enter_failed",
                market_id=decision.market_id,
                error=str(exc),
            )
            return ExecutionResultEvent(
                market_id=decision.market_id,
                success=False,
                error_message=str(exc),
            )

        return ExecutionResultEvent(
            market_id=decision.market_id,
            order_id=result.order_id,
            order_status=result.status,
            success=result.success,
            fill_price=result.fill_price,
            fill_size=result.fill_size,
            error_message=result.error,
        )

    async def _post_signed_order_with_transient_retry(
        self,
        *,
        signed_order: Any,
        quote: ExecutionQuote,
        market_id: str,
    ) -> Any:
        last_exc: CLOBError | None = None
        for attempt in range(1, _CLOB_POST_RETRY_ATTEMPTS + 1):
            try:
                return await self.clob_client.post_signed_order(
                    signed_order,
                    order_type=quote.order_type,
                    post_only=quote.post_only,
                )
            except CLOBError as exc:
                last_exc = exc
                if attempt >= _CLOB_POST_RETRY_ATTEMPTS or not _is_retryable_clob_post_error(exc):
                    raise
                delay_sec = _CLOB_POST_RETRY_BASE_DELAY_SEC * float(2 ** (attempt - 1))
                logger.warning(
                    "execution.enter_clob_post_retry",
                    market_id=market_id,
                    attempt=attempt,
                    max_attempts=_CLOB_POST_RETRY_ATTEMPTS,
                    retry_delay_sec=delay_sec,
                    error=str(exc),
                )
                await asyncio.sleep(delay_sec)

        if last_exc is not None:
            raise last_exc
        raise CLOBError("CLOB order failed before post attempt")


def _resolve_buy_size_for_quote(*, stake_usdc: float, quote: ExecutionQuote) -> tuple[float | None, str | None]:
    try:
        stake = Decimal(str(stake_usdc))
        price = Decimal(str(quote.price))
    except Exception:
        return None, "invalid stake or quote price"

    if stake <= 0 or price <= 0:
        return None, "invalid stake or quote price"

    tick = _safe_tick_decimal(quote.tick_size)
    price_decimals = max(-_decimal_exponent(tick), 1)
    size_precision = min(price_decimals + 2, 4)
    size_step = _compute_buy_size_step(price=price, price_decimals=price_decimals, size_precision=size_precision)

    raw_size = stake / price
    size = _floor_to_step(raw_size, size_step, size_precision)
    if size <= 0:
        return None, _format_size_skip_message(
            stake=stake,
            price=price,
            required_size=size_step,
            min_size=max(size_step, _safe_min_size_decimal(quote.min_size)),
        )

    if stake.quantize(Decimal("0.01"), rounding=ROUND_DOWN) < _MIN_BUY_NOTIONAL_USDC:
        return None, _format_size_skip_message(
            stake=stake,
            price=price,
            required_size=max(size_step, _safe_min_size_decimal(quote.min_size)),
            min_size=_safe_min_size_decimal(quote.min_size),
            required_notional=_MIN_BUY_NOTIONAL_USDC,
        )

    min_size = _safe_min_size_decimal(quote.min_size)
    if min_size > 0:
        required_size = _ceil_to_step(min_size, size_step, size_precision)
        if size < required_size:
            return None, _format_size_skip_message(
                stake=stake,
                price=price,
                required_size=required_size,
                min_size=min_size,
            )

    return float(size), None


def resolve_minimum_tradable_stake_usdc(quote: ExecutionQuote) -> float | None:
    try:
        price = Decimal(str(quote.price))
    except Exception:
        return None

    if price <= 0:
        return None

    tick = _safe_tick_decimal(quote.tick_size)
    price_decimals = max(-_decimal_exponent(tick), 1)
    size_precision = min(price_decimals + 2, 4)
    size_step = _compute_buy_size_step(price=price, price_decimals=price_decimals, size_precision=size_precision)
    min_size = _safe_min_size_decimal(quote.min_size)
    required_size = _ceil_to_step(max(size_step, min_size), size_step, size_precision)
    if required_size <= 0:
        return None

    required_notional = (required_size * price).quantize(Decimal("0.01"), rounding=ROUND_UP)
    return float(max(required_notional, _MIN_BUY_NOTIONAL_USDC))


def _is_retryable_clob_post_error(exc: CLOBError) -> bool:
    message = str(exc).lower()
    return "status_code=425" in message or "service not ready" in message


def _safe_tick_decimal(tick_size: str) -> Decimal:
    try:
        tick = Decimal(str(tick_size).strip())
    except Exception:
        return Decimal("0.01")
    if tick <= 0:
        return Decimal("0.01")
    return tick


def _decimal_exponent(value: Decimal) -> int:
    exponent = value.as_tuple().exponent
    return exponent if isinstance(exponent, int) else 0


def _safe_min_size_decimal(min_size: float) -> Decimal:
    try:
        parsed = Decimal(str(min_size))
    except Exception:
        return Decimal("0")
    if parsed <= 0:
        return Decimal("0")
    return parsed


def _compute_buy_size_step(*, price: Decimal, price_decimals: int, size_precision: int) -> Decimal:
    scale = 10 ** price_decimals
    price_units = int((price * Decimal(scale)).to_integral_value(rounding=ROUND_DOWN))
    divisor = 10 ** (price_decimals + size_precision - 2)
    step_units = divisor // _gcd(max(price_units, 1), divisor)
    return Decimal(step_units) / Decimal(10**size_precision)


def _gcd(left: int, right: int) -> int:
    while right:
        left, right = right, left % right
    return abs(left)


def _floor_to_step(value: Decimal, step: Decimal, precision: int) -> Decimal:
    if value <= 0 or step <= 0:
        return Decimal("0")
    units = (value / step).to_integral_value(rounding=ROUND_DOWN)
    return (units * step).quantize(Decimal(1).scaleb(-precision), rounding=ROUND_DOWN)


def _ceil_to_step(value: Decimal, step: Decimal, precision: int) -> Decimal:
    if value <= 0 or step <= 0:
        return Decimal("0")
    units = (value / step).to_integral_value(rounding=ROUND_UP)
    return (units * step).quantize(Decimal(1).scaleb(-precision), rounding=ROUND_DOWN)


def _format_size_skip_message(
    *,
    stake: Decimal,
    price: Decimal,
    required_size: Decimal,
    min_size: Decimal,
    required_notional: Decimal | None = None,
) -> str:
    if required_notional is None:
        required_notional = (required_size * price).quantize(Decimal("0.01"), rounding=ROUND_UP)
    min_size_text = f"{min_size.normalize():f}" if min_size > 0 else f"{required_size.normalize():f}"
    return (
        "stake below minimum tradable size: "
        f"stake=${float(stake):.2f}, "
        f"price={float(price):.4f}, "
        f"min_size={min_size_text}, "
        f"required_stake>=${float(required_notional):.2f}"
    )
