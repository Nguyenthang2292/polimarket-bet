from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Deque, Dict, List


@dataclass
class MarketSnapshot:
    market_id: str
    implied_prob_yes: float
    volume: float
    liquidity: float
    spread: float
    game_start_time: datetime | None
    captured_at: datetime


class MarketSnapshotStore:
    def __init__(self, max_snapshots_per_market: int = 10):
        self._snapshots: Dict[str, Deque[MarketSnapshot]] = {}
        self._max = max(1, int(max_snapshots_per_market))

    def push(self, snapshot: MarketSnapshot) -> None:
        q = self._snapshots.get(snapshot.market_id)
        if q is None:
            q = deque(maxlen=self._max)
            self._snapshots[snapshot.market_id] = q
        q.append(snapshot)

    def get_history(self, market_id: str) -> List[MarketSnapshot]:
        q = self._snapshots.get(market_id)
        return list(q) if q is not None else []

    def prune_stale(self, max_age_sec: float = 900.0) -> int:
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=max_age_sec)
        removed = 0
        for market_id in list(self._snapshots.keys()):
            q = self._snapshots.get(market_id)
            if not q:
                continue
            # remove if last captured is older than cutoff
            if q[-1].captured_at < cutoff:
                self._snapshots.pop(market_id, None)
                removed += 1
        return removed
