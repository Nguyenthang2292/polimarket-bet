from __future__ import annotations

from datetime import datetime, timezone

from src.btc_auto.sizing_history import (
    HistoricalKellyConfig,
    HistoricalKellySizer,
    KellyStats,
    TradeRecord,
)


def _make_win(strategy: str = "momentum", size: float = 50.0, pnl: float = 10.0) -> TradeRecord:
    return TradeRecord(
        strategy=strategy,
        timestamp=datetime.now(timezone.utc),
        size_usdc=size,
        pnl_usdc=pnl,
    )


def _make_loss(strategy: str = "momentum", size: float = 50.0, pnl: float = -5.0) -> TradeRecord:
    return TradeRecord(
        strategy=strategy,
        timestamp=datetime.now(timezone.utc),
        size_usdc=size,
        pnl_usdc=pnl,
    )


class TestHistoricalKellySizer:
    def test_below_min_sample_size_returns_multiplier_1(self) -> None:
        cfg = HistoricalKellyConfig(enabled=True, min_sample_size=10)
        sizer = HistoricalKellySizer(cfg)
        for _ in range(5):
            sizer.add_trade(_make_win())
        stats = sizer.calculate_kelly()
        assert stats.sample_size == 5
        assert stats.recommended_multiplier == 1.0

    def test_with_enough_samples(self) -> None:
        cfg = HistoricalKellyConfig(
            enabled=True,
            min_sample_size=5,
            lookback_trades=20,
            min_edge=0.0,
        )
        sizer = HistoricalKellySizer(cfg)
        for _ in range(10):
            sizer.add_trade(_make_win())
        for _ in range(5):
            sizer.add_trade(_make_loss())
        stats = sizer.calculate_kelly()
        assert stats.sample_size >= 5
        assert stats.win_rate > 0.0

    def test_recommended_multiplier(self) -> None:
        cfg = HistoricalKellyConfig(
            enabled=True,
            min_sample_size=3,
            lookback_trades=20,
            min_edge=0.0,
        )
        sizer = HistoricalKellySizer(cfg)
        for _ in range(10):
            sizer.add_trade(_make_win(pnl=10.0))
        for _ in range(2):
            sizer.add_trade(_make_loss(pnl=-2.0))
        multiplier = sizer.recommended_multiplier()
        assert multiplier >= 0.5
        assert multiplier <= 3.0

    def test_pair_cost_bonus(self) -> None:
        cfg = HistoricalKellyConfig(enabled=True)
        sizer = HistoricalKellySizer(cfg)
        bonus = sizer.get_strategy_bonus("pair_accumulator", pair_cost=0.96)
        assert bonus > 0.0
        assert bonus <= 0.30

    def test_pair_cost_bonus_no_effect_above_threshold(self) -> None:
        cfg = HistoricalKellyConfig(enabled=True)
        sizer = HistoricalKellySizer(cfg)
        bonus = sizer.get_strategy_bonus("pair_accumulator", pair_cost=0.98)
        assert bonus == 0.0

    def test_smart_ape_payout_bonus(self) -> None:
        cfg = HistoricalKellyConfig(enabled=True)
        sizer = HistoricalKellySizer(cfg)
        bonus = sizer.get_strategy_bonus("smart_ape", payout_ratio=2.0)
        assert bonus > 0.0
        assert bonus <= 0.30

    def test_smart_ape_payout_bonus_not_triggered(self) -> None:
        cfg = HistoricalKellyConfig(enabled=True)
        sizer = HistoricalKellySizer(cfg)
        bonus = sizer.get_strategy_bonus("smart_ape", payout_ratio=1.5)
        assert bonus == 0.0
