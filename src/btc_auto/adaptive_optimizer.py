from __future__ import annotations

import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import Literal

_LOGGER = logging.getLogger(__name__)


class AdaptiveOptimizerMode(str, Enum):
    SHADOW = "shadow"
    SEMI_AUTO = "semi_auto"
    FULL_AUTO = "full_auto"


@dataclass(slots=True)
class AdaptiveOptimizerConfig:
    enabled: bool = False
    mode: Literal["shadow", "semi_auto", "full_auto"] = "shadow"
    interval_seconds: float = 30.0
    max_param_change_pct: float = 10.0


@dataclass(slots=True)
class OptimizerSuggestion:
    param: str
    current: float
    suggested: float
    reason: str
    confidence: float = 0.0


class AdaptiveOptimizer:
    def __init__(self, config: AdaptiveOptimizerConfig | None = None) -> None:
        self._config = config or AdaptiveOptimizerConfig()
        self._last_suggestions: list[OptimizerSuggestion] = []

    @property
    def last_suggestions(self) -> list[OptimizerSuggestion]:
        return list(self._last_suggestions)

    def suggest(
        self,
        *,
        realized_vol: float = 0.0,
        avg_spread: float = 0.0,
        btc_momentum_roc: float = 0.0,
        pair_accumulator_enabled: bool = False,
        smart_ape_enabled: bool = False,
        current_pair_cost: float = 0.975,
        current_window_minutes: int = 2,
    ) -> list[OptimizerSuggestion]:
        if not self._config.enabled:
            return []

        suggestions: list[OptimizerSuggestion] = []

        if pair_accumulator_enabled:
            s = self._suggest_pair_cost(realized_vol, avg_spread, current_pair_cost)
            if s is not None:
                suggestions.append(s)

        if smart_ape_enabled:
            s = self._suggest_smart_ape_window(btc_momentum_roc, current_window_minutes)
            if s is not None:
                suggestions.append(s)

        self._last_suggestions = suggestions
        return suggestions

    def _suggest_pair_cost(
        self,
        realized_vol: float,
        avg_spread: float,
        current_pair_cost: float,
    ) -> OptimizerSuggestion | None:
        current = float(current_pair_cost)
        if realized_vol > 0.5 and avg_spread > 0.02:
            suggested = max(0.96, current - 0.005)
        elif realized_vol < 0.2 and avg_spread < 0.005:
            suggested = min(0.985, current + 0.003)
        else:
            return None
        change_pct = abs(suggested - current) / current * 100
        if change_pct > self._config.max_param_change_pct:
            return None
        return OptimizerSuggestion(
            "pair_accumulator.max_pair_cost",
            current,
            suggested,
            f"vol={realized_vol:.3f} spread={avg_spread:.4f}",
            0.7,
        )

    def _suggest_smart_ape_window(
        self,
        btc_momentum_roc: float,
        current_window_minutes: int,
    ) -> OptimizerSuggestion | None:
        current = float(max(1, int(current_window_minutes)))
        if abs(btc_momentum_roc) > 0.005:
            suggested = min(5.0, current + 1.0)
        elif abs(btc_momentum_roc) < 0.001:
            suggested = max(1.0, current - 1.0)
        else:
            return None
        if int(suggested) == int(current):
            return None
        return OptimizerSuggestion(
            "smart_ape.window_minutes",
            current,
            suggested,
            f"btc_roc={btc_momentum_roc:.4f}",
            0.6,
        )

    def apply(self, suggestions: list[OptimizerSuggestion], is_order_in_flight: bool = False) -> list[OptimizerSuggestion]:
        if self._config.mode != "full_auto":
            return suggestions

        if is_order_in_flight:
            _LOGGER.info("[ADAPTIVE] order in flight - skipping auto-apply")
            return []

        applied: list[OptimizerSuggestion] = []
        for s in suggestions:
            if s.confidence < 0.65:
                continue
            _LOGGER.warning(
                "[ADAPTIVE] applying %s: %.4f -> %.4f (reason=%s)",
                s.param, s.current, s.suggested, s.reason,
            )
            applied.append(s)
        return applied
