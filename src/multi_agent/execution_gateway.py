from __future__ import annotations

from typing import Protocol

from src.events.schemas import ExecutionResultEvent, TradeDecisionEvent
from src.execution.quote_resolver import PolymarketQuoteResolver
from src.execution.trade_executor import TradeExecutor


class ExecutionGateway(Protocol):
    async def execute(self, decision: TradeDecisionEvent) -> ExecutionResultEvent: ...


class PolymarketExecutionGateway:
    def __init__(
        self,
        quote_resolver: PolymarketQuoteResolver,
        trade_executor: TradeExecutor,
    ) -> None:
        self._resolver = quote_resolver
        self._executor = trade_executor

    async def execute(self, decision: TradeDecisionEvent) -> ExecutionResultEvent:
        quote = await self._resolver.resolve(decision)
        return await self._executor.execute_enter(decision, quote)
