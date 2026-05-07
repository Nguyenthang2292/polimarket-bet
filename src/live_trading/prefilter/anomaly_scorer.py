from __future__ import annotations

from dataclasses import dataclass
from datetime import timezone
from statistics import mean
from typing import List

from .countdown_prioritizer import CountdownPrioritizer
from .market_snapshot_store import MarketSnapshot
from .prefilter_queue import AnomalyScore


@dataclass
class SignalWeights:
    price_delta: float = 0.35
    volume_spike: float = 0.30
    event_proximity: float = 0.20
    spread_compression: float = 0.15


class AnomalyScorer:
    def __init__(
        self,
        weights: SignalWeights | None = None,
        price_delta_ceiling: float = 0.10,
        volume_spike_factor: float = 1.0,
        countdown_bonus_weight: float = 0.0,
        countdown_imminent_minutes: float = 30.0,
        countdown_approaching_minutes: float = 60.0,
        countdown_upcoming_minutes: float = 120.0,
    ):
        self._weights = weights or SignalWeights()
        self._price_delta_ceiling = max(float(price_delta_ceiling), 0.000001)
        self._volume_spike_factor = max(float(volume_spike_factor), 0.000001)
        self._countdown_bonus_weight = max(float(countdown_bonus_weight), 0.0)
        self._countdown_prioritizer = CountdownPrioritizer(
            imminent_minutes=countdown_imminent_minutes,
            approaching_minutes=countdown_approaching_minutes,
            upcoming_minutes=countdown_upcoming_minutes,
        )

    @staticmethod
    def _clamp_score(value: float) -> float:
        return min(max(float(value), 0.0), 1.0)

    def _score_price_delta(self, snapshot: MarketSnapshot, history: List[MarketSnapshot]) -> float:
        try:
            avg = mean(s.implied_prob_yes for s in history)
        except Exception:
            return 0.0
        delta = abs(snapshot.implied_prob_yes - avg)
        return self._clamp_score(delta / self._price_delta_ceiling)

    def _score_volume_spike(self, snapshot: MarketSnapshot, history: List[MarketSnapshot]) -> float:
        try:
            avg = mean(s.volume for s in history)
        except Exception:
            avg = 0.0
        if avg == 0.0:
            return 1.0 if snapshot.volume > 0 else 0.0
        return self._clamp_score((snapshot.volume / avg - 1.0) / self._volume_spike_factor)

    def _score_event_proximity(self, snapshot: MarketSnapshot, now) -> float:
        if snapshot.game_start_time is None:
            return 0.0
        # now is a datetime
        game_start_time = snapshot.game_start_time
        if game_start_time.tzinfo is None:
            game_start_time = game_start_time.replace(tzinfo=timezone.utc)
        delta = (game_start_time - now).total_seconds() / 3600.0
        if delta <= 0:
            return 0.0
        if delta <= 1.0:
            return self._clamp_score(1.0 - delta)
        if delta <= 2.0:
            return 0.3
        return 0.0

    def _score_spread_compression(self, snapshot: MarketSnapshot, history: List[MarketSnapshot]) -> float:
        try:
            avg = mean(s.spread for s in history)
        except Exception:
            return 0.0
        if avg == 0.0:
            return 0.0
        return self._clamp_score(1.0 - snapshot.spread / avg)

    def _score_countdown_bonus(self, snapshot: MarketSnapshot, now) -> float:
        if self._countdown_bonus_weight <= 0.0:
            return 0.0
        return self._countdown_prioritizer.score(snapshot, now=now).score * self._countdown_bonus_weight

    def compute(self, snapshot: MarketSnapshot, history: List[MarketSnapshot], now) -> AnomalyScore:
        # must have at least 2 points for history to compute meaningful metrics
        price = self._score_price_delta(snapshot, history) if len(history) >= 1 else 0.0
        volume = self._score_volume_spike(snapshot, history) if len(history) >= 1 else 0.0
        event = self._score_event_proximity(snapshot, now)
        spread = self._score_spread_compression(snapshot, history) if len(history) >= 1 else 0.0
        countdown_bonus = self._score_countdown_bonus(snapshot, now)

        total = (
            price * self._weights.price_delta
            + volume * self._weights.volume_spike
            + event * self._weights.event_proximity
            + spread * self._weights.spread_compression
            + countdown_bonus
        )
        reasons = []
        if price > 0.0:
            reasons.append(f"price +{price:.2f}")
        if volume > 0.0:
            reasons.append(f"vol +{volume:.2f}")
        if event > 0.0:
            reasons.append("event proximity")
        if spread > 0.0:
            reasons.append("spread compress")
        if countdown_bonus > 0.0:
            reasons.append("countdown bonus")

        return AnomalyScore(
            total_score=self._clamp_score(total),
            market_id=snapshot.market_id,
            price_delta_score=price,
            volume_spike_score=volume,
            event_proximity_score=event,
            spread_compression_score=spread,
            reasons=reasons,
        )
