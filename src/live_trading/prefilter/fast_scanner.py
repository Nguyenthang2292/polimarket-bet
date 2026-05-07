from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Callable

import structlog

from .market_snapshot_store import MarketSnapshot, MarketSnapshotStore
from .prefilter_queue import PrefilterPriorityQueue
from .anomaly_scorer import AnomalyScorer, SignalWeights

logger = structlog.get_logger()


class FastScanner:
    def __init__(
        self,
        market_client,
        snapshot_store: MarketSnapshotStore,
        priority_queue: PrefilterPriorityQueue,
        wake_deep_scan: Callable[[], None],
        interval_sec: float = 60.0,
        flag_threshold: float = 0.40,
        urgent_threshold: float = 0.70,
        price_delta_weight: float = 0.35,
        volume_spike_weight: float = 0.30,
        event_proximity_weight: float = 0.20,
        spread_compression_weight: float = 0.15,
        price_delta_ceiling: float = 0.10,
        volume_spike_factor: float = 1.0,
        countdown_bonus_enabled: bool = False,
        countdown_bonus_weight: float = 0.15,
        countdown_imminent_minutes: float = 30.0,
        countdown_approaching_minutes: float = 60.0,
        countdown_upcoming_minutes: float = 120.0,
        min_liquidity: float = 10_000.0,
    ):
        self._market_client = market_client
        self._snapshot_store = snapshot_store
        self._queue = priority_queue
        self._wake_deep_scan = wake_deep_scan
        self._interval = float(interval_sec)
        self._flag_threshold = float(flag_threshold)
        self._urgent_threshold = float(urgent_threshold)
        self._min_liquidity = float(min_liquidity)
        self._scorer = AnomalyScorer(
            weights=SignalWeights(
                price_delta=float(price_delta_weight),
                volume_spike=float(volume_spike_weight),
                event_proximity=float(event_proximity_weight),
                spread_compression=float(spread_compression_weight),
            ),
            price_delta_ceiling=float(price_delta_ceiling),
            volume_spike_factor=float(volume_spike_factor),
            countdown_bonus_weight=float(countdown_bonus_weight) if countdown_bonus_enabled else 0.0,
            countdown_imminent_minutes=float(countdown_imminent_minutes),
            countdown_approaching_minutes=float(countdown_approaching_minutes),
            countdown_upcoming_minutes=float(countdown_upcoming_minutes),
        )

    async def run(self, stop_event: asyncio.Event) -> None:
        while not stop_event.is_set():
            try:
                await self._scan_once()
            except Exception as exc:
                logger.warning("fast_scanner.cycle_failed", error=str(exc))
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=self._interval)
            except asyncio.TimeoutError:
                continue

    async def _scan_once(self) -> None:
        markets = await self._market_client.fetch_sports_markets()
        now = datetime.now(timezone.utc)
        has_urgent = False
        flagged = 0
        urgent_count = 0
        urgent_market_ids: list[str] = []
        skipped_low_liq = 0
        for market in markets:
            snapshot = MarketSnapshot(
                market_id=market.market_id,
                implied_prob_yes=market.implied_prob_yes,
                volume=market.volume,
                liquidity=market.liquidity,
                spread=getattr(market, "spread", 0.0),
                game_start_time=getattr(market, "game_start_time", None),
                captured_at=now,
            )
            self._snapshot_store.push(snapshot)

            if market.liquidity < self._min_liquidity:
                skipped_low_liq += 1
                continue

            history = self._snapshot_store.get_history(market.market_id)
            if len(history) < 2:
                continue
            score = self._scorer.compute(snapshot, history[:-1], now)
            if score.total_score >= self._flag_threshold:
                self._queue.put(score)
                flagged += 1
                logger.info(
                    "fast_scanner.market_flagged",
                    market_id=market.market_id,
                    score=round(score.total_score, 3),
                    reasons=score.reasons,
                )
                if score.total_score >= self._urgent_threshold:
                    has_urgent = True
                    urgent_count += 1
                    urgent_market_ids.append(market.market_id)

        # prune stale
        self._snapshot_store.prune_stale(max_age_sec=900.0)

        logger.info(
            "fast_scanner.cycle_complete",
            markets_scanned=len(markets),
            flagged_count=flagged,
            urgent_count=urgent_count,
            skipped_low_liquidity=skipped_low_liq,
        )

        if has_urgent:
            try:
                self._wake_deep_scan()
                logger.info("fast_scanner.urgent_wake_sent", market_ids=urgent_market_ids)
            except Exception:
                pass
