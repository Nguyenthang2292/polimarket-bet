from __future__ import annotations

from datetime import datetime, timezone

import pytest

from src.btc_auto import BTCAutoConfig
from src.btc_auto.parallax_models import WalletTradeEvent
from src.btc_auto.strategies.copy_trade import CopyTradeStrategy
from tests.btc_auto.conftest import make_market


def test_copy_trade_strategy_turns_buy_event_into_decision() -> None:
    cfg = BTCAutoConfig.from_mapping(
        {
            "parallax": {
                "copy_trade": {
                    "enabled": True,
                    "size_mode": "fixed",
                    "fixed_usdc": 1.0,
                    "max_usdc_per_trade": 2.0,
                    "max_usdc_per_market": 5.0,
                    "max_usdc_per_hour": 5.0,
                    "max_usdc_total": 5.0,
                    "max_slippage": 0.05,
                    "stale_ms": 10_000,
                    "dry_run": False,
                }
            }
        }
    )
    strategy = CopyTradeStrategy(cfg.parallax.copy_trade)
    market = make_market(market_id="mkt_copy", condition_id="cond_copy", yes_price=0.44, no_price=0.56)
    strategy.ingest(
        WalletTradeEvent(
            target_wallet="0xabc",
            token_id=str(market.yes_token),
            condition_id=str(market.condition_id),
            side="BUY",
            outcome="YES",
            price=0.40,
            size_shares=3.0,
            amount_usdc=1.20,
            timestamp=datetime.now(timezone.utc),
            age_ms=0.0,
            tx_hash="0xtrade1",
        )
    )

    decision = strategy.evaluate(market, yes_ask=0.41, no_ask=0.59)

    assert decision is not None
    assert decision.strategy == "copy_trade"
    assert decision.outcome == "YES"
    assert decision.direction == "UP"
    assert decision.amount_usdc == 1.0
    assert decision.price == pytest.approx(0.42)


def test_copy_trade_budget_commits_only_after_fill() -> None:
    cfg = BTCAutoConfig.from_mapping(
        {
            "parallax": {
                "copy_trade": {
                    "enabled": True,
                    "size_mode": "fixed",
                    "fixed_usdc": 1.0,
                    "max_usdc_per_trade": 1.0,
                    "max_usdc_per_market": 1.0,
                    "max_usdc_per_hour": 1.0,
                    "max_usdc_total": 1.0,
                    "stale_ms": 10_000,
                    "dry_run": False,
                }
            }
        }
    )
    strategy = CopyTradeStrategy(cfg.parallax.copy_trade)
    market = make_market(market_id="mkt_copy_fill", condition_id="cond_copy_fill", yes_price=0.44, no_price=0.56)
    now = datetime.now(timezone.utc)

    strategy.ingest(
        WalletTradeEvent(
            target_wallet="0xabc",
            token_id=str(market.yes_token),
            condition_id=str(market.condition_id),
            side="BUY",
            outcome="YES",
            price=0.40,
            size_shares=3.0,
            amount_usdc=1.20,
            timestamp=now,
            age_ms=0.0,
            tx_hash="0xfill1",
        )
    )
    first = strategy.evaluate(market, yes_ask=0.41, no_ask=0.59, now=now)
    assert first is not None
    assert first.amount_usdc == pytest.approx(1.0)

    strategy.ingest(
        WalletTradeEvent(
            target_wallet="0xabc",
            token_id=str(market.yes_token),
            condition_id=str(market.condition_id),
            side="BUY",
            outcome="YES",
            price=0.40,
            size_shares=3.0,
            amount_usdc=1.20,
            timestamp=now,
            age_ms=0.0,
            tx_hash="0xfill2",
        )
    )
    second = strategy.evaluate(market, yes_ask=0.41, no_ask=0.59, now=now)
    assert second is not None
    assert second.amount_usdc == pytest.approx(1.0)

    strategy.record_fill(market, amount_usdc=1.0, now=now)
    strategy.ingest(
        WalletTradeEvent(
            target_wallet="0xabc",
            token_id=str(market.yes_token),
            condition_id=str(market.condition_id),
            side="BUY",
            outcome="YES",
            price=0.40,
            size_shares=3.0,
            amount_usdc=1.20,
            timestamp=now,
            age_ms=0.0,
            tx_hash="0xfill3",
        )
    )
    third = strategy.evaluate(market, yes_ask=0.41, no_ask=0.59, now=now)
    assert third is None
