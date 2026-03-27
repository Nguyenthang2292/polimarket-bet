"""Execution clients for Polymarket CLOB interactions."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from src.execution.clob_client import CLOBClient, CLOBError, OrderResult
from src.execution.order_builder import LimitOrderRequest, OrderBuilderError, SignedOrderBuilder
from src.execution.quote_resolver import PolymarketQuoteResolver, QuoteResolutionError
from src.execution.trade_executor import ExecutionQuote, TradeExecutor

if TYPE_CHECKING:
	from src.execution.worker import ExecutionWorker

__all__ = [
	"CLOBClient",
	"CLOBError",
	"ExecutionQuote",
	"LimitOrderRequest",
	"OrderBuilderError",
	"OrderResult",
	"PolymarketQuoteResolver",
	"QuoteResolutionError",
	"SignedOrderBuilder",
	"TradeExecutor",
	"ExecutionWorker",
	"build_default_worker",
]


def __getattr__(name: str) -> Any:
	if name in {"ExecutionWorker", "build_default_worker"}:
		from src.execution.worker import ExecutionWorker, build_default_worker

		if name == "ExecutionWorker":
			return ExecutionWorker
		return build_default_worker

	raise AttributeError(f"module 'src.execution' has no attribute '{name}'")
