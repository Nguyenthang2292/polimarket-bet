from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol, TypedDict

from src.btc_auto import BTCAutoConfig, SignalResult
from src.btc_auto.market_finder import Market

_LOGGER = logging.getLogger(__name__)


class SignalEngineLike(Protocol):
    async def get_signal(self) -> SignalResult: ...


class SymbolSignalSnapshot(TypedDict, total=False):
    symbol: str
    direction: str
    score: int
    breakdown: dict[str, float]
    error: str


@dataclass(slots=True)
class TradeOpportunity:
    """Pure value object that describes a trade opportunity without infrastructure state."""
    symbol: str
    market: Market
    signal: SignalResult
    score: int


class CandidateSelector:
    def __init__(
        self,
        config: BTCAutoConfig,
        signal_engine_factory: Callable[[str], SignalEngineLike],
    ) -> None:
        self._config = config
        self._signal_engine_factory = signal_engine_factory
        self.last_ccxt_errors: int = 0
        self.last_evaluated_symbols: list[str] = []
        self.last_symbol_signals: list[SymbolSignalSnapshot] = []
        # Engine map for the latest cycle: symbol -> engine that already ran get_signal().
        # _tick() reads the engine from here to reuse ML state (_latest_feature_vector)
        # when calling on_trade_result() after trade settlement, without creating a new engine.
        self.last_engines: dict[str, SignalEngineLike] = {}

    async def select_best_opportunity(self, markets: list[Market]) -> TradeOpportunity | None:
        opportunities: list[TradeOpportunity] = []
        self.last_ccxt_errors = 0
        self.last_evaluated_symbols = []
        self.last_symbol_signals = []
        self.last_engines = {}

        for market in markets:
            symbol = str(market.ccxt_symbol or "").strip().upper()
            if not symbol:
                continue

            self.last_evaluated_symbols.append(symbol)
            try:
                signal_engine = self._signal_engine_factory(symbol)
                signal = await signal_engine.get_signal()
                self.last_engines[symbol] = signal_engine
            except Exception as exc:
                self.last_ccxt_errors += 1
                self.last_symbol_signals.append(
                    {
                        "symbol": symbol,
                        "error": str(exc),
                    }
                )
                _LOGGER.warning(
                    "[BTCA] ohlcv fetch failed for %s: %s, skipping symbol",
                    symbol,
                    exc,
                )
                continue

            self.last_symbol_signals.append(
                {
                    "symbol": symbol,
                    "direction": str(signal.direction),
                    "score": int(signal.score),
                    "breakdown": signal.breakdown,
                }
            )

            if signal.direction == "NEUTRAL":
                continue

            opportunities.append(
                TradeOpportunity(
                    symbol=symbol,
                    market=market,
                    signal=signal,
                    score=int(signal.score),
                )
            )

        if not opportunities:
            return None

        opportunities.sort(key=self._ranking_key)
        return opportunities[0]

    @staticmethod
    def _ranking_key(opportunity: TradeOpportunity) -> tuple[int, datetime, float, str]:
        return (
            -int(opportunity.score),
            opportunity.market.closes_at,
            -float(opportunity.market.liquidity),
            str(opportunity.symbol),
        )
