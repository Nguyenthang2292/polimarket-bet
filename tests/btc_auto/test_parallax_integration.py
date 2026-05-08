from __future__ import annotations

from datetime import datetime, timezone

import asyncio

from src.btc_auto import BTCAutoConfig
from src.btc_auto.candidate_selector import CandidateSelector
from src.btc_auto.parallax_activity_feed import ParallaxActivityFeed
from src.btc_auto.parallax_models import WalletTradeEvent
from src.btc_auto.strategies.copy_trade import CopyTradeStrategy
from tests.btc_auto.conftest import make_market


class _Engine:
    async def get_signal(self):
        from src.btc_auto import SignalResult

        return SignalResult(
            direction="UP",
            score=60,
            breakdown={},
            timestamp=datetime.now(timezone.utc),
        )

    def latest_candles(self):
        return [[0.0, 1.0, 1.0, 1.0, 1.0, 1.0]]


class _FakeFeed:
    def __init__(self, events):
        self._events = list(events)

    async def poll_once(self):
        events = list(self._events)
        self._events.clear()
        return events


def test_selector_prioritizes_copy_trade_over_momentum_when_enabled() -> None:
    cfg = BTCAutoConfig.from_mapping(
        {
            "pair_accumulator": {"enabled": False},
            "smart_ape": {"enabled": False},
            "parallax": {
                "copy_trade": {
                    "enabled": True,
                    "dry_run": False,
                    "size_mode": "fixed",
                    "fixed_usdc": 1.0,
                    "max_usdc_per_trade": 2.0,
                    "max_usdc_per_market": 5.0,
                    "max_usdc_per_hour": 5.0,
                    "max_usdc_total": 5.0,
                    "stale_ms": 10_000,
                    "targets": ["0xabc"],
                }
            },
        }
    )
    market = make_market(market_id="mkt_copy_selector", condition_id="cond_copy_selector", yes_price=0.45, no_price=0.54)
    event = WalletTradeEvent(
        target_wallet="0xabc",
        token_id=str(market.yes_token),
        condition_id=str(market.condition_id),
        side="BUY",
        outcome="YES",
        price=0.40,
        size_shares=2.0,
        amount_usdc=0.80,
        timestamp=datetime.now(timezone.utc),
        age_ms=0.0,
        tx_hash="0xselector-copy",
    )
    selector = CandidateSelector(
        config=cfg,
        signal_engine_factory=lambda _symbol: _Engine(),  # type: ignore[return-value]
        copy_trade_feed=_FakeFeed([event]),
        copy_trade_strategy=CopyTradeStrategy(cfg.parallax.copy_trade),
    )

    best = asyncio.run(selector.select_best_opportunity([market]))

    assert best is not None
    assert best.decision.strategy == "copy_trade"
    assert best.decision.outcome == "YES"
