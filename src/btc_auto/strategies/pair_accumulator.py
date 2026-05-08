from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal

from src.btc_auto.market_finder import Market
from src.btc_auto.strategies.models import StrategyDecision

_LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class PairAccumulatorConfig:
    enabled: bool = False
    max_pair_cost: float = 0.975
    min_improvement: float = 0.001
    balance_ratio_threshold: float = 1.30
    max_position_usdc: float = 500.0
    kill_switch_minutes: int = 15
    trend_filter_enabled: bool = True


@dataclass(slots=True)
class PairAccumulatorState:
    market_id: str
    yes_token: str
    no_token: str
    qty_yes: float = 0.0
    cost_yes: float = 0.0
    qty_no: float = 0.0
    cost_no: float = 0.0
    pending_qty_yes: float = 0.0
    pending_qty_no: float = 0.0
    is_locked: bool = False
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    @property
    def avg_price_yes(self) -> float:
        return self.cost_yes / self.qty_yes if self.qty_yes > 0 else 0.0

    @property
    def avg_price_no(self) -> float:
        return self.cost_no / self.qty_no if self.qty_no > 0 else 0.0

    @property
    def pair_cost(self) -> float:
        if self.qty_yes > 0 and self.qty_no > 0:
            return self.avg_price_yes + self.avg_price_no
        return 2.0

    @property
    def hedged_qty(self) -> float:
        return min(self.qty_yes, self.qty_no)

    @property
    def locked_profit(self) -> float:
        if not self.is_locked:
            return 0.0
        return self.hedged_qty - (self.cost_yes + self.cost_no)

    def check_and_lock(self, max_pair_cost: float) -> None:
        total_cost = self.cost_yes + self.cost_no
        if self.pair_cost < max_pair_cost and self.hedged_qty > total_cost:
            self.is_locked = True


