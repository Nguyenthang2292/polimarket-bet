from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Literal

from src.btc_auto import BTCAutoConfig
from src.btc_auto.ev_engine import calculate_clob_fee_per_share
from src.btc_auto.market_finder import Market
from src.btc_auto.parallax_models import ParallaxPnLEvent, ParallaxRollingPnL
from src.btc_auto.realtime_feed import RealtimeMarketFeed
from src.btc_auto.strategies.copy_trade import CopyTradeStrategy
from src.btc_auto.strategies.pair_accumulator import PairAccumulatorStrategy
from src.btc_auto.strategies.smart_ape import SmartApeStrategy
from src.btc_auto.strategies.models import StrategyDecision

from .models import ArbOpportunity, DCAOpportunity, StrategyOpportunity

_LOGGER = logging.getLogger(__name__)


class CandidateChecksMixin:
    # Instance attributes that should be defined in classes that use this mixin
    _config: BTCAutoConfig
    _realtime_feed: RealtimeMarketFeed | None
    _pair_accumulator: PairAccumulatorStrategy | None
    _smart_ape_strategy: SmartApeStrategy | None
    _copy_trade_strategy: CopyTradeStrategy | None
    _parallax_spend_by_market: dict[str, float]
    _parallax_halted_markets: set[str]
    _parallax_window_open_ts: int | None
    _parallax_pnl: ParallaxRollingPnL
    
    if TYPE_CHECKING:
        async def _read_dca_state(self, market_id: str, side: str) -> dict[str, Any] | None: ...
        @staticmethod
        def _coerce_float(value: Any, *, default: float) -> float: ...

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
