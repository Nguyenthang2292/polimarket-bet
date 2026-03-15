from __future__ import annotations

from dataclasses import dataclass

from src.martingale.strategies.base import AutoSelectContext, MartingaleStrategyEnum


@dataclass
class AutoSelectThresholds:
    high_confidence: float = 0.80
    min_liquidity: float = 100_000.0
    wide_spread: float = 0.05
    deep_drawdown: float = 0.07
    min_win_streak: int = 3
    deep_step: int = 4


_DEFAULT_THRESHOLDS = AutoSelectThresholds()


def select_strategy(
    ctx: AutoSelectContext,
    thresholds: AutoSelectThresholds = _DEFAULT_THRESHOLDS,
) -> MartingaleStrategyEnum:
    if ctx.win_streak >= thresholds.min_win_streak:
        return MartingaleStrategyEnum.PAROLI

    if ctx.confidence_score >= thresholds.high_confidence and ctx.liquidity >= thresholds.min_liquidity:
        return MartingaleStrategyEnum.CLASSIC

    if ctx.current_step >= thresholds.deep_step and ctx.drawdown_pct >= thresholds.deep_drawdown:
        return MartingaleStrategyEnum.FIBONACCI

    if ctx.spread >= thresholds.wide_spread:
        return MartingaleStrategyEnum.DALEMBERT

    if ctx.confidence_score >= 0.65:
        return MartingaleStrategyEnum.OSCARS_GRIND

    return MartingaleStrategyEnum.DALEMBERT
