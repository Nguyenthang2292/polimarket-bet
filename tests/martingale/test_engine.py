from __future__ import annotations

import pytest

from src.martingale.engine import MartingaleEngine
from src.martingale.strategies.base import AutoSelectContext, MartingaleStrategyEnum


@pytest.fixture
def engine() -> MartingaleEngine:
    return MartingaleEngine()


def _session(strategy: str = "CLASSIC", step: int = 0, state: dict | None = None) -> dict:
    return {
        "strategy": strategy,
        "resolved_strategy": None,
        "step": step,
        "base_stake": 10.0,
        "max_steps": 5,
        "max_exposure_pct": 20.0,
        "strategy_state": state or {},
    }


def test_classic_dispatches(engine: MartingaleEngine) -> None:
    session = _session("CLASSIC", step=1)
    result = engine.apply(
        session=session,
        base_stake=10.0,
        bankroll=1000.0,
        won_last=False,
        auto_ctx=None,
    )
    assert result.stake == pytest.approx(20.0)


def test_auto_resolves_strategy(engine: MartingaleEngine) -> None:
    session = _session("AUTO", step=0)
    ctx = AutoSelectContext(
        confidence_score=0.9,
        liquidity=200_000.0,
        spread=0.01,
        current_step=0,
        drawdown_pct=0.01,
        win_streak=0,
    )
    result = engine.apply(
        session=session,
        base_stake=10.0,
        bankroll=1000.0,
        won_last=False,
        auto_ctx=ctx,
    )
    assert session["resolved_strategy"] == MartingaleStrategyEnum.CLASSIC
    assert result.stake == pytest.approx(10.0)


def test_unknown_strategy_raises(engine: MartingaleEngine) -> None:
    session = _session("UNKNOWN")
    with pytest.raises(ValueError, match="Unknown"):
        engine.apply(
            session=session,
            base_stake=10.0,
            bankroll=1000.0,
            won_last=False,
            auto_ctx=None,
        )
