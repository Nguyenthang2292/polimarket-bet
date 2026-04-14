from __future__ import annotations

from src.martingale.auto_selector import AutoSelectThresholds, select_strategy
from src.martingale.strategies.base import AutoSelectContext, MartingaleStrategyEnum


def _as_float(value: object) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    return float(str(value))


def _as_int(value: object) -> int:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    return int(str(value))


def _ctx(**kwargs) -> AutoSelectContext:
    defaults: dict[str, object] = {
        "confidence_score": 0.50,
        "liquidity": 50_000.0,
        "spread": 0.02,
        "current_step": 0,
        "drawdown_pct": 0.02,
        "win_streak": 0,
    }
    defaults.update(kwargs)
    return AutoSelectContext(
        confidence_score=_as_float(defaults["confidence_score"]),
        liquidity=_as_float(defaults["liquidity"]),
        spread=_as_float(defaults["spread"]),
        current_step=_as_int(defaults["current_step"]),
        drawdown_pct=_as_float(defaults["drawdown_pct"]),
        win_streak=_as_int(defaults["win_streak"]),
    )


def test_win_streak_selects_paroli() -> None:
    ctx = _ctx(win_streak=3)
    assert select_strategy(ctx) == MartingaleStrategyEnum.PAROLI


def test_high_confidence_high_liquidity_selects_classic() -> None:
    ctx = _ctx(confidence_score=0.85, liquidity=200_000.0)
    assert select_strategy(ctx) == MartingaleStrategyEnum.CLASSIC


def test_deep_drawdown_deep_step_selects_fibonacci() -> None:
    ctx = _ctx(current_step=5, drawdown_pct=0.10)
    assert select_strategy(ctx) == MartingaleStrategyEnum.FIBONACCI


def test_wide_spread_selects_dalembert() -> None:
    ctx = _ctx(spread=0.10)
    assert select_strategy(ctx) == MartingaleStrategyEnum.DALEMBERT


def test_moderate_confidence_selects_oscars_grind() -> None:
    ctx = _ctx(confidence_score=0.70)
    assert select_strategy(ctx) == MartingaleStrategyEnum.OSCARS_GRIND


def test_default_selects_dalembert() -> None:
    ctx = _ctx()
    assert select_strategy(ctx) == MartingaleStrategyEnum.DALEMBERT


def test_custom_thresholds() -> None:
    thresholds = AutoSelectThresholds(min_win_streak=5)
    ctx = _ctx(win_streak=3)
    assert select_strategy(ctx, thresholds) != MartingaleStrategyEnum.PAROLI
