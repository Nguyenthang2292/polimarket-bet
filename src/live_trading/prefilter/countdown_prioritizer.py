"""Direction B: Event Countdown Prioritization.

Stateless module that scores markets by proximity to game_start_time,
allowing the deep scan cycle to prioritize imminent events over distant ones.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Any


class CountdownTier(str, Enum):
    IMMINENT = "IMMINENT"
    APPROACHING = "APPROACHING"
    UPCOMING = "UPCOMING"
    DISTANT = "DISTANT"
    LIVE_EARLY = "LIVE_EARLY"
    NO_GAME_TIME = "NO_GAME_TIME"


_TIER_SCORES: dict[CountdownTier, float] = {
    CountdownTier.IMMINENT:      1.00,
    CountdownTier.APPROACHING:   0.80,
    CountdownTier.UPCOMING:      0.50,
    CountdownTier.DISTANT:       0.10,
    CountdownTier.LIVE_EARLY:    0.60,
    CountdownTier.NO_GAME_TIME:  0.00,
}


@dataclass(frozen=True)
class CountdownPriority:
    market_id: str
    tier: CountdownTier
    score: float                  # 0.0 – 1.0
    minutes_until_start: float | None


class CountdownPrioritizer:
    """Stateless countdown scorer — no instance state beyond config thresholds."""

    def __init__(
        self,
        *,
        imminent_minutes: float = 30.0,
        approaching_minutes: float = 60.0,
        upcoming_minutes: float = 120.0,
    ):
        self._imminent = float(imminent_minutes)
        self._approaching = float(approaching_minutes)
        self._upcoming = float(upcoming_minutes)

    def score(
        self,
        market: Any,
        now: datetime | None = None,
    ) -> CountdownPriority:
        current = now or datetime.now(timezone.utc)
        gst = getattr(market, "game_start_time", None)

        if gst is None:
            return CountdownPriority(
                market_id=market.market_id,
                tier=CountdownTier.NO_GAME_TIME,
                score=0.0,
                minutes_until_start=None,
            )

        if gst.tzinfo is None:
            gst = gst.replace(tzinfo=timezone.utc)

        minutes_until = (gst - current).total_seconds() / 60

        if minutes_until < 0:
            # Already started — check elapsed fraction
            resolve_ts = getattr(market, "resolve_time", None)
            if resolve_ts is None:
                tier = CountdownTier.DISTANT
            else:
                if resolve_ts.tzinfo is None:
                    resolve_ts = resolve_ts.replace(tzinfo=timezone.utc)
                total_duration = (resolve_ts - gst).total_seconds()
                elapsed = abs(minutes_until) * 60
                fraction = elapsed / total_duration if total_duration > 0 else 1.0
                if fraction <= 1.0 / 3:
                    tier = CountdownTier.LIVE_EARLY
                else:
                    # More than 1/3 elapsed — filtered out by existing time window
                    # filter; this branch should rarely be reached.
                    tier = CountdownTier.DISTANT
        elif minutes_until <= self._imminent:
            tier = CountdownTier.IMMINENT
        elif minutes_until <= self._approaching:
            tier = CountdownTier.APPROACHING
        elif minutes_until <= self._upcoming:
            tier = CountdownTier.UPCOMING
        else:
            tier = CountdownTier.DISTANT

        return CountdownPriority(
            market_id=market.market_id,
            tier=tier,
            score=_TIER_SCORES[tier],
            minutes_until_start=minutes_until,
        )


def combined_score(
    market: Any,
    countdown: CountdownPriority,
    max_liquidity: float,
    max_volume: float,
    countdown_weight: float = 0.60,
) -> float:
    """Blend countdown priority with normalized static (liquidity, volume) score."""
    static_weight = 1.0 - countdown_weight
    norm_liq = market.liquidity / max_liquidity if max_liquidity > 0 else 0.0
    norm_vol = market.volume / max_volume if max_volume > 0 else 0.0
    static_score = (norm_liq + norm_vol) / 2.0
    return countdown_weight * countdown.score + static_weight * static_score
