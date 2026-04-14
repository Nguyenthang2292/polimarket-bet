from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

import structlog

from src.events.schemas import ExecutionResultEvent, TradeDecisionEvent
from src.execution.clob_client import CLOBError
from src.execution.order_builder import LimitOrderRequest, OrderBuilderError

logger = structlog.get_logger()


@dataclass(frozen=True)
class ExecutionQuote:
    token_id: str
    price: float
    tick_size: str = "0.01"
    neg_risk: bool = False
    best_bid: float | None = None
    best_ask: float | None = None
    midpoint: float | None = None
    price_source: str = "unknown"


class _OrderBuilderLike(Protocol):
    def build_limit_order(self, request: LimitOrderRequest) -> Any: ...


class _CLOBClientLike(Protocol):
    async def post_signed_order(self, signed_order: Any) -> Any: ...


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

        size = decision.stake_usdc / quote.price
        if self.maker_execution_manager is not None:
            return await self.maker_execution_manager.execute_enter(
                decision=decision,
                quote=quote,
                size=size,
                order_builder=self.order_builder,
                clob_client=self.clob_client,
            )

        order_side = "BUY"
        try:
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
            result = await self.clob_client.post_signed_order(signed_order)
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
