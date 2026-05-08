from __future__ import annotations

from collections.abc import Callable
from typing import Any

from src.btc_auto import BTCAutoConfig
from src.btc_auto.market_signal_layer import MarketSignalLayer
from src.btc_auto.parallax_activity_feed import ParallaxActivityFeed
from src.btc_auto.parallax_models import ParallaxRollingPnL
from src.btc_auto.primary_probability import PrimaryProbabilityEngine
from src.btc_auto.realtime_feed import RealtimeMarketFeed
from src.btc_auto.strategies.copy_trade import CopyTradeStrategy
from src.btc_auto.strategies.pair_accumulator import PairAccumulatorStrategy
from src.btc_auto.strategies.smart_ape import SmartApeStrategy

from .checks import CandidateChecksMixin
from .models import SignalEngineLike, SymbolSignalSnapshot
from .policy import CandidatePolicyMixin
from .pricing import CandidatePricingMixin
from .selection import CandidateSelectionMixin


class CandidateSelector(
    CandidateSelectionMixin,
    CandidateChecksMixin,
    CandidatePricingMixin,
    CandidatePolicyMixin,
):
    def __init__(
        self,
        config: BTCAutoConfig,
        signal_engine_factory: Callable[[str], SignalEngineLike],
        *,
        gamma_base_url: str = "",
        clob_base_url: str = "",
        timeout: float = 10.0,
        dca_table: Any | None = None,
        table_prefix: str | None = None,
        primary_engine: PrimaryProbabilityEngine | None = None,
        market_signal_layer: MarketSignalLayer | None = None,
        realtime_feed: RealtimeMarketFeed | None = None,
        pair_accumulator: PairAccumulatorStrategy | None = None,
        smart_ape_strategy: SmartApeStrategy | None = None,
        copy_trade_feed: ParallaxActivityFeed | None = None,
        copy_trade_strategy: CopyTradeStrategy | None = None,
    ) -> None:
        self._config = config
        self._signal_engine_factory = signal_engine_factory
        self._gamma_base = gamma_base_url.rstrip("/")
        self._clob_base = clob_base_url.rstrip("/")
        self._timeout = timeout
        self._dca_table = dca_table
        self._table_prefix = table_prefix
        self._primary_engine = primary_engine or PrimaryProbabilityEngine(self._config.primary_probability)
        self._market_signal_layer = market_signal_layer
        self._realtime_feed = realtime_feed
        self._pair_accumulator = pair_accumulator
        self._smart_ape_strategy = smart_ape_strategy
        self._copy_trade_feed = copy_trade_feed
        self._copy_trade_strategy = copy_trade_strategy
        self._fee_cache: dict[str, float] = {}
        self._entry_price_cache: dict[str, float] = {}
        self._parallax_spend_by_market: dict[str, float] = {}
        self._parallax_halted_markets: set[str] = set()
        self._parallax_window_open_ts: int | None = None
        self._parallax_pnl = ParallaxRollingPnL(window_seconds=3600)
        self.last_ccxt_errors: int = 0
        self.last_evaluated_symbols: list[str] = []
        self.last_symbol_signals: list[SymbolSignalSnapshot] = []
        # Engine map for the latest cycle: symbol -> engine that already ran get_signal().
        # _tick() reads the engine from here to reuse ML state (_latest_feature_vector)
        # when calling on_trade_result() after trade settlement, without creating a new engine.
        self.last_engines: dict[str, SignalEngineLike] = {}
