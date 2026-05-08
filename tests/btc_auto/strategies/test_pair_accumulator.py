from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from src.btc_auto.strategies.pair_accumulator import (
    PairAccumulatorConfig,
    PairAccumulatorState,
    PairAccumulatorStrategy,
)
from tests.btc_auto.conftest import make_market


def _make_pair_state(
    *,
    qty_yes: float = 10.0,
    cost_yes: float = 4.5,
    qty_no: float = 10.0,
    cost_no: float = 4.6,
) -> PairAccumulatorState:
    return PairAccumulatorState(
        market_id="mkt_1",
        yes_token="tok_yes",
        no_token="tok_no",
        qty_yes=qty_yes,
        cost_yes=cost_yes,
        qty_no=qty_no,
        cost_no=cost_no,
    )


class TestPairAccumulatorState:
    def test_avg_price_yes(self) -> None:
        state = _make_pair_state(qty_yes=10.0, cost_yes=4.5)
        assert state.avg_price_yes == 0.45

    def test_avg_price_no(self) -> None:
        state = _make_pair_state(qty_no=10.0, cost_no=4.6)
        assert state.avg_price_no == pytest.approx(0.46)

    def test_avg_price_zero_qty(self) -> None:
        state = PairAccumulatorState(market_id="m", yes_token="y", no_token="n")
        assert state.avg_price_yes == 0.0
        assert state.avg_price_no == 0.0

    def test_pair_cost(self) -> None:
        state = _make_pair_state(cost_yes=4.5, cost_no=4.6)
        assert state.pair_cost == pytest.approx(0.45 + 0.46)

    def test_pair_cost_no_legs(self) -> None:
        state = PairAccumulatorState(market_id="m", yes_token="y", no_token="n")
        assert state.pair_cost == 2.0

    def test_hedged_qty(self) -> None:
        state = _make_pair_state(qty_yes=10.0, qty_no=8.0)
        assert state.hedged_qty == 8.0

    def test_locked_profit_unlocked(self) -> None:
        state = _make_pair_state()
        assert state.locked_profit == 0.0

    def test_check_and_lock(self) -> None:
        state = _make_pair_state(qty_yes=100.0, cost_yes=4.5, qty_no=100.0, cost_no=4.6)
        state.check_and_lock(0.975)
        assert state.is_locked is True

    def test_check_and_lock_not_met(self) -> None:
        state = _make_pair_state(cost_yes=9.0, cost_no=9.0)
        state.check_and_lock(0.975)
        assert state.is_locked is False


class TestPairAccumulatorStrategy:
    def test_evaluate_new_position_below_max_pair_cost(self) -> None:
        cfg = PairAccumulatorConfig(enabled=True, max_pair_cost=0.975)
        strategy = PairAccumulatorStrategy(cfg)
        market = make_market(yes_price=0.48, no_price=0.49)
        result = strategy.evaluate(market, None, 0.48, 0.49)
        assert result is not None
        assert result.strategy == "pair_accumulator"
        assert result.outcome in ("YES", "NO")
        assert result.priority == 2

    def test_evaluate_new_position_above_max_pair_cost(self) -> None:
        cfg = PairAccumulatorConfig(enabled=True, max_pair_cost=0.975)
        strategy = PairAccumulatorStrategy(cfg)
        market = make_market()
        result = strategy.evaluate(market, None, 0.50, 0.50)
        assert result is None

    def test_evaluate_improvement_yes(self) -> None:
        cfg = PairAccumulatorConfig(enabled=True, max_pair_cost=0.975)
        strategy = PairAccumulatorStrategy(cfg)
        state = _make_pair_state(qty_yes=10.0, cost_yes=5.0, qty_no=10.0, cost_no=4.5)
        market = make_market(yes_price=0.48, no_price=0.45)
        result = strategy.evaluate(market, state, 0.45, 0.45)
        assert result is not None

    def test_evaluate_no_improvement(self) -> None:
        cfg = PairAccumulatorConfig(enabled=True, max_pair_cost=0.975)
        strategy = PairAccumulatorStrategy(cfg)
        state = _make_pair_state(qty_yes=10.0, cost_yes=5.0, qty_no=10.0, cost_no=4.5)
        market = make_market(yes_price=0.65, no_price=0.65)
        result = strategy.evaluate(market, state, 0.60, 0.60)
        assert result is None

    def test_kill_switch(self) -> None:
        cfg = PairAccumulatorConfig(enabled=True, kill_switch_minutes=1)
        strategy = PairAccumulatorStrategy(cfg)
        state = PairAccumulatorState(
            market_id="mkt_1",
            yes_token="tok_yes",
            no_token="tok_no",
            qty_yes=10.0,
            cost_yes=5.0,
            qty_no=10.0,
            cost_no=4.5,
            created_at=datetime.now(timezone.utc) - timedelta(minutes=5),
        )
        market = make_market(yes_price=0.45, no_price=0.45)
        result = strategy.evaluate(market, state, 0.45, 0.45)
        assert result is None
