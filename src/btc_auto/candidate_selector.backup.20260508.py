from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal, Protocol, TypedDict, cast

import httpx

from src.btc_auto import BTCAutoConfig, SignalResult
from src.btc_auto.parallax_activity_feed import ParallaxActivityFeed
from src.btc_auto.ev_engine import (
    BayesianResult,
    calculate_clob_fee_per_share,
    calculate_ev,
    check_brownian_gate,
    check_longshot,
    update_bayesian,
)
from src.btc_auto.market_finder import Market
from src.btc_auto.market_signal_layer import MarketSignalLayer
from src.btc_auto.parallax_models import ParallaxPnLEvent, ParallaxRollingPnL
from src.btc_auto.primary_probability import (
    PrimaryProbabilityEngine,
    PrimaryProbabilityInput,
    build_observations_from_candles,
)
from src.btc_auto.realtime_feed import RealtimeMarketFeed
from src.btc_auto.strategies.copy_trade import CopyTradeStrategy
from src.btc_auto.strategies.models import StrategyDecision
from src.btc_auto.strategies.pair_accumulator import PairAccumulatorStrategy
from src.btc_auto.strategies.smart_ape import SmartApeStrategy
from src.db.engine import get_table

_LOGGER = logging.getLogger(__name__)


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


class CandidateSelector:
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

    async def select_best_opportunity(self, markets: list[Market]) -> Opportunity | None:
        arb_opportunities: list[ArbOpportunity] = []
        dca_opportunities: list[DCAOpportunity] = []
        strategy_opportunities: list[StrategyOpportunity] = []
        momentum_opportunities: list[TradeOpportunity] = []
        self.last_ccxt_errors = 0
        self.last_evaluated_symbols = []
        self.last_symbol_signals = []
        self.last_engines = {}
        self._fee_cache = {}
        self._entry_price_cache = {}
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

            raw_breakdown = signal.breakdown if isinstance(signal.breakdown, dict) else {}
            ml_probability = raw_breakdown.get("ml_probability") if isinstance(raw_breakdown, dict) else None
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
                    ml_probability = float(bm_result.bm_probability)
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

    async def _check_arb(self, market: Market, fee_rate: float) -> ArbOpportunity | None:
        if not self._config.arb.enabled:
            return None

        market_id = str(getattr(market, "market_id", "") or "")
        if market_id in self._parallax_halted_markets:
            return None

        yes = float(market.yes_price)
        no = float(market.no_price)
        combined = yes + no
        if combined >= float(self._config.arb.max_combined_price):
            return None

        max_shares: float | None = None
        parallax_arb = self._config.parallax.arb
        snap = None
        if self._realtime_feed is not None and parallax_arb.enabled:
            self._parallax_pnl.realized_pnl_usdc()
            if float(self._parallax_pnl.realized_loss_usdc) > float(parallax_arb.max_loss_per_hour_usdc):
                return None
            try:
                snap = await self._realtime_feed.get_snapshot(
                    str(market.market_id),
                    str(market.yes_token or ""),
                    str(market.no_token or ""),
                )
            except Exception as exc:
                _LOGGER.warning("[BTCA][ARB] realtime snapshot failed for %s: %s", market_id, exc)
        if snap is not None:
            if snap.best_ask_yes is not None:
                yes = float(snap.best_ask_yes)
            if snap.best_ask_no is not None:
                no = float(snap.best_ask_no)
            combined = yes + no
            if combined > float(parallax_arb.combined_ask_stop):
                self._parallax_halted_markets.add(market_id)
                return None
            if combined >= 1.0 - float(parallax_arb.target_edge):
                return None
            depth_yes = float(getattr(snap, "top_ask_depth_yes", 0.0) or 0.0)
            depth_no = float(getattr(snap, "top_ask_depth_no", 0.0) or 0.0)
            if depth_yes > 0.0 and depth_no > 0.0:
                remaining_budget = max(
                    0.0,
                    float(parallax_arb.max_spend_per_market_usdc) - float(self._parallax_spend_by_market.get(market_id, 0.0)),
                )
                if remaining_budget <= 0.0:
                    return None
                max_shares = min(
                    depth_yes,
                    depth_no,
                    float(parallax_arb.max_taker_fill_usdc) / max(combined, 1e-9),
                    remaining_budget / max(combined, 1e-9),
                )
                if max_shares <= 0.0:
                    return None

        yes_fee = calculate_clob_fee_per_share(yes, fee_rate)
        no_fee = calculate_clob_fee_per_share(no, fee_rate)
        profit_per_unit = 1.0 - combined - yes_fee - no_fee
        if profit_per_unit < float(self._config.arb.min_edge_usdc):
            return None
        expected_profit_usdc = profit_per_unit * max_shares if max_shares is not None else profit_per_unit

        return ArbOpportunity(
            market=market,
            yes_price=yes,
            no_price=no,
            combined_price=combined,
            fee_rate=max(0.0, float(fee_rate)),
            expected_profit_usdc=expected_profit_usdc,
            max_shares=max_shares,
        )

    async def _check_dca(self, market: Market, fee_rate: float) -> DCAOpportunity | None:
        if not self._config.dca.enabled:
            return None

        yes = float(market.yes_price)
        no = float(market.no_price)
        threshold = float(self._config.dca.entry_price_threshold)
        if yes < threshold:
            cheap_side: Literal["YES", "NO"] = "YES"
            cheap_price = yes
        elif no < threshold:
            cheap_side = "NO"
            cheap_price = no
        else:
            return None

        state = await self._read_dca_state(str(market.market_id), cheap_side)
        if state is None:
            state = {"entries": 0, "total_cost": 0.0, "total_size": 0.0}

        entries = max(0, int(self._coerce_float(state.get("entries"), default=0.0)))
        if entries >= int(self._config.dca.max_entries):
            return None

        total_cost = self._coerce_float(state.get("total_cost"), default=0.0)
        total_size = self._coerce_float(state.get("total_size"), default=0.0)
        avg_cost = (total_cost / total_size) if total_size > 0 else 0.0
        if avg_cost > 0.0 and avg_cost >= float(self._config.dca.max_avg_cost):
            return None

        return DCAOpportunity(
            market=market,
            side=cheap_side,
            current_price=cheap_price,
            existing_entries=entries,
            current_avg_cost=avg_cost,
            fee_rate=max(0.0, float(fee_rate)),
        )

    async def _check_strategies(self, market: Market, fee_rate: float) -> StrategyOpportunity | None:
        yes_ask = float(market.yes_price)
        no_ask = float(market.no_price)

        if self._realtime_feed is not None:
            snap = await self._realtime_feed.get_snapshot(
                str(market.market_id),
                str(market.yes_token or ""),
                str(market.no_token or ""),
            )
            if snap is not None and snap.best_ask_yes is not None:
                yes_ask = snap.best_ask_yes
            if snap is not None and snap.best_ask_no is not None:
                no_ask = snap.best_ask_no

        decision: StrategyDecision | None = None

        if self._pair_accumulator is not None and self._config.pair_accumulator.enabled:
            try:
                state = self._pair_accumulator.get_state(market)
                decision = self._pair_accumulator.evaluate(market, state, yes_ask, no_ask)
            except Exception as exc:
                _LOGGER.warning("[BTCA][PAIR_ACC] evaluate failed: %s", exc)

        if decision is None and self._copy_trade_strategy is not None and self._config.parallax.copy_trade.enabled:
            if not self._config.parallax.copy_trade.dry_run:
                try:
                    decision = self._copy_trade_strategy.evaluate(
                        market,
                        yes_ask=yes_ask,
                        no_ask=no_ask,
                    )
                except Exception as exc:
                    _LOGGER.warning("[BTCA][COPY] evaluate failed: %s", exc)
            else:
                try:
                    shadow = self._copy_trade_strategy.evaluate(
                        market,
                        yes_ask=yes_ask,
                        no_ask=no_ask,
                    )
                    if shadow is not None:
                        _LOGGER.info(
                            "[BTCA][COPY] shadow decision market=%s strategy=%s amount=%.2f reason=%s",
                            market.market_id,
                            shadow.strategy,
                            shadow.amount_usdc,
                            shadow.reason,
                        )
                except Exception as exc:
                    _LOGGER.warning("[BTCA][COPY] shadow evaluate failed: %s", exc)

        if decision is None and self._smart_ape_strategy is not None and self._config.smart_ape.enabled:
            if self._config.smart_ape.mode in ("shadow", "confirm", "active"):
                try:
                    round_start = self._smart_ape_strategy.infer_round_start(market)
                    existing = self._smart_ape_strategy.get_position(market)
                    decision = self._smart_ape_strategy.evaluate(
                        market,
                        yes_ask,
                        no_ask,
                        round_start=round_start,
                        existing=existing,
                    )
                except Exception as exc:
                    _LOGGER.warning("[BTCA][SMART_APE] evaluate failed: %s", exc)

        if decision is None:
            return None

        if self._config.smart_ape.mode == "shadow" and decision.strategy == "smart_ape":
            _LOGGER.info(
                "[BTCA][SMART_APE] shadow decision: %s score=%d reason=%s",
                decision.strategy, decision.score, decision.reason,
            )
            return None

        return StrategyOpportunity(
            market=market,
            decision=decision,
            fee_rate=max(0.0, float(fee_rate)),
        )

    def record_strategy_fill(self, opportunity: StrategyOpportunity, position: Any) -> None:
        decision = opportunity.decision
        if decision.outcome not in ("YES", "NO"):
            return
        entry_price = float(getattr(position, "entry_price", 0.0) or 0.0)
        amount_usdc = float(getattr(position, "amount_usdc", 0.0) or 0.0)
        if entry_price <= 0.0 or amount_usdc <= 0.0:
            return
        size_shares = amount_usdc / entry_price
        if decision.strategy == "pair_accumulator" and self._pair_accumulator is not None:
            self._pair_accumulator.record_fill(
                opportunity.market,
                outcome=decision.outcome,
                entry_price=entry_price,
                size_shares=size_shares,
            )
        elif decision.strategy == "copy_trade" and self._copy_trade_strategy is not None:
            self._copy_trade_strategy.record_fill(
                opportunity.market,
                amount_usdc=amount_usdc,
            )
        elif decision.strategy == "smart_ape" and self._smart_ape_strategy is not None:
            self._smart_ape_strategy.record_fill(
                opportunity.market,
                outcome=decision.outcome,
                size_shares=size_shares,
            )

    def record_arb_fills(self, opportunity: ArbOpportunity, positions: list[Any]) -> None:
        market_id = str(getattr(opportunity.market, "market_id", "") or "")
        if not market_id:
            return
        confirmed_spend = 0.0
        for position in positions:
            try:
                confirmed_spend += max(0.0, float(getattr(position, "amount_usdc", 0.0) or 0.0))
            except (TypeError, ValueError):
                continue
        if confirmed_spend <= 0.0:
            return
        self._parallax_spend_by_market[market_id] = (
            float(self._parallax_spend_by_market.get(market_id, 0.0)) + confirmed_spend
        )

    def record_realized_pnl(
        self,
        *,
        market_id: str,
        condition_id: str,
        strategy: str,
        pnl_usdc: float,
        timestamp: datetime | None = None,
    ) -> None:
        ts = timestamp or datetime.now(timezone.utc)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        strategy_name = str(strategy).strip().lower()
        if strategy_name in {"arb", "parallax_arb"}:
            normalized_strategy: Literal["parallax_arb", "parallax_ladder", "copy_trade", "settlement"] = "parallax_arb"
        elif strategy_name in {"parallax_ladder", "ladder"}:
            normalized_strategy = "parallax_ladder"
        elif strategy_name in {"copy_trade", "copy"}:
            normalized_strategy = "copy_trade"
        else:
            normalized_strategy = "settlement"
        self._parallax_pnl.record_event(
            ParallaxPnLEvent(
                market_id=str(market_id or ""),
                condition_id=str(condition_id or ""),
                strategy=normalized_strategy,
                event_type="mark",
                amount_usdc=abs(float(pnl_usdc)),
                realized_pnl_usdc=float(pnl_usdc),
                timestamp=ts,
            )
        )

    def _refresh_parallax_window_state(self, now: datetime | None = None) -> None:
        if not bool(self._config.parallax.arb.enabled):
            return
        current = now or datetime.now(timezone.utc)
        if current.tzinfo is None:
            current = current.replace(tzinfo=timezone.utc)
        window_seconds = max(60, int(self._config.parallax.window.market_window_seconds))
        current_window_open = int(current.timestamp() // window_seconds) * window_seconds
        if self._parallax_window_open_ts == current_window_open:
            return
        self._parallax_window_open_ts = current_window_open
        self._parallax_halted_markets.clear()
        self._parallax_spend_by_market.clear()

    async def _fetch_market_fee(self, market: Market) -> float:
        market_id = str(getattr(market, "market_id", "") or "")
        if market_id in self._fee_cache:
            return self._fee_cache[market_id]

        inline_fee = self._extract_fee_rate(market)
        if inline_fee is not None:
            self._fee_cache[market_id] = inline_fee
            return inline_fee

        fee_rate = 0.02
        token_id = str(getattr(market, "yes_token", "") or "").strip()
        if self._clob_base and token_id:
            try:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    response = await client.get(
                        f"{self._clob_base}/fee-rate",
                        params={"token_id": token_id},
                    )
                if response.status_code == 200:
                    extracted = self._extract_fee_rate(response.json())
                    if extracted is not None:
                        self._fee_cache[market_id] = extracted
                        return extracted
            except Exception:
                pass

        condition_id = str(getattr(market, "condition_id", "") or "").strip()
        if self._clob_base and condition_id:
            try:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    response = await client.get(f"{self._clob_base}/markets/{condition_id}")
                if response.status_code == 200:
                    extracted = self._extract_fee_rate(response.json())
                    if extracted is not None:
                        self._fee_cache[market_id] = extracted
                        return extracted
            except Exception:
                pass

        if not self._gamma_base:
            self._fee_cache[market_id] = fee_rate
            return fee_rate

        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.get(
                    f"{self._gamma_base}/markets",
                    params={"id": market_id, "limit": "1"},
                )
            if response.status_code == 200:
                payload = response.json()
                snapshot: dict[str, Any] | None = None
                if isinstance(payload, list):
                    rows = cast(list[object], payload)
                    for item in rows:
                        if isinstance(item, dict) and str(item.get("id")) == market_id:
                            snapshot = cast(dict[str, Any], item)
                            break
                    if snapshot is None and rows and isinstance(rows[0], dict):
                        snapshot = cast(dict[str, Any], rows[0])
                elif isinstance(payload, dict):
                    snapshot = cast(dict[str, Any], payload)
                extracted = self._extract_fee_rate(snapshot)
                if extracted is not None:
                    fee_rate = extracted
        except Exception:
            fee_rate = 0.02

        self._fee_cache[market_id] = fee_rate
        return fee_rate

    async def _read_dca_state(self, market_id: str, side: str) -> dict[str, Any] | None:
        try:
            table = self._resolve_dca_table()
            response = table.get_item(Key={"pk": f"DCA#{market_id}#{side}", "sk": "STATE"})
            item = response.get("Item") if isinstance(response, dict) else None
            return cast(dict[str, Any], item) if isinstance(item, dict) else None
        except Exception:
            return None

    def _resolve_dca_table(self) -> Any:
        if self._dca_table is None:
            self._dca_table = get_table("btc_auto_dca_state", prefix=self._table_prefix)
        return self._dca_table

    @staticmethod
    def _extract_fee_rate(payload: Any) -> float | None:
        if payload is None:
            return None
        candidates: list[Any] = []
        for key in (
            "base_fee",
            "baseFee",
            "taker_base_fee",
            "takerBaseFee",
            "taker_fee",
            "takerFee",
            "fee_rate",
            "feeRate",
        ):
            candidates.append(getattr(payload, key, None))
            if isinstance(payload, dict):
                candidates.append(payload.get(key))
        if isinstance(payload, dict):
            fees = payload.get("fees")
            if isinstance(fees, dict):
                candidates.extend(
                    [
                        fees.get("taker_base_fee"),
                        fees.get("takerBaseFee"),
                        fees.get("taker"),
                    ]
                )
        for raw in candidates:
            try:
                value = float(raw)
            except (TypeError, ValueError):
                continue
            if value >= 0.0:
                return value
        return None

    @staticmethod
    def _coerce_float(value: Any, *, default: float) -> float:
        try:
            return float(value)
        except (TypeError, ValueError):
            return float(default)

    def _record_symbol_signal(self, symbol: str, signal: SignalResult) -> None:
        self.last_symbol_signals.append(
            {
                "symbol": symbol,
                "direction": str(signal.direction),
                "score": int(signal.score),
                "breakdown": signal.breakdown,
            }
        )

    @staticmethod
    def _resolve_probability(breakdown: dict[str, Any]) -> float | None:
        for key in ("posterior_probability", "primary_probability", "ml_probability", "bm_probability"):
            value = breakdown.get(key)
            if value is None:
                continue
            try:
                return float(value)
            except (TypeError, ValueError):
                continue
        return None

    @staticmethod
    def _primary_skip_allows_fallback(skip_reason: str) -> bool:
        return skip_reason in {
            "missing_strike",
            "insufficient_observations",
            "invalid_price",
        }

    def _apply_market_signal_policy(
        self,
        signal: SignalResult,
        external: Any,
    ) -> bool:
        cfg = self._config.market_signal_layer
        if external is None or not cfg.enabled or cfg.mode == "shadow":
            return False

        fusion = getattr(external, "fusion", None)
        if fusion is None:
            return False

        ext_direction = fusion.direction
        ext_score = float(fusion.score)
        ext_confidence = float(fusion.confidence)
        ext_actionable = bool(fusion.actionable)

        signal.breakdown["external_block_reason"] = ""

        if cfg.mode == "confirm":
            if cfg.block_on_strong_opposition and ext_actionable and signal.direction != "NEUTRAL":
                if ext_direction != signal.direction and ext_direction != "NEUTRAL":
                    signal.breakdown["external_block_reason"] = "strong_opposition"
                    _LOGGER.info(
                        "[BTCA][EXTERNAL] symbol=%s BLOCK external_dir=%s signal_dir=%s score=%.1f",
                        signal.breakdown.get("symbol", ""),
                        ext_direction,
                        signal.direction,
                        ext_score,
                    )
                    return True

        if cfg.mode == "fusion":
            if signal.direction == "NEUTRAL":
                if cfg.allow_neutral_to_signal and ext_actionable:
                    signal.direction = ext_direction
                    signal.score = max(signal.score, int(ext_score))
                    signal.breakdown["external_block_reason"] = "fusion_set_direction"
                    return False
                return False

            if cfg.block_on_strong_opposition and ext_actionable:
                if ext_direction != signal.direction and ext_direction != "NEUTRAL":
                    signal.breakdown["external_block_reason"] = "strong_opposition"
                    _LOGGER.info(
                        "[BTCA][EXTERNAL] symbol=%s BLOCK external_dir=%s signal_dir=%s score=%.1f",
                        signal.breakdown.get("symbol", ""),
                        ext_direction,
                        signal.direction,
                        ext_score,
                    )
                    return True

        return False

    def _apply_external_score_boost(
        self,
        signal: SignalResult,
        external: Any,
    ) -> None:
        cfg = self._config.market_signal_layer
        if external is None or not cfg.enabled or cfg.mode not in {"confirm", "fusion"}:
            return
        fusion = getattr(external, "fusion", None)
        if fusion is None:
            return
        if not fusion.actionable:
            return
        if fusion.direction != signal.direction or fusion.direction == "NEUTRAL":
            return
        ext_score = float(fusion.score)
        boost = min(10.0, max(0.0, (ext_score - cfg.min_fusion_score) * 0.25))
        old_score = signal.score
        signal.score = min(100, int(round(signal.score + boost)))
        signal.breakdown["external_score_boost"] = signal.score - old_score

    def _rank_all(
        self,
        arb: list[ArbOpportunity],
        dca: list[DCAOpportunity],
        strategy_opps: list[StrategyOpportunity],
        momentum: list[TradeOpportunity],
    ) -> Opportunity | None:
        if arb:
            return max(arb, key=lambda item: item.expected_profit_usdc)
        if dca:
            return min(dca, key=lambda item: (item.existing_entries, item.current_price))
        if strategy_opps:
            strategy_opps.sort(key=lambda item: (item.decision.priority, -item.decision.score))
            return strategy_opps[0]
        if momentum:
            momentum.sort(key=self._ranking_key)
            return momentum[0]
        return None

    async def _resolve_entry_price_for_signal(self, direction: str, market: Market) -> tuple[float, str]:
        fallback_price = self._entry_price_for_signal(direction, market)
        token_id = self._token_for_signal(direction, market)
        if not self._clob_base or not token_id:
            return fallback_price, "market_snapshot"

        cached = self._entry_price_cache.get(token_id)
        if cached is not None:
            return cached, "clob_price_sell"

        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.get(
                    f"{self._clob_base}/price",
                    params={"token_id": token_id, "side": "SELL"},
                )
            if response.status_code != 200:
                return fallback_price, "market_snapshot"
            payload = response.json()
        except Exception:
            return fallback_price, "market_snapshot"

        raw_price = payload.get("price") if isinstance(payload, dict) else None
        try:
            if raw_price is None:
                raise TypeError("missing price")
            price = float(cast(Any, raw_price))
        except (TypeError, ValueError):
            return fallback_price, "market_snapshot"
        if not (0.0 < price <= 1.0):
            return fallback_price, "market_snapshot"

        self._entry_price_cache[token_id] = price
        return price, "clob_price_sell"

    @staticmethod
    def _token_for_signal(direction: str, market: Market) -> str | None:
        if str(direction).upper() == "DOWN":
            return str(market.no_token or "").strip() or None
        return str(market.yes_token or "").strip() or None

    @staticmethod
    def _entry_price_for_signal(direction: str, market: Market) -> float:
        if str(direction).upper() == "DOWN":
            return float(market.no_price)
        return float(market.yes_price)

    @staticmethod
    def _ranking_key(opportunity: TradeOpportunity) -> tuple[int, int, datetime, float, str]:
        return (
            -int(opportunity.score),
            -int(opportunity.priority_boost),
            opportunity.market.closes_at,
            -float(opportunity.market.liquidity),
            str(opportunity.symbol),
        )
