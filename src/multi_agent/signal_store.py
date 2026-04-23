from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable

from .models import AgentSignal


@dataclass(slots=True)
class StoredSignal:
    agent_name: str
    signal: AgentSignal
    received_at: datetime
    expires_at: datetime

    def age_seconds(self, *, now: datetime | None = None) -> float:
        reference = now or datetime.now(timezone.utc)
        return max((reference - self.received_at).total_seconds(), 0.0)

    def is_valid_ttl(self, *, now: datetime | None = None) -> bool:
        reference = now or datetime.now(timezone.utc)
        return reference < self.expires_at

    def decay_weight(
        self,
        decay_factor: float = 0.5,
        *,
        now: datetime | None = None,
    ) -> float:
        age_minutes = self.age_seconds(now=now) / 60.0
        return float(math.exp(-max(decay_factor, 0.0) * age_minutes))


class SignalStore:
    def __init__(
        self,
        *,
        strategy: str = "per_agent_ttl",
        decay_factor: float = 0.5,
        now_provider: Callable[[], datetime] | None = None,
    ) -> None:
        self._store: dict[str, dict[str, StoredSignal]] = {}
        self._strategy = str(strategy or "per_agent_ttl").strip() or "per_agent_ttl"
        self._decay_factor = max(float(decay_factor), 0.0)
        self._now = now_provider or (lambda: datetime.now(timezone.utc))

    def upsert(self, agent_name: str, signal: AgentSignal) -> None:
        market_id = signal.market_id
        if market_id not in self._store:
            self._store[market_id] = {}
        now = self._now()
        ttl_seconds = max(int(signal.ttl_seconds), 0)
        self._store[market_id][agent_name] = StoredSignal(
            agent_name=agent_name,
            signal=signal,
            received_at=now,
            expires_at=now + timedelta(seconds=ttl_seconds),
        )

    def get_valid_signals(self, market_id: str) -> list[StoredSignal]:
        bucket = self._store.get(market_id, {})
        now = self._now()

        if self._strategy == "rolling_decay":
            threshold = 0.01
            valid = [
                item
                for item in bucket.values()
                if item.decay_weight(self._decay_factor, now=now) >= threshold
            ]
            self._store[market_id] = {item.agent_name: item for item in valid}
            return valid

        valid = [item for item in bucket.values() if item.is_valid_ttl(now=now)]
        self._store[market_id] = {item.agent_name: item for item in valid}
        return valid

    def get_weighted_signals(self, market_id: str) -> list[tuple[StoredSignal, float]]:
        items = self.get_valid_signals(market_id)
        if self._strategy == "rolling_decay":
            now = self._now()
            return [
                (item, item.decay_weight(self._decay_factor, now=now))
                for item in items
            ]
        return [(item, 1.0) for item in items]

