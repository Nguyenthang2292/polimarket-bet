from __future__ import annotations

from datetime import datetime, timedelta, timezone

from src.btc_auto.strategies.smart_ape import (
    SmartApeConfig,
    SmartApePosition,
    SmartApeStrategy,
    is_target_market,
)
from tests.btc_auto.conftest import make_market


class TestIsTargetMarket:
    def test_btc_15m_up_down(self) -> None:
        assert is_target_market("Bitcoin up or down in 15 min?") is True

    def test_btc_15m_up_down_reversed(self) -> None:
        assert is_target_market("15 min Bitcoin up down") is True

    def test_not_btc(self) -> None:
        assert is_target_market("Ethereum up or down in 10 min?") is False

    def test_not_15m(self) -> None:
        assert is_target_market("Bitcoin up or down in 30 min?") is False

    def test_no_up_down(self) -> None:
        assert is_target_market("Will Bitcoin hit 100k?") is False


class TestSmartApeStrategy:
    def test_target_market_generates_decision(self) -> None:
        cfg = SmartApeConfig(enabled=True, mode="active")
        strategy = SmartApeStrategy(cfg)
        market = make_market(
            question="Bitcoin up or down in 15 min?",
            yes_price=0.30,
            no_price=0.35,
        )
        result = strategy.evaluate(market, 0.30, 0.35)
        assert result is not None
        assert result.strategy == "smart_ape"
        assert result.outcome == "YES"
        assert result.priority == 4

    def test_no_target_market_returns_none(self) -> None:
        cfg = SmartApeConfig(enabled=True)
        strategy = SmartApeStrategy(cfg)
        market = make_market(question="Will BTC break 100k?")
        result = strategy.evaluate(market, 0.30, 0.35)
        assert result is None

    def test_below_min_payout_ratio(self) -> None:
        cfg = SmartApeConfig(enabled=True, min_payout_ratio=2.0)
        strategy = SmartApeStrategy(cfg)
        market = make_market(
            question="Bitcoin up or down in 15 min?",
            yes_price=0.40,
            no_price=0.40,
        )
        result = strategy.evaluate(market, 0.40, 0.40)
        assert result is None

    def test_asymmetry_cap_blocks_overweight(self) -> None:
        cfg = SmartApeConfig(enabled=True, asymmetry_cap=1.50)
        strategy = SmartApeStrategy(cfg)
        market = make_market(
            question="Bitcoin up or down in 15 min?",
            yes_price=0.30,
            no_price=0.35,
        )
        existing = SmartApePosition(market_id="mkt_1", qty_yes=100.0, qty_no=10.0)
        result = strategy.evaluate(market, 0.30, 0.35, existing=existing)
        assert result is None

    def test_no_side_cheaper(self) -> None:
        cfg = SmartApeConfig(enabled=True)
        strategy = SmartApeStrategy(cfg)
        market = make_market(
            question="Bitcoin up or down in 15 min?",
            yes_price=0.35,
            no_price=0.30,
        )
        result = strategy.evaluate(market, 0.35, 0.30)
        assert result is not None
        assert result.outcome == "NO"

    def test_metadata_includes_payout_and_asymmetry(self) -> None:
        cfg = SmartApeConfig(enabled=True, mode="active")
        strategy = SmartApeStrategy(cfg)
        market = make_market(
            question="Bitcoin up or down in 15 min?",
            yes_price=0.30,
            no_price=0.35,
        )
        result = strategy.evaluate(market, 0.30, 0.35)
        assert result is not None
        assert "payout_ratio" in result.metadata
        assert "asymmetry_cap" in result.metadata
        assert result.metadata["payout_ratio"] > 1.0

    def test_infers_round_start_from_close_and_blocks_after_window(self) -> None:
        cfg = SmartApeConfig(enabled=True, mode="active", window_minutes=2, min_payout_ratio=1.1)
        strategy = SmartApeStrategy(cfg)
        market = make_market(
            question="Bitcoin up or down in 15 min?",
            yes_price=0.30,
            no_price=0.35,
            closes_at=datetime.now(timezone.utc) + timedelta(minutes=1),
        )

        assert strategy.evaluate(market, 0.30, 0.35) is None
