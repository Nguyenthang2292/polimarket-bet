from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Dict, List


@dataclass(order=True)
class AnomalyScore:
    total_score: float
    market_id: str
    price_delta_score: float = 0.0
    volume_spike_score: float = 0.0
    event_proximity_score: float = 0.0
    spread_compression_score: float = 0.0
    reasons: list[str] | None = None

    def __post_init__(self):
        if self.reasons is None:
            self.reasons = []


class PrefilterPriorityQueue:
    def __init__(self, max_size: int = 100):
        self._scores: Dict[str, AnomalyScore] = {}
        self._lock = threading.Lock()
        self._seen: Dict[str, float] = {}
        self._max = max(1, int(max_size))

    def put(self, score: AnomalyScore) -> None:
        with self._lock:
            existing = self._seen.get(score.market_id, 0.0)
            if score.total_score > existing:
                self._seen[score.market_id] = score.total_score
                self._scores[score.market_id] = score
                if len(self._scores) > self._max:
                    kept = sorted(
                        self._scores.values(),
                        key=lambda s: s.total_score,
                        reverse=True,
                    )[: self._max]
                    self._scores = {item.market_id: item for item in kept}
                    self._seen = {item.market_id: item.total_score for item in kept}

    def drain(self, limit: int) -> List[AnomalyScore]:
        with self._lock:
            top_n = sorted(
                self._scores.values(),
                key=lambda s: s.total_score,
                reverse=True,
            )[: max(int(limit), 0)]
            self._scores.clear()
            self._seen.clear()
            return top_n