class PairAccumulatorStrategy:
    def __init__(self, config: Any | None = None) -> None:
        self._config = config or PairAccumulatorConfig()
        self._states: dict[str, PairAccumulatorState] = {}

    @staticmethod
    def _market_id(value: Market | str) -> str:
        if isinstance(value, str):
            return value
        return str(value.market_id)

    def get_state(self, market: Market | str) -> PairAccumulatorState | None:
        return self._states.get(self._market_id(market))

    def set_state(self, state: PairAccumulatorState) -> None:
        self._states[str(state.market_id)] = state

    def record_fill(
        self,
        market: Market,
        *,
        outcome: Literal["YES", "NO"],
        entry_price: float,
        size_shares: float,
    ) -> PairAccumulatorState:
        market_id = str(market.market_id)
        state = self._states.get(market_id)
        if state is None:
            state = PairAccumulatorState(
                market_id=market_id,
                yes_token=str(market.yes_token or ""),
                no_token=str(market.no_token or ""),
            )
            self._states[market_id] = state

        price = max(0.0, float(entry_price))
        qty = max(0.0, float(size_shares))
        if outcome == "YES":
            state.qty_yes += qty
            state.cost_yes += price * qty
            state.pending_qty_yes = max(0.0, state.pending_qty_yes - qty)
        else:
            state.qty_no += qty
            state.cost_no += price * qty
            state.pending_qty_no = max(0.0, state.pending_qty_no - qty)
        state.updated_at = datetime.now(timezone.utc)
        state.check_and_lock(float(self._config.max_pair_cost))
        return state

    @staticmethod
    def _current_pair_cost(state: PairAccumulatorState | None, yes_ask: float, no_ask: float) -> float:
        if state is not None and state.qty_yes > 0 and state.qty_no > 0:
            return state.pair_cost
        return yes_ask + no_ask

    @staticmethod
    def _new_pair_cost(
        state: PairAccumulatorState | None,
        *,
        side: Literal["YES", "NO"],
        yes_ask: float,
        no_ask: float,
    ) -> float:
        if state is None:
            return yes_ask + no_ask

        if side == "YES":
            new_avg_yes = ((state.cost_yes + yes_ask) / (state.qty_yes + 1.0)) if state.qty_yes > 0 else yes_ask
            avg_no = state.avg_price_no if state.qty_no > 0 else no_ask
            return new_avg_yes + avg_no

        avg_yes = state.avg_price_yes if state.qty_yes > 0 else yes_ask
        new_avg_no = ((state.cost_no + no_ask) / (state.qty_no + 1.0)) if state.qty_no > 0 else no_ask
        return avg_yes + new_avg_no

    def _remaining_budget(self, state: PairAccumulatorState | None, yes_ask: float, no_ask: float) -> float:
        if state is None:
            return float(self._config.max_position_usdc)
        exposure = (
            state.cost_yes
            + state.cost_no
            + (state.pending_qty_yes * yes_ask)
            + (state.pending_qty_no * no_ask)
        )
        return max(0.0, float(self._config.max_position_usdc) - float(exposure))

    def evaluate(
        self,
        market: Market,
        state: PairAccumulatorState | None,
        yes_ask: float,
        no_ask: float,
    ) -> StrategyDecision | None:
        if state is not None and state.is_locked:
            return None

        if state is not None:
            age_min = (datetime.now(timezone.utc) - state.created_at).total_seconds() / 60
            if age_min > self._config.kill_switch_minutes:
                _LOGGER.warning(
                    "[PAIR_ACC] kill_switch market=%s age=%.1fmin -- log only, no forced sell",
                    market.market_id,
                    age_min,
                )
                return None

        current_pair_cost = self._current_pair_cost(state, yes_ask, no_ask)
        new_pair_cost_yes = self._new_pair_cost(state, side="YES", yes_ask=yes_ask, no_ask=no_ask)
        new_pair_cost_no = self._new_pair_cost(state, side="NO", yes_ask=yes_ask, no_ask=no_ask)
        improvement_yes = current_pair_cost - new_pair_cost_yes
        improvement_no = current_pair_cost - new_pair_cost_no

        has_complete_pair = bool(state is not None and state.qty_yes > 0 and state.qty_no > 0)
        buy_yes_candidate = new_pair_cost_yes < self._config.max_pair_cost and (
            not has_complete_pair or improvement_yes >= self._config.min_improvement
        )
        buy_no_candidate = new_pair_cost_no < self._config.max_pair_cost and (
            not has_complete_pair or improvement_no >= self._config.min_improvement
        )

        qty_yes = (state.qty_yes + state.pending_qty_yes) if state else 0.0
        qty_no = (state.qty_no + state.pending_qty_no) if state else 0.0
        ratio = (qty_yes + 1.0) / (qty_no + 1.0)

        if buy_yes_candidate and buy_no_candidate:
            if ratio > self._config.balance_ratio_threshold:
                side: Literal["YES", "NO"] = "NO"
            elif 1.0 / ratio > self._config.balance_ratio_threshold:
                side = "YES"
            else:
                side = "YES" if improvement_yes > improvement_no else "NO"
        elif buy_yes_candidate and ratio < self._config.balance_ratio_threshold:
            side = "YES"
        elif buy_no_candidate and 1.0 / ratio < self._config.balance_ratio_threshold:
            side = "NO"
        else:
            return None

        remaining_budget = self._remaining_budget(state, yes_ask, no_ask)
        if remaining_budget <= 0.0:
            return None

        price = yes_ask if side == "YES" else no_ask
        amount_usdc = min(float(self._config.max_position_usdc), remaining_budget)
        return StrategyDecision(
            strategy="pair_accumulator",
            direction="NEUTRAL",
            outcome=side,
            token_id=market.yes_token if side == "YES" else market.no_token,
            price=price,
            amount_usdc=amount_usdc,
            score=80,
            confidence=max(0.0, 1.0 - min(new_pair_cost_yes, new_pair_cost_no)),
            priority=2,
            reason=f"pair_acc side={side} pair_cost={current_pair_cost:.4f}",
            metadata={
                "pair_cost": current_pair_cost,
                "new_pair_cost_yes": new_pair_cost_yes,
                "new_pair_cost_no": new_pair_cost_no,
                "balance_ratio": ratio,
                "improvement_yes": improvement_yes,
                "improvement_no": improvement_no,
            },
        )
