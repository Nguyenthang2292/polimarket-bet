from __future__ import annotations

import asyncio
from datetime import datetime, timezone, timedelta

from src.live_trading.market_snapshot_store import MarketSnapshot, MarketSnapshotStore
from src.live_trading.anomaly_scorer import AnomalyScorer
from src.live_trading.prefilter_queue import PrefilterPriorityQueue, AnomalyScore


def test_market_snapshot_store_push_and_history():
    store = MarketSnapshotStore(max_snapshots_per_market=3)
    now = datetime.now(timezone.utc)
    for i in range(5):
        s = MarketSnapshot(
            market_id="m1",
            implied_prob_yes=0.5 + 0.01 * i,
            volume=10 + i,
            liquidity=100,
            spread=0.02,
            game_start_time=None,
            captured_at=now + timedelta(seconds=i),
        )
        store.push(s)
    hist = store.get_history("m1")
    assert len(hist) == 3


def test_prune_stale():
    store = MarketSnapshotStore(max_snapshots_per_market=2)
    old = datetime.now(timezone.utc) - timedelta(seconds=3600)
    s_old = MarketSnapshot("m_old", 0.5, 1, 1, 0.01, None, old)
    store.push(s_old)
    removed = store.prune_stale(max_age_sec=900)
    assert removed >= 1


def test_anomaly_scorer_basic():
    scorer = AnomalyScorer()
    now = datetime.now(timezone.utc)
    base = MarketSnapshot("m", 0.50, 10.0, 100.0, 0.02, now + timedelta(minutes=30), now)
    history = [
        MarketSnapshot("m", 0.45, 5.0, 90.0, 0.03, now + timedelta(minutes=30), now - timedelta(seconds=60)),
        MarketSnapshot("m", 0.46, 6.0, 95.0, 0.025, now + timedelta(minutes=30), now - timedelta(seconds=30)),
    ]
    score = scorer.compute(base, history, now)
    assert 0.0 <= score.total_score <= 1.0


def test_prefilter_queue_order_and_drain():
    q = PrefilterPriorityQueue(max_size=10)
    q.put(AnomalyScore(total_score=0.2, market_id="a"))
    q.put(AnomalyScore(total_score=0.8, market_id="b"))
    q.put(AnomalyScore(total_score=0.5, market_id="c"))
    items = q.drain(limit=2)
    assert len(items) == 2
    tops = [i.market_id for i in items]
    assert "b" in tops and ("c" in tops or "a" in tops)


def test_prefilter_queue_discards_low_scores_when_full():
    q = PrefilterPriorityQueue(max_size=2)
    q.put(AnomalyScore(total_score=0.9, market_id="top"))
    q.put(AnomalyScore(total_score=0.6, market_id="mid"))
    q.put(AnomalyScore(total_score=0.2, market_id="low"))
    items = q.drain(limit=10)
    assert [item.market_id for item in items] == ["top", "mid"]


class _MockMarket:
    def __init__(self, market_id, implied_prob_yes=0.5, volume=1.0, liquidity=1.0, spread=0.01, game_start_time=None):
        self.market_id = market_id
        self.implied_prob_yes = implied_prob_yes
        self.volume = volume
        self.liquidity = liquidity
        self.spread = spread
        self.game_start_time = game_start_time


class _MockClient:
    def __init__(self, markets):
        self._markets = markets

    async def fetch_sports_markets(self):
        return list(self._markets)


async def _run_fastscanner_once():
    from src.live_trading.fast_scanner import FastScanner
    from src.live_trading.market_snapshot_store import MarketSnapshotStore
    from src.live_trading.prefilter_queue import PrefilterPriorityQueue

    now = datetime.now(timezone.utc)
    markets = [
        _MockMarket("m1", implied_prob_yes=0.2, volume=1.0, liquidity=10.0, spread=0.02, game_start_time=now + timedelta(minutes=30)),
        _MockMarket("m2", implied_prob_yes=0.8, volume=50.0, liquidity=200.0, spread=0.01, game_start_time=now + timedelta(minutes=10)),
    ]
    client = _MockClient(markets)
    store = MarketSnapshotStore(max_snapshots_per_market=5)
    queue = PrefilterPriorityQueue()
    fs = FastScanner(client, store, queue, wake_deep_scan=lambda: None, interval_sec=1, min_liquidity=0)
    # run scan once
    await fs._scan_once()
    items = queue.drain(limit=10)
    # at least zero or more flagged, ensure no exception
    assert isinstance(items, list)


def test_fastscanner_integration_event_loop():
    asyncio.run(_run_fastscanner_once())


def test_fastscanner_first_cycle_requires_history_before_flagging():
    from src.live_trading.fast_scanner import FastScanner
    from src.live_trading.market_snapshot_store import MarketSnapshotStore
    from src.live_trading.prefilter_queue import PrefilterPriorityQueue

    now = datetime.now(timezone.utc)
    client = _MockClient(
        [
            _MockMarket(
                "m1",
                implied_prob_yes=0.8,
                volume=50.0,
                liquidity=200.0,
                spread=0.01,
                game_start_time=now + timedelta(minutes=10),
            )
        ]
    )
    queue = PrefilterPriorityQueue()
    scanner = FastScanner(client, MarketSnapshotStore(max_snapshots_per_market=5), queue, wake_deep_scan=lambda: None, min_liquidity=0)

    asyncio.run(scanner._scan_once())

    assert queue.drain(limit=10) == []


def test_fastscanner_urgent_market_wakes_deep_scan():
    from src.live_trading.fast_scanner import FastScanner
    from src.live_trading.market_snapshot_store import MarketSnapshotStore
    from src.live_trading.prefilter_queue import PrefilterPriorityQueue

    now = datetime.now(timezone.utc)
    baseline = _MockMarket(
        "m-urgent",
        implied_prob_yes=0.10,
        volume=1.0,
        liquidity=100.0,
        spread=0.04,
        game_start_time=now + timedelta(minutes=10),
    )
    spiked = _MockMarket(
        "m-urgent",
        implied_prob_yes=0.90,
        volume=25.0,
        liquidity=100.0,
        spread=0.01,
        game_start_time=now + timedelta(minutes=10),
    )

    class _SequenceClient:
        def __init__(self):
            self._calls = 0

        async def fetch_sports_markets(self):
            self._calls += 1
            return [baseline] if self._calls == 1 else [spiked]

    wake_calls: list[str] = []
    queue = PrefilterPriorityQueue()
    scanner = FastScanner(
        _SequenceClient(),
        MarketSnapshotStore(max_snapshots_per_market=5),
        queue,
        wake_deep_scan=lambda: wake_calls.append("wake"),
        urgent_threshold=0.70,
        min_liquidity=0,
    )

    asyncio.run(scanner._scan_once())
    assert queue.drain(limit=10) == []
    assert wake_calls == []

    asyncio.run(scanner._scan_once())
    flagged = queue.drain(limit=10)
    assert len(flagged) == 1
    assert flagged[0].market_id == "m-urgent"
    assert flagged[0].total_score >= 0.70
    assert wake_calls == ["wake"]
