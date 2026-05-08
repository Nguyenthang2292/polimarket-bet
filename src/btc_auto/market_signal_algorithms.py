from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timezone
from typing import Any, Literal

from src.btc_auto.market_signal_models import (
    MarketSignal,
    MarketSignalFusionResult,
    ProbabilitySample,
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _sma(values: Sequence[float]) -> float:
    if not values:
        return 0.0
    return sum(values) / float(len(values))


# ---------------------------------------------------------------------------
# Order Book Imbalance
# ---------------------------------------------------------------------------


def compute_orderbook_imbalance(
    yes_token_id: str | None,
    book: dict[str, Any] | None,
    imbalance_threshold: float = 0.30,
    wall_threshold: float = 0.20,
    min_book_volume_usdc: float = 50.0,
    top_levels: int = 10,
    *,
    weight: float = 0.30,
) -> MarketSignal | None:
    if not yes_token_id or book is None:
        return None

    bids = book.get("bids") if isinstance(book, dict) else None
    asks = book.get("asks") if isinstance(book, dict) else None
    if not isinstance(bids, list) or not isinstance(asks, list):
        return None

    def _usdc_volume(levels: list[Any], count: int, *, reverse: bool) -> tuple[float, float, bool]:
        total = 0.0
        max_share = 0.0
        parsed_levels = [
            parsed
            for entry in levels
            if (parsed := _parse_book_level(entry)) is not None
        ]
        top_levels_by_price = sorted(parsed_levels, key=lambda item: item[0], reverse=reverse)[:count]
        for price, size in top_levels_by_price:
            value = price * size
            total += value
            max_share = max(max_share, value)
        has_wall = (max_share >= wall_threshold * total) if total > 0 else False
        return total, max_share, has_wall

    bid_volume, _bid_max, bid_wall = _usdc_volume(bids, top_levels, reverse=True)
    ask_volume, _ask_max, ask_wall = _usdc_volume(asks, top_levels, reverse=False)
    total_volume = bid_volume + ask_volume
    if total_volume < min_book_volume_usdc or total_volume <= 0:
        return None

    imbalance = (bid_volume - ask_volume) / total_volume
    direction: Literal["UP", "DOWN", "NEUTRAL"]
    if imbalance >= imbalance_threshold:
        direction = "UP"
    elif imbalance <= -imbalance_threshold:
        direction = "DOWN"
    else:
        return None

    strength = _clamp(abs(imbalance) / max(imbalance_threshold * 2.0, 0.01), 0.0, 1.0)
    confidence = _clamp(strength + (0.10 if (bid_wall or ask_wall) else 0.0), 0.0, 1.0)
    score = strength * 100.0

    return MarketSignal(
        source="orderbook_imbalance",
        direction=direction,
        confidence=confidence,
        score=score,
        weight=weight,
        metadata={
            "imbalance": round(imbalance, 6),
            "bid_volume_usdc": round(bid_volume, 2),
            "ask_volume_usdc": round(ask_volume, 2),
            "bid_wall": bid_wall,
            "ask_wall": ask_wall,
        },
    )


# ---------------------------------------------------------------------------
# Tick Velocity
# ---------------------------------------------------------------------------


def compute_tick_velocity(
    samples: Sequence[ProbabilitySample],
    current_yes_price: float,
    velocity_threshold_60s: float = 0.015,
    velocity_threshold_30s: float = 0.010,
    sample_window_seconds: float = 120.0,
    max_target_time_error_seconds: float = 20.0,
    min_samples: int = 3,
    *,
    weight: float = 0.25,
) -> MarketSignal | None:
    if len(samples) < min_samples or current_yes_price <= 0:
        return None

    now = _utc_now()
    recent = [
        s for s in samples
        if now.timestamp() - s.timestamp.timestamp() <= max(sample_window_seconds, 120.0) + max_target_time_error_seconds
    ]
    if len(recent) < min_samples:
        return None

    recent_sorted = sorted(recent, key=lambda s: s.timestamp)
    target_30s = now.timestamp() - 30.0
    target_60s = now.timestamp() - 60.0

    best_30 = _find_closest_sample(recent_sorted, target_30s, max_target_time_error_seconds)
    best_60 = _find_closest_sample(recent_sorted, target_60s, max_target_time_error_seconds)

    if best_30 is None or best_60 is None:
        return None
    if best_30.yes_price <= 0 or best_60.yes_price <= 0:
        return None

    velocity_30s = (current_yes_price - best_30.yes_price) / best_30.yes_price
    velocity_60s = (current_yes_price - best_60.yes_price) / best_60.yes_price
    acceleration = velocity_30s - (velocity_60s - velocity_30s)

    use_30s = abs(velocity_30s) >= abs(velocity_60s)
    primary = velocity_30s if use_30s else velocity_60s
    primary_threshold = velocity_threshold_30s if use_30s else velocity_threshold_60s

    if primary <= -primary_threshold:
        direction: Literal["UP", "DOWN", "NEUTRAL"] = "DOWN"
    elif primary >= primary_threshold:
        direction = "UP"
    else:
        return None

    strength = _clamp(abs(primary) / max(primary_threshold * 2.0, 0.001), 0.0, 1.0)
    confidence = _clamp(strength + (0.05 if abs(acceleration) > primary_threshold * 0.5 else 0.0), 0.0, 1.0)
    score = strength * 100.0

    return MarketSignal(
        source="tick_velocity",
        direction=direction,
        confidence=confidence,
        score=score,
        weight=weight,
        metadata={
            "velocity_30s": round(velocity_30s, 6),
            "velocity_60s": round(velocity_60s, 6),
            "acceleration": round(acceleration, 6),
            "sample_count": len(recent_sorted),
        },
    )


def _parse_book_level(entry: Any) -> tuple[float, float] | None:
    if isinstance(entry, dict):
        raw_price = entry.get("price")
        raw_size = entry.get("size")
    elif isinstance(entry, list | tuple) and len(entry) >= 2:
        raw_price = entry[0]
        raw_size = entry[1]
    else:
        return None
    if raw_price is None or raw_size is None:
        return None
    try:
        price = float(raw_price)
        size = float(raw_size)
    except (TypeError, ValueError):
        return None
    if price <= 0.0 or size <= 0.0:
        return None
    return price, size


def _find_closest_sample(
    sorted_samples: Sequence[ProbabilitySample],
    target_ts: float,
    max_error: float,
) -> ProbabilitySample | None:
    best: ProbabilitySample | None = None
    best_error = float("inf")
    for s in sorted_samples:
        error = abs(s.timestamp.timestamp() - target_ts)
        if error < best_error and error <= max_error:
            best = s
            best_error = error
    return best


# ---------------------------------------------------------------------------
# Probability Spike / Reversion
# ---------------------------------------------------------------------------


def compute_probability_spike(
    samples: Sequence[ProbabilitySample],
    current_yes_price: float,
    ma_lookback_samples: int = 20,
    deviation_threshold: float = 0.05,
    velocity_threshold: float = 0.03,
    min_confidence: float = 0.55,
    *,
    weight: float = 0.12,
) -> MarketSignal | None:
    if len(samples) < ma_lookback_samples or current_yes_price <= 0:
        return None
    if min_confidence <= 0 or min_confidence > 1:
        return None

    recent = sorted(samples, key=lambda s: s.timestamp)[-ma_lookback_samples:]
    if len(recent) < ma_lookback_samples:
        return None

    prices = [s.yes_price for s in recent]
    mean = _sma(prices)
    if mean <= 0:
        return None

    deviation = (current_yes_price - mean) / mean
    if len(samples) >= 5:
        prev_samples = sorted(samples, key=lambda s: s.timestamp)[-5:]
        prev_prices = [s.yes_price for s in prev_samples]
        short_velocity = (current_yes_price - _sma(prev_prices)) / max(_sma(prev_prices), 0.0001)
    else:
        short_velocity = 0.0

    direction: Literal["UP", "DOWN", "NEUTRAL"]
    confidence: float

    if abs(deviation) >= deviation_threshold:
        direction = "DOWN" if deviation > 0 else "UP"
        strength = _clamp((abs(deviation) - deviation_threshold) / max(deviation_threshold, 0.001), 0.0, 1.0)
        confidence = _clamp(strength, min_confidence, 1.0)
    elif abs(short_velocity) >= velocity_threshold:
        direction = "UP" if short_velocity > 0 else "DOWN"
        strength = _clamp((abs(short_velocity) - velocity_threshold) / max(velocity_threshold, 0.001), 0.0, 1.0)
        confidence = _clamp(strength, min_confidence, 1.0)
    else:
        return None

    score = _clamp(abs(deviation) * 10.0 + abs(short_velocity) * 5.0, 0.0, 100.0)

    return MarketSignal(
        source="probability_spike",
        direction=direction,
        confidence=confidence,
        score=score,
        weight=weight,
        metadata={
            "ma_price": round(mean, 6),
            "deviation": round(deviation, 6),
            "short_velocity": round(short_velocity, 6),
        },
    )


# ---------------------------------------------------------------------------
# Spot vs Polymarket Divergence
# ---------------------------------------------------------------------------


def compute_spot_poly_divergence(
    spot_momentum: float,
    yes_price: float,
    momentum_threshold: float = 0.003,
    high_prob_threshold: float = 0.68,
    low_prob_threshold: float = 0.32,
    neutral_min: float = 0.35,
    neutral_max: float = 0.65,
    min_confidence: float = 0.55,
    *,
    weight: float = 0.18,
) -> MarketSignal | None:
    if yes_price <= 0:
        return None

    direction: Literal["UP", "DOWN", "NEUTRAL"]
    strength: float

    in_neutral_zone = neutral_min <= yes_price <= neutral_max

    if spot_momentum >= momentum_threshold and in_neutral_zone:
        direction = "UP"
        strength = _clamp(abs(spot_momentum) / max(momentum_threshold * 2.0, 0.001), 0.0, 1.0)
    elif spot_momentum <= -momentum_threshold and in_neutral_zone:
        direction = "DOWN"
        strength = _clamp(abs(spot_momentum) / max(momentum_threshold * 2.0, 0.001), 0.0, 1.0)
    elif yes_price >= high_prob_threshold:
        price_strength = _clamp((yes_price - high_prob_threshold) / max(1.0 - high_prob_threshold, 0.001), 0.0, 1.0)
        if spot_momentum < momentum_threshold * 0.5:
            direction = "DOWN"
            strength = price_strength * 0.7 + _clamp(abs(spot_momentum) / max(momentum_threshold, 0.001), 0.0, 1.0) * 0.3
        else:
            return None
    elif yes_price <= low_prob_threshold:
        price_strength = _clamp((low_prob_threshold - yes_price) / max(low_prob_threshold, 0.001), 0.0, 1.0)
        if spot_momentum > -momentum_threshold * 0.5:
            direction = "UP"
            strength = price_strength * 0.7 + _clamp(abs(spot_momentum) / max(momentum_threshold, 0.001), 0.0, 1.0) * 0.3
        else:
            return None
    else:
        return None

    confidence = _clamp(strength + 0.05, min_confidence, 1.0)
    score = strength * 100.0

    return MarketSignal(
        source="spot_poly_divergence",
        direction=direction,
        confidence=confidence,
        score=score,
        weight=weight,
        metadata={
            "spot_momentum": round(spot_momentum, 6),
            "yes_price": round(yes_price, 6),
            "in_neutral_zone": in_neutral_zone,
        },
    )


# ---------------------------------------------------------------------------
# Deribit Put/Call Ratio
# ---------------------------------------------------------------------------


def compute_deribit_pcr_signal(
    put_call_ratio: float | None,
    total_open_interest: float | None,
    bullish_pcr_threshold: float = 1.20,
    bearish_pcr_threshold: float = 0.70,
    min_open_interest: float = 100.0,
    min_confidence: float = 0.55,
    *,
    weight: float = 0.10,
) -> MarketSignal | None:
    if put_call_ratio is None:
        return None
    if total_open_interest is not None and total_open_interest < min_open_interest:
        return None

    direction: Literal["UP", "DOWN", "NEUTRAL"]
    strength: float

    if put_call_ratio >= bullish_pcr_threshold:
        direction = "UP"
        strength = _clamp(
            (put_call_ratio - bullish_pcr_threshold) / max(bullish_pcr_threshold, 0.01), 0.0, 1.0
        )
    elif put_call_ratio <= bearish_pcr_threshold:
        direction = "DOWN"
        strength = _clamp(
            (bearish_pcr_threshold - put_call_ratio) / max(bearish_pcr_threshold, 0.01), 0.0, 1.0
        )
    else:
        return None

    confidence = _clamp(strength + 0.05, min_confidence, 1.0)
    score = strength * 100.0

    return MarketSignal(
        source="deribit_pcr",
        direction=direction,
        confidence=confidence,
        score=score,
        weight=weight,
        metadata={
            "put_call_ratio": round(put_call_ratio, 6),
            "total_open_interest": round(total_open_interest, 2) if total_open_interest is not None else None,
        },
    )


# ---------------------------------------------------------------------------
# Fear & Greed Sentiment
# ---------------------------------------------------------------------------


def compute_fear_greed_signal(
    fear_greed_score: float | None,
    extreme_fear_threshold: float = 25.0,
    extreme_greed_threshold: float = 75.0,
    min_confidence: float = 0.50,
    *,
    weight: float = 0.05,
) -> MarketSignal | None:
    if fear_greed_score is None:
        return None

    direction: Literal["UP", "DOWN", "NEUTRAL"]
    strength: float

    if fear_greed_score <= extreme_fear_threshold:
        direction = "UP"
        strength = _clamp(
            (extreme_fear_threshold - fear_greed_score) / max(extreme_fear_threshold, 1.0), 0.0, 1.0
        )
    elif fear_greed_score >= extreme_greed_threshold:
        direction = "DOWN"
        strength = _clamp(
            (fear_greed_score - extreme_greed_threshold) / max(100.0 - extreme_greed_threshold, 1.0), 0.0, 1.0
        )
    else:
        return None

    confidence = _clamp(strength + 0.05, min_confidence, 1.0)
    score = strength * 100.0

    return MarketSignal(
        source="fear_greed",
        direction=direction,
        confidence=confidence,
        score=score,
        weight=weight,
        metadata={
            "fear_greed_index": round(fear_greed_score, 2),
        },
    )


# ---------------------------------------------------------------------------
# Spot Momentum Helper
# ---------------------------------------------------------------------------


def compute_spot_momentum(candles: Sequence[Sequence[float]]) -> float:
    if len(candles) < 2:
        return 0.0
    closes = [float(row[4]) for row in candles if len(row) >= 5]
    if len(closes) < 2:
        return 0.0
    latest = closes[-1]
    prev = closes[0]
    if prev <= 0:
        return 0.0
    return (latest - prev) / prev


# ---------------------------------------------------------------------------
# Signal Fusion
# ---------------------------------------------------------------------------


_FUSION_SOURCE_ORDER = (
    "orderbook_imbalance",
    "tick_velocity",
    "spot_poly_divergence",
    "probability_spike",
    "deribit_pcr",
    "fear_greed",
)


def fuse_market_signals(
    signals: Sequence[MarketSignal],
    min_fusion_score: float = 60.0,
    min_fusion_confidence: float = 0.55,
) -> MarketSignalFusionResult:
    if not signals:
        return MarketSignalFusionResult(
            direction="NEUTRAL",
            score=0.0,
            confidence=0.0,
            signals=[],
            up_contribution=0.0,
            down_contribution=0.0,
            total_contribution=0.0,
            actionable=False,
        )

    up_contribution = 0.0
    down_contribution = 0.0

    for sig in signals:
        if sig.direction == "NEUTRAL":
            continue
        strength_factor = _clamp(sig.score / 100.0, 0.0, 1.0)
        contribution = sig.weight * sig.confidence * strength_factor
        if sig.direction == "UP":
            up_contribution += contribution
        elif sig.direction == "DOWN":
            down_contribution += contribution

    total_contribution = up_contribution + down_contribution
    if total_contribution <= 0 or (up_contribution == 0 and down_contribution == 0):
        return MarketSignalFusionResult(
            direction="NEUTRAL",
            score=0.0,
            confidence=0.0,
            signals=list(signals),
            up_contribution=up_contribution,
            down_contribution=down_contribution,
            total_contribution=total_contribution,
            actionable=False,
        )

    dominant = max(up_contribution, down_contribution)
    direction: Literal["UP", "DOWN", "NEUTRAL"] = "UP" if up_contribution >= down_contribution else "DOWN"
    score = _clamp((dominant / total_contribution) * 100.0, 0.0, 100.0)

    supporting = [s for s in signals if s.direction == direction and s.confidence > 0]
    confidence = (
        sum(s.confidence * s.weight for s in supporting) / max(sum(s.weight for s in supporting), 0.001)
        if supporting
        else 0.0
    )
    confidence = _clamp(confidence, 0.0, 1.0)

    actionable = score >= min_fusion_score and confidence >= min_fusion_confidence

    return MarketSignalFusionResult(
        direction=direction,
        score=score,
        confidence=confidence,
        signals=list(signals),
        up_contribution=up_contribution,
        down_contribution=down_contribution,
        total_contribution=total_contribution,
        actionable=actionable,
    )
