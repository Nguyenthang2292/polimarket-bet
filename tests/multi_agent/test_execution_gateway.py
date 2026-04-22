from __future__ import annotations

import pytest

from src.events.schemas import ExecutionResultEvent, TradeDecisionEvent
from src.execution.quote_resolver import QuoteResolutionError
from src.execution.trade_executor import ExecutionQuote
from src.multi_agent.execution_gateway import PolymarketExecutionGateway


class _FakeResolver:
    def __init__(self, quote: ExecutionQuote | None = None, *, exc: Exception | None = None) -> None:
        self.quote = quote or ExecutionQuote(token_id="yes-1", price=0.51)
        self.exc = exc
        self.calls: list[TradeDecisionEvent] = []

    async def resolve(self, decision: TradeDecisionEvent) -> ExecutionQuote:
        self.calls.append(decision)
        if self.exc is not None:
            raise self.exc
        return self.quote


class _FakeExecutor:
    def __init__(self, result: ExecutionResultEvent | None = None) -> None:
        self.result = result or ExecutionResultEvent(market_id="m1", success=True, order_id="ord-1")
        self.calls: list[tuple[TradeDecisionEvent, ExecutionQuote]] = []

    async def execute_enter(
        self,
        decision: TradeDecisionEvent,
        quote: ExecutionQuote,
    ) -> ExecutionResultEvent:
        self.calls.append((decision, quote))
        return self.result


def _decision() -> TradeDecisionEvent:
    return TradeDecisionEvent(
        market_id="m1",
        action="ENTER",
        side="YES",
        stake_usdc=10.0,
        profile="ensemble",
        sizing_mode="fixed_ensemble",
        reasons=["agent:a1", "agent:a2"],
    )


@pytest.mark.asyncio
async def test_gateway_resolves_quote_then_executes_order() -> None:
    resolver = _FakeResolver()
    executor = _FakeExecutor()
    gateway = PolymarketExecutionGateway(
        quote_resolver=resolver,  # type: ignore[arg-type]
        trade_executor=executor,  # type: ignore[arg-type]
    )
    decision = _decision()

    result = await gateway.execute(decision)

    assert result.success is True
    assert resolver.calls == [decision]
    assert executor.calls[0][0] == decision
    assert executor.calls[0][1].token_id == "yes-1"


@pytest.mark.asyncio
async def test_gateway_propagates_quote_resolution_error() -> None:
    resolver = _FakeResolver(exc=QuoteResolutionError("no quote"))
    executor = _FakeExecutor()
    gateway = PolymarketExecutionGateway(
        quote_resolver=resolver,  # type: ignore[arg-type]
        trade_executor=executor,  # type: ignore[arg-type]
    )

    with pytest.raises(QuoteResolutionError):
        await gateway.execute(_decision())
    assert executor.calls == []
