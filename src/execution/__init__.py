"""Execution clients for Polymarket CLOB interactions."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from src.execution.clob_client import CLOBClient, CLOBError, OrderResult
from src.execution.maker_execution_manager import MakerExecutionConfig, MakerExecutionManager
from src.execution.order_builder import LimitOrderRequest, OrderBuilderError, SignedOrderBuilder
from src.execution.market_close_executor import MarketCloseExecutor, PositionCloseResult
from src.execution.position_take_profit_service import PositionTakeProfitService
from src.execution.position_sync_service import PositionSyncService
from src.execution.quote_resolver import PolymarketQuoteResolver, QuoteResolutionError
from src.execution.trade_executor import ExecutionQuote, TradeExecutor
from src.execution.trades_reader import TradesReader
from src.execution.wallet_position_provider import WalletPosition, WalletPositionProvider

if TYPE_CHECKING:
	from src.execution.worker import ExecutionWorker

__all__ = [
	"CLOBClient",
	"CLOBError",
	"ExecutionQuote",
	"LimitOrderRequest",
	"MakerExecutionConfig",
	"MakerExecutionManager",
	"MarketCloseExecutor",
	"OrderBuilderError",
	"OrderResult",
	"PositionCloseResult",
	"PositionTakeProfitService",
	"PositionSyncService",
	"PolymarketQuoteResolver",
	"QuoteResolutionError",
	"SignedOrderBuilder",
	"TradeExecutor",
	"TradesReader",
	"WalletPosition",
	"WalletPositionProvider",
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
