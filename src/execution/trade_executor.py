from __future__ import annotations

from dataclasses import dataclass

import structlog

from src.events.schemas import ExecutionResultEvent, TradeDecisionEvent
from src.execution.clob_client import CLOBClient, CLOBError
from src.execution.order_builder import LimitOrderRequest, OrderBuilderError, SignedOrderBuilder

logger = structlog.get_logger()


@dataclass(frozen=True)
class ExecutionQuote:
    token_id: str
    price: float
    tick_size: str = "0.01"
    neg_risk: bool = False


class TradeExecutor:
    """Execute ENTER decisions by signing and posting CLOB orders."""

    def __init__(self, order_builder: SignedOrderBuilder, clob_client: CLOBClient):
        self.order_builder = order_builder
        self.clob_client = clob_client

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
            success=result.success,
            fill_price=result.fill_price,
            fill_size=result.fill_size,
            error_message=result.error,
        )
