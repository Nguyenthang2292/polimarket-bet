from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, cast

from src.btc_auto import BTCAutoConfig, SignalResult
from src.btc_auto.ev_engine import BayesianResult, calculate_ev, check_brownian_gate, check_longshot, update_bayesian
from src.btc_auto.market_finder import Market
from src.btc_auto.market_signal_layer import MarketSignalLayer
from src.btc_auto.parallax_activity_feed import ParallaxActivityFeed
from src.btc_auto.primary_probability import PrimaryProbabilityInput, build_observations_from_candles
from src.btc_auto.primary_probability import PrimaryProbabilityEngine
from src.btc_auto.strategies.copy_trade import CopyTradeStrategy

from .models import ArbOpportunity, DCAOpportunity, Opportunity, StrategyOpportunity, SymbolSignalSnapshot, TradeOpportunity, SignalEngineLike

_LOGGER = logging.getLogger(__name__)


class CandidateSelectionMixin:
    _config: BTCAutoConfig = cast(BTCAutoConfig, None)
    _signal_engine_factory: Callable[[str], SignalEngineLike] = cast(Callable[[str], SignalEngineLike], None)
    _copy_trade_feed: ParallaxActivityFeed | None = None
    _copy_trade_strategy: CopyTradeStrategy | None = None
    _market_signal_layer: MarketSignalLayer | None = None
    _primary_engine: PrimaryProbabilityEngine = cast(PrimaryProbabilityEngine, None)
    _fee_cache: dict[str, float] = {}
    _entry_price_cache: dict[str, float] = {}
    last_ccxt_errors: int = 0
    last_evaluated_symbols: list[str] = []
    last_symbol_signals: list[SymbolSignalSnapshot] = []
    last_engines: dict[str, SignalEngineLike] = {}

    if TYPE_CHECKING:
        def _refresh_parallax_window_state(self, now: datetime | None = None) -> None: ...
        async def _fetch_market_fee(self, market: Market) -> float: ...
        async def _check_arb(self, market: Market, fee_rate: float) -> ArbOpportunity | None: ...
        async def _check_dca(self, market: Market, fee_rate: float) -> DCAOpportunity | None: ...
        async def _check_strategies(self, market: Market, fee_rate: float) -> StrategyOpportunity | None: ...
        @staticmethod
        def _primary_skip_allows_fallback(skip_reason: str) -> bool: ...
        def _record_symbol_signal(self, symbol: str, signal: SignalResult) -> None: ...
        def _apply_market_signal_policy(self, signal: SignalResult, external: Any) -> bool: ...
        @staticmethod
        def _resolve_probability(breakdown: dict[str, object]) -> float | None: ...
        async def _resolve_entry_price_for_signal(self, direction: str, market: Market) -> tuple[float, str]: ...
        def _apply_external_score_boost(self, signal: SignalResult, external: Any) -> None: ...
        def _rank_all(
            self,
            arb: list[ArbOpportunity],
            dca: list[DCAOpportunity],
            strategy_opps: list[StrategyOpportunity],
            momentum: list[TradeOpportunity],
        ) -> Opportunity | None: ...

    async def select_best_opportunity(self, markets: list[Market]) -> Opportunity | None:
        arb_opportunities: list[ArbOpportunity] = []
        dca_opportunities: list[DCAOpportunity] = []
        strategy_opportunities: list[StrategyOpportunity] = []
        momentum_opportunities: list[TradeOpportunity] = []
        self.last_ccxt_errors: int = 0
        self.last_evaluated_symbols: list[str] = []
        self.last_symbol_signals: list[SymbolSignalSnapshot] = []
        self.last_engines: dict[str, SignalEngineLike] = {}
        self._fee_cache: dict[str, float] = {}
        self._entry_price_cache: dict[str, float] = {}
        self._refresh_parallax_window_state()

        if self._copy_trade_feed is not None and self._copy_trade_strategy is not None:
            try:
                for event in await self._copy_trade_feed.poll_once():
                    self._copy_trade_strategy.ingest(event)
            except Exception as exc:
                _LOGGER.warning("[BTCA][COPY] feed poll failed: %s", exc)

        gates_enabled = bool(
            self._config.ev_gate.enabled or self._config.bayesian_gate.enabled
        )

        for market in markets:
            fee_rate = await self._fetch_market_fee(market)
            arb = await self._check_arb(market, fee_rate)
            if arb is not None:
                arb_opportunities.append(arb)

            dca = await self._check_dca(market, fee_rate)
            if dca is not None:
                dca_opportunities.append(dca)

            strategy_opp = await self._check_strategies(market, fee_rate)
            if strategy_opp is not None:
                strategy_opportunities.append(strategy_opp)

            symbol = str(market.ccxt_symbol or "").strip().upper()
            if not symbol:
                continue

            self.last_evaluated_symbols.append(symbol)
            try:
                signal_engine = self._signal_engine_factory(symbol)
                signal = await signal_engine.get_signal()
                candles = signal_engine.latest_candles() if hasattr(signal_engine, "latest_candles") else []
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

            external = None
            if self._market_signal_layer is not None:
                try:
                    external = await self._market_signal_layer.evaluate(
                        market=market,
                        base_signal=signal,
                        candles=candles,
                        now=datetime.now(timezone.utc),
                    )
                except Exception as exc:
                    _LOGGER.warning(
                        "[BTCA][EXTERNAL] failed for %s: %s", symbol, exc,
                    )
                    external = None
            if external is not None:
                signal.breakdown.update(external.breakdown)

            primary_probability: float | None = None
            primary_direction: str | None = None

            if self._config.primary_probability.enabled:
                observations = build_observations_from_candles(candles)
                spot_price = observations[-1].price if observations else 0.0
                primary_result = self._primary_engine.evaluate(
                    PrimaryProbabilityInput(
                        symbol=symbol,
                        current_price=float(spot_price),
                        strike_price=getattr(market, "strike_price", None),
                        closes_at=market.closes_at,
                        observations=observations,
                        market_up_price=float(market.yes_price),
                        market_down_price=float(market.no_price),
                        fee_rate=float(fee_rate),
                    )
                )
                signal.breakdown["primary_enabled"] = 1.0
                signal.breakdown["primary_passes"] = 1.0 if primary_result.passes else 0.0
                signal.breakdown["primary_skip_reason"] = primary_result.skip_reason
                signal.breakdown["primary_up_probability"] = float(primary_result.up_probability)
                signal.breakdown["primary_trade_probability"] = float(primary_result.trade_probability)
                signal.breakdown["primary_base_probability"] = float(primary_result.base_probability)
                signal.breakdown["primary_final_probability"] = float(primary_result.final_probability)
                signal.breakdown["primary_direction"] = primary_result.direction
                signal.breakdown["primary_score"] = float(primary_result.score)
                signal.breakdown["primary_sigma_annual"] = float(primary_result.sigma_annual)
                signal.breakdown["primary_mean_sigma_annual"] = float(primary_result.mean_sigma_annual)
                signal.breakdown["primary_momentum_roc"] = float(primary_result.momentum_roc)
                signal.breakdown["primary_reversion_signal"] = float(primary_result.reversion_signal)
                signal.breakdown["primary_time_remaining_sec"] = float(primary_result.time_remaining_sec)
                signal.breakdown["primary_edge_pp"] = float(primary_result.edge_pp)
                signal.breakdown["primary_margin_pp"] = float(primary_result.margin_pp)
                signal.breakdown["primary_ev"] = float(primary_result.ev)
                signal.breakdown["primary_ev_roi"] = float(primary_result.ev_roi)
                if primary_result.passes:
                    signal.direction = primary_result.direction
                    signal.score = int(primary_result.score)
                    signal.breakdown["primary_probability"] = float(primary_result.trade_probability)
                    signal.breakdown["posterior_probability"] = float(primary_result.trade_probability)
                    signal.breakdown["probability_source"] = "primary_probability"
                    primary_probability = float(primary_result.trade_probability)
                    primary_direction = primary_result.direction
                    _LOGGER.info(
                        "[BTCA][PRIMARY] symbol=%s strike=%s spot=%.2f t_rem=%.0fs p_up=%.4f dir=%s p_trade=%.4f pass=true",
                        symbol,
                        getattr(market, "strike_price", None),
                        float(spot_price),
                        float(primary_result.time_remaining_sec),
                        float(primary_result.up_probability),
                        primary_result.direction,
                        float(primary_result.trade_probability),
                    )
                else:
                    signal.breakdown.pop("primary_probability", None)
                    _LOGGER.info(
                        "[BTCA][PRIMARY] symbol=%s skip=%s strike=%s",
                        symbol,
                        primary_result.skip_reason,
                        getattr(market, "strike_price", None),
                    )
                    if not self._primary_skip_allows_fallback(primary_result.skip_reason):
                        self._record_symbol_signal(symbol, signal)
                        continue

            if self._apply_market_signal_policy(signal, external):
                self._record_symbol_signal(symbol, signal)
                continue

            if signal.direction == "NEUTRAL":
                self._record_symbol_signal(symbol, signal)
                continue

            probability_for_gates = self._resolve_probability(signal.breakdown)
            if gates_enabled and probability_for_gates is None and not self._config.brownian_gate.enabled:
                _LOGGER.info("[BTCA][MLBLOCK] symbol=%s reason=no_probability_source", symbol)
                self._record_symbol_signal(symbol, signal)
                continue

            entry_price, entry_price_source = await self._resolve_entry_price_for_signal(signal.direction, market)
            signal.breakdown["entry_price"] = float(entry_price)
            signal.breakdown["entry_price_source"] = entry_price_source
            priority_boost = False

            if self._config.longshot.enabled:
                longshot = check_longshot(
                    entry_price,
                    self._config.longshot.longshot_max_price,
                    self._config.longshot.nearcertainty_min_price,
                )
                signal.breakdown["longshot_mispricing_pct"] = float(longshot.mispricing_pct)
                signal.breakdown["longshot_priority_boost"] = 1.0 if longshot.priority_boost else 0.0
                if longshot.is_longshot:
                    _LOGGER.info(
                        "[BTCA][LONGSHOT] symbol=%s price=%.4f mispricing_pct=%.2f block=true",
                        symbol,
                        entry_price,
                        longshot.mispricing_pct,
                    )
                    self._record_symbol_signal(symbol, signal)
                    continue
                priority_boost = longshot.priority_boost
                if longshot.priority_boost:
                    _LOGGER.info(
                        "[BTCA][LONGSHOT] symbol=%s price=%.4f mispricing_pct=%.2f priority_boost=true",
                        symbol,
                        entry_price,
                        longshot.mispricing_pct,
                    )

            if self._config.ev_gate.enabled and probability_for_gates is not None:
                ev_result = calculate_ev(
                    entry_price,
                    float(probability_for_gates),
                    self._config.ev_gate.min_ev_threshold,
                    fee_rate=fee_rate,
                )
                signal.breakdown["ev"] = float(ev_result.ev)
                signal.breakdown["ev_roi"] = float(ev_result.roi)
                signal.breakdown["fee_rate"] = float(fee_rate)
                signal.breakdown["ev_passes"] = 1.0 if ev_result.passes else 0.0
                _LOGGER.info(
                    "[BTCA][EV] symbol=%s price=%.4f p=%.4f fee=%.4f ev=%.6f roi=%.4f passes=%s",
                    symbol,
                    entry_price,
                    float(ev_result.your_probability),
                    float(fee_rate),
                    float(ev_result.ev),
                    float(ev_result.roi),
                    ev_result.passes,
                )
                if not ev_result.passes:
                    self._record_symbol_signal(symbol, signal)
                    continue

            if self._config.bayesian_gate.enabled and probability_for_gates is not None:
                bayes: BayesianResult = update_bayesian(
                    prior=float(probability_for_gates),
                    signal=signal,
                    market=market,
                    config=self._config.bayesian_gate,
                )
                signal.breakdown["bayesian_prior"] = float(bayes.prior)
                signal.breakdown["posterior_probability"] = float(bayes.posterior)
                signal.breakdown["bayesian_evidence"] = [item.to_dict() for item in bayes.evidence_log]
                signal.breakdown["probability_source"] = "bayesian_posterior"
                _LOGGER.info(
                    "[BTCA][BAYES] symbol=%s prior=%.4f posterior=%.4f evidence=%s",
                    symbol,
                    float(bayes.prior),
                    float(bayes.posterior),
                    [item.label for item in bayes.evidence_log],
                )
            elif probability_for_gates is not None:
                signal.breakdown["posterior_probability"] = float(probability_for_gates)

            if self._config.brownian_gate.enabled:
                closes_at = market.closes_at
                if closes_at.tzinfo is None:
                    closes_at = closes_at.replace(tzinfo=timezone.utc)
                now = datetime.now(timezone.utc)
                time_remaining = max(0.0, (closes_at - now).total_seconds())
                bm_result = check_brownian_gate(
                    direction=str(signal.direction),
                    candles=candles,
                    time_remaining_sec=time_remaining,
                    entry_price=entry_price,
                    config=self._config.brownian_gate,
                )
                signal.breakdown["bm_probability"] = float(bm_result.bm_probability)
                signal.breakdown["bm_realized_vol"] = float(bm_result.realized_vol)
                signal.breakdown["bm_btc_delta_pct"] = float(bm_result.btc_delta_pct)
                signal.breakdown["bm_time_remaining_sec"] = float(bm_result.time_remaining_sec)
                signal.breakdown["bm_directional_aligned"] = 1.0 if bm_result.directional_aligned else 0.0
                signal.breakdown["bm_passes_probability"] = 1.0 if bm_result.passes_probability else 0.0
                signal.breakdown["bm_passes_margin_of_safety"] = 1.0 if bm_result.passes_margin_of_safety else 0.0
                signal.breakdown["bm_passes"] = 1.0 if bm_result.passes else 0.0
                signal.breakdown["bm_skip_reason"] = bm_result.skip_reason
                _LOGGER.info(
                    "[BTCA][BM] symbol=%s delta=%.4f vol=%.4f t_rem=%.0fs bm_prob=%.4f aligned=%s passes_prob=%s passes_mos=%s skip=%s",
                    symbol,
                    float(bm_result.btc_delta_pct),
                    float(bm_result.realized_vol),
                    float(bm_result.time_remaining_sec),
                    float(bm_result.bm_probability),
                    bm_result.directional_aligned,
                    bm_result.passes_probability,
                    bm_result.passes_margin_of_safety,
                    bm_result.skip_reason,
                )

                if probability_for_gates is None and bm_result.passes:
                    probability_for_gates = float(bm_result.bm_probability)
                    signal.breakdown["ml_probability"] = float(bm_result.bm_probability)
                    signal.breakdown["posterior_probability"] = float(bm_result.bm_probability)
                    signal.breakdown["probability_source"] = "brownian_motion"
                    _LOGGER.info(
                        "[BTCA][BM] symbol=%s bm_as_primary_prob=%.4f reason=ml_cold_start",
                        symbol,
                        float(bm_result.bm_probability),
                    )

                if not bm_result.passes:
                    _LOGGER.info(
                        "[BTCA][BM] symbol=%s bm_gate=BLOCK reason=%s",
                        symbol,
                        bm_result.skip_reason,
                    )
                    self._record_symbol_signal(symbol, signal)
                    continue

                if self._config.primary_probability.require_confirmation and primary_probability is not None:
                    bm_direction = "UP" if signal.direction == "UP" else "DOWN"
                    if abs(primary_probability - float(bm_result.bm_probability)) > float(
                        self._config.primary_probability.confirmation_max_divergence_pp
                    ):
                        _LOGGER.info(
                            "[BTCA][PRIMARY] symbol=%s skip=confirmation_divergence source=brownian primary=%.4f bm=%.4f",
                            symbol,
                            primary_probability,
                            float(bm_result.bm_probability),
                        )
                        self._record_symbol_signal(symbol, signal)
                        continue
                    if primary_direction and bm_direction != primary_direction:
                        _LOGGER.info(
                            "[BTCA][PRIMARY] symbol=%s skip=confirmation_divergence source=brownian_direction primary_dir=%s bm_dir=%s",
                            symbol,
                            primary_direction,
                            bm_direction,
                        )
                        self._record_symbol_signal(symbol, signal)
                        continue

            self._apply_external_score_boost(signal, external)
            self._record_symbol_signal(symbol, signal)

            momentum_opportunities.append(
                TradeOpportunity(
                    symbol=symbol,
                    market=market,
                    signal=signal,
                    score=int(signal.score),
                    fee_rate=fee_rate,
                    priority_boost=priority_boost,
                    candles=candles,
                )
            )

        return self._rank_all(arb_opportunities, dca_opportunities, strategy_opportunities, momentum_opportunities)
