from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Literal

_LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class HistoricalKellyConfig:
    enabled: bool = False
    min_sample_size: int = 10
    lookback_trades: int = 50
    max_size_multiplier: float = 2.0
    min_edge: float = 0.02


@dataclass(slots=True)
class TradeRecord:
    strategy: Literal[
        "arb",
        "pair_accumulator",
        "dca",
        "smart_ape",
        "primary_probability",
        "momentum",
    ]
    timestamp: datetime
    size_usdc: float
    pnl_usdc: float
    pair_cost: float | None = None
    payout_ratio: float | None = None


@dataclass(slots=True)
class KellyStats:
    sample_size: int = 0
    win_rate: float = 0.0
    avg_win: float = 0.0
    avg_loss: float = 0.0
    edge: float = 0.0
    kelly_fraction: float = 0.0
    recommended_multiplier: float = 1.0


class HistoricalKellySizer:
    def __init__(self, config: HistoricalKellyConfig | None = None) -> None:
        self._config = config or HistoricalKellyConfig()
        self._trades: list[TradeRecord] = []

    @property
    def trades(self) -> list[TradeRecord]:
        return list(self._trades)

    def add_trade(self, record: TradeRecord) -> None:
        self._trades.append(record)
        if len(self._trades) > self._config.lookback_trades * 2:
            self._trades = self._trades[-self._config.lookback_trades * 2:]

    def calculate_kelly(self) -> KellyStats:
        recent = self._trades[-self._config.lookback_trades:]
        stats = KellyStats()

        if len(recent) < self._config.min_sample_size:
            stats.sample_size = len(recent)
            stats.recommended_multiplier = 1.0
            return stats

        wins = [t for t in recent if t.pnl_usdc > 0]
        losses = [t for t in recent if t.pnl_usdc <= 0]
        stats.sample_size = len(recent)
        stats.win_rate = len(wins) / len(recent) if recent else 0.0

        if wins:
            stats.avg_win = sum(t.pnl_usdc / t.size_usdc for t in wins if t.size_usdc > 0) / len(wins)
        if losses:
            stats.avg_loss = abs(sum(t.pnl_usdc / t.size_usdc for t in losses if t.size_usdc > 0)) / len(losses)

        loss_rate = 1.0 - stats.win_rate
        stats.edge = (stats.win_rate * stats.avg_win) - (loss_rate * stats.avg_loss)

        if stats.avg_loss > 0:
            odds = stats.avg_win / stats.avg_loss
            stats.kelly_fraction = ((stats.win_rate * odds) - loss_rate) / odds if odds > 0 else 0.0
        else:
            stats.kelly_fraction = 0.0

        adjusted = stats.kelly_fraction * 0.25

        if stats.edge < self._config.min_edge:
            stats.recommended_multiplier = 1.0
        elif adjusted <= 0:
            stats.recommended_multiplier = 0.5
        else:
            stats.recommended_multiplier = min(1.0 + adjusted, self._config.max_size_multiplier)

        return stats

    def recommended_multiplier(self) -> float:
        stats = self.calculate_kelly()
        return stats.recommended_multiplier

    def get_strategy_bonus(self, strategy: str, pair_cost: float | None = None, payout_ratio: float | None = None) -> float:
        bonus = 0.0
        if strategy in ("arb", "pair_accumulator") and pair_cost is not None and pair_cost < 0.97:
            bonus = (0.97 - pair_cost) * 5
            bonus = min(bonus, 0.30)
        if strategy == "smart_ape" and payout_ratio is not None and payout_ratio > 1.8:
            bonus = (payout_ratio - 1.8) * 0.5
            bonus = min(bonus, 0.30)
        return bonus
