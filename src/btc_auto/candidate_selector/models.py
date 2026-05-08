from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, TypedDict

from src.btc_auto import SignalResult
from src.btc_auto.market_finder import Market
from src.btc_auto.strategies.models import StrategyDecision


class SignalEngineLike(Protocol):
    async def get_signal(self) -> SignalResult: ...

    def latest_candles(self) -> list[list[float]]: ...


class SymbolSignalSnapshot(TypedDict, total=False):
    symbol: str
    direction: str
    score: int
    breakdown: dict[str, Any]
    error: str


@dataclass(slots=True)
class TradeOpportunity:
    """Pure value object that describes a trade opportunity without infrastructure state."""

    symbol: str
    market: Market
    signal: SignalResult
    score: int
    fee_rate: float = 0.0
    priority_boost: bool = False
    candles: list[list[float]] = field(default_factory=list)


@dataclass(slots=True)
class ArbOpportunity:
    market: Market
    yes_price: float
    no_price: float
    combined_price: float
    fee_rate: float
    expected_profit_usdc: float
    max_shares: float | None = None


@dataclass(slots=True)
class DCAOpportunity:
    market: Market
    side: Literal["YES", "NO"]
    current_price: float
    existing_entries: int
    current_avg_cost: float
    fee_rate: float


@dataclass(slots=True)
class StrategyOpportunity:
    """Wraps a StrategyDecision into the Opportunity union."""

    market: Market
    decision: StrategyDecision
    fee_rate: float = 0.0
    candles: list[list[float]] = field(default_factory=list)


Opportunity = ArbOpportunity | DCAOpportunity | TradeOpportunity | StrategyOpportunity
