from __future__ import annotations

import asyncio
from datetime import datetime, timezone, timedelta

from src.gui.event_bus import AppEventBus
from src.live_trading.prefilter_queue import PrefilterPriorityQueue, AnomalyScore
from src.live_trading.market_snapshot_store import MarketSnapshotStore
from src.live_trading.fast_scanner import FastScanner
from src.live_trading.runtime import LiveTradingRuntime


class SimpleMarket:
    def __init__(self, market_id, implied_prob_yes=0.5, volume=1.0, liquidity=1.0, spread=0.01, game_start_time=None):
        self.market_id = market_id
        self.implied_prob_yes = implied_prob_yes
        self.volume = volume
        self.liquidity = liquidity
        self.spread = spread
        self.game_start_time = game_start_time
        # resolve_time used by filter_markets_for_live_trading; set to start + 2h if provided
        if game_start_time is not None:
            self.resolve_time = game_start_time + timedelta(hours=2)
        else:
            self.resolve_time = None


class MockClient:
    def __init__(self, markets):
        self._markets = markets

    async def fetch_sports_markets(self):
        return list(self._markets)


class MockEnrichment:
    def __init__(self, calls_list: list):
        self.calls = calls_list

    async def enrich_only(self, event):
        # record market id and return a failed enrichment signal to force SKIP
        self.calls.append(str(event.market_id))
        class Sig:  # minimal signal
            enrichment_status = "failed"
            agreement_ratio = None
            confidence_score = None
            predicted_yes_probability = None
            source_quality = None
            enrichment_source = None
            degraded = False
            missing_sources = []
            penalty_applied = 0.0
            fallback_used = False
            def __getattr__(self, _name):
                return None
        return Sig()


def test_runtime_drains_prefilter_queue_and_enriches_priority_first():
    # Build two markets
    now = datetime.now(timezone.utc)
    m1 = SimpleMarket("m1", implied_prob_yes=0.4, volume=5.0, liquidity=50_000.0, spread=0.02, game_start_time=now + timedelta(minutes=60))
    m2 = SimpleMarket("m2", implied_prob_yes=0.6, volume=20.0, liquidity=100_000.0, spread=0.01, game_start_time=now + timedelta(minutes=10))

    client = MockClient([m1, m2])
    queue = PrefilterPriorityQueue()
    # Put high-score for m2 so it should be enriched first
    queue.put(AnomalyScore(total_score=0.9, market_id="m2"))

    calls = []
    enrichment = MockEnrichment(calls)

    runtime = LiveTradingRuntime(
        bus=AppEventBus(),
        tp_cancelling=None,
        iching_filter=None,
        dynamo_reader=None,
        market_client=client,
        enrichment_service=enrichment,
        trade_executor=None,
        quote_resolver=None,
        profile_loader=lambda name: type(
            "P",
            (),
            {
                "name": "test",
                "max_stake_trade_pct": 1.0,
                "max_loss_day_pct": 10.0,
                "max_open_positions": 10,
                "kelly_fraction": 0.5,
                "kelly_cap_pct": 10.0,
            },
        ),
        open_position_counter=None,
        poll_seconds=1.0,
        market_limit=5,
        provider_circuit=None,
        prefilter_queue=queue,
    )

    # Run one cycle
    asyncio.run(runtime.run_cycle())

    # enrichment.calls should show m2 first, then m1
    assert len(calls) >= 2
    assert calls[0] == "m2"
