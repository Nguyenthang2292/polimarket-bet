from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(slots=True)
class EVResult:
    ev: float
    roi: float
    passes: bool
    your_probability: float
    market_price: float


@dataclass(slots=True)
class LongshotResult:
    passes: bool
    is_near_certainty: bool
    is_longshot: bool
    mispricing_pct: float
    priority_boost: bool


@dataclass(slots=True)
class BayesianEvidence:
    label: str
    likelihood_ratio: float

    def to_dict(self) -> dict[str, float | str]:
        return {
            "label": self.label,
            "likelihood_ratio": self.likelihood_ratio,
        }


@dataclass(slots=True)
class BayesianResult:
    prior: float
    posterior: float
    evidence_log: list[BayesianEvidence]


@dataclass(slots=True)
class NashResult:
    recommended_mode: str
    reason: str
    is_maker_zone: bool


@dataclass(slots=True)
class KellyResult:
    probability_source: str
    probability: float
    kelly_full: float
    kelly_adjusted: float
    amount: float


def calculate_clob_fee_per_share(price: float, fee_rate: float) -> float:
    """Return per-share CLOB platform fee.

    CLOB v2 public endpoints return base_fee/taker_base_fee as an integer
    fee parameter, e.g. 1000. Platform fee is feeRate * p * (1-p).
    Keep small decimal inputs as legacy flat per-share fees for backward
    compatibility with older config/tests that passed 0.02 directly.
    """
    p = _clamp_probability(_as_float(price, 0.0))
    raw_fee = max(0.0, _as_float(fee_rate, 0.0))
    if raw_fee <= 0.0:
        return 0.0
    if raw_fee <= 0.05:
        return raw_fee
    fee_coefficient = raw_fee / 10_000.0 if raw_fee > 1.0 else raw_fee
    return fee_coefficient * p * (1.0 - p)


@dataclass(slots=True)
class BrownianResult:
    bm_probability: float
    realized_vol: float
    btc_delta_pct: float
    time_remaining_sec: float
    directional_aligned: bool
    passes_probability: bool
    passes_margin_of_safety: bool
    passes: bool
    skip_reason: str


def _as_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def _clamp_probability(value: float) -> float:
    return max(0.0, min(1.0, value))


def _bayesian_update(prior: float, likelihood_ratio: float) -> float:
    clamped_prior = _clamp_probability(prior)
    lr = float(likelihood_ratio)
    if lr <= 0.0:
        lr = 1.0
    numerator = lr * clamped_prior
    denominator = numerator + (1.0 - clamped_prior)
    if denominator <= 0.0:
        return clamped_prior
    return _clamp_probability(numerator / denominator)


def calculate_ev(
    market_price: float,
    your_probability: float,
    min_ev_threshold: float = 0.0,
    fee_rate: float = 0.0,
) -> EVResult:
    price = _clamp_probability(_as_float(market_price, 0.0))
    probability = _clamp_probability(_as_float(your_probability, 0.0))
    fee = calculate_clob_fee_per_share(price, fee_rate)
    profit = (1.0 - price) - fee
    cost = price
    ev = (probability * profit) - ((1.0 - probability) * cost)
    roi = (ev / cost * 100.0) if cost > 0.0 else 0.0
    return EVResult(
        ev=round(ev, 6),
        roi=round(roi, 4),
        passes=ev > float(min_ev_threshold),
        your_probability=probability,
        market_price=price,
    )


def compute_realized_vol(candles: list[list[float]], window: int = 20, reference_vol: float = 0.12) -> float:
    """Compute annualized realized volatility from OHLCV close log returns."""
    import math

    safe_window = max(2, int(window))
    ref = max(0.0001, _as_float(reference_vol, 0.12))
    closes: list[float] = []
    for candle in candles[-safe_window:]:
        if len(candle) < 5:
            continue
        close = _as_float(candle[4], 0.0)
        if close > 0.0:
            closes.append(close)
    if len(closes) < 2:
        return ref

    log_returns = [
        math.log(closes[idx] / closes[idx - 1])
        for idx in range(1, len(closes))
        if closes[idx - 1] > 0.0 and closes[idx] > 0.0
    ]
    if not log_returns:
        return ref

    n = len(log_returns)
    mean = sum(log_returns) / float(n)
    variance = sum((ret - mean) ** 2 for ret in log_returns) / float(max(n - 1, 1))
    std = math.sqrt(variance)
    return max(0.01, std * math.sqrt(1440.0 * 252.0))


def estimate_brownian_probability(
    btc_delta_pct: float,
    time_remaining_sec: float,
    realized_vol: float = 0.12,
) -> float:
    """Estimate directional probability from Brownian-motion scaled movement."""
    import math

    remaining = _as_float(time_remaining_sec, 0.0)
    vol = _as_float(realized_vol, 0.12)
    if remaining <= 0.0 or vol <= 0.0:
        return 0.5

    time_factor = max(remaining, 1.0) / 300.0
    effective_vol = vol * math.sqrt(time_factor)
    if effective_vol <= 0.0:
        return 0.5

    z_score = abs(_as_float(btc_delta_pct, 0.0)) / effective_vol
    probability = 0.5 * (1.0 + math.erf(z_score / math.sqrt(2.0)))
    return max(0.01, min(0.99, probability))


def check_brownian_gate(
    *,
    direction: str,
    candles: list[list[float]],
    time_remaining_sec: float,
    entry_price: float,
    config: Any,
) -> BrownianResult:
    min_delta = max(0.0, _as_float(getattr(config, "min_btc_delta_pct", 0.005), 0.005))
    ref_vol = max(0.0001, _as_float(getattr(config, "reference_vol", 0.12), 0.12))
    vol_window = max(2, int(_as_float(getattr(config, "realized_vol_window", 20), 20.0)))
    min_prob = _clamp_probability(_as_float(getattr(config, "min_bm_probability", 0.65), 0.65))
    margin_of_safety = _clamp_probability(_as_float(getattr(config, "margin_of_safety", 0.85), 0.85))

    closes = [
        _as_float(candle[4], 0.0)
        for candle in candles
        if len(candle) >= 5 and _as_float(candle[4], 0.0) > 0.0
    ]
    if len(closes) < 2:
        return BrownianResult(
            bm_probability=0.5,
            realized_vol=ref_vol,
            btc_delta_pct=0.0,
            time_remaining_sec=float(time_remaining_sec),
            directional_aligned=False,
            passes_probability=False,
            passes_margin_of_safety=False,
            passes=False,
            skip_reason="insufficient_candles",
        )

    raw_delta = (closes[-1] - closes[0]) / max(closes[0], 1e-9)
    if abs(raw_delta) < min_delta:
        return BrownianResult(
            bm_probability=0.5,
            realized_vol=ref_vol,
            btc_delta_pct=round(raw_delta, 6),
            time_remaining_sec=float(time_remaining_sec),
            directional_aligned=False,
            passes_probability=False,
            passes_margin_of_safety=False,
            passes=False,
            skip_reason="delta_too_small",
        )

    realized_vol = compute_realized_vol(candles, window=vol_window, reference_vol=ref_vol)
    direction_upper = str(direction or "").strip().upper()
    directional_delta = raw_delta * (1.0 if direction_upper == "UP" else -1.0)
    aligned = directional_delta > 0.0

    bm_probability = estimate_brownian_probability(abs(raw_delta), time_remaining_sec, realized_vol)
    if not aligned:
        bm_probability = min(0.50, bm_probability)

    price = _clamp_probability(_as_float(entry_price, 0.0))
    passes_probability = bm_probability >= min_prob
    passes_margin = price <= bm_probability * margin_of_safety
    passes = passes_probability and passes_margin

    skip_reason = ""
    if not passes_probability:
        skip_reason = "prob_below_min"
    elif not passes_margin:
        skip_reason = "margin_of_safety_violated"

    return BrownianResult(
        bm_probability=round(bm_probability, 6),
        realized_vol=round(realized_vol, 6),
        btc_delta_pct=round(raw_delta, 6),
        time_remaining_sec=float(time_remaining_sec),
        directional_aligned=aligned,
        passes_probability=passes_probability,
        passes_margin_of_safety=passes_margin,
        passes=passes,
        skip_reason=skip_reason,
    )


def check_longshot(market_price: float, longshot_max: float, nearcertainty_min: float) -> LongshotResult:
    price = _clamp_probability(_as_float(market_price, 0.0))
    longshot_threshold = _clamp_probability(_as_float(longshot_max, 0.10))
    nearcertainty_threshold = _clamp_probability(_as_float(nearcertainty_min, 0.90))
    is_longshot = price < longshot_threshold
    is_near_certainty = price > nearcertainty_threshold
    mispricing = (-16.0 * (longshot_threshold - price) / longshot_threshold) if is_longshot and longshot_threshold > 0.0 else 0.0
    return LongshotResult(
        passes=not is_longshot,
        is_near_certainty=is_near_certainty,
        is_longshot=is_longshot,
        mispricing_pct=round(mispricing, 2),
        priority_boost=is_near_certainty,
    )


def update_bayesian(*, prior: float, signal: Any, market: Any, config: Any) -> BayesianResult:
    direction = str(getattr(signal, "direction", "")).strip().upper()
    breakdown = dict(getattr(signal, "breakdown", {}) or {})
    yes_price = _clamp_probability(_as_float(getattr(market, "yes_price", 0.0), 0.0))
    no_price = _clamp_probability(_as_float(getattr(market, "no_price", 0.0), 0.0))
    entry_price = yes_price if direction == "UP" else no_price
    rsi_value = _as_float(breakdown.get("rsi_value"), 50.0)
    volume_value = _as_float(breakdown.get("volume_value"), 1.0)

    evidence_log: list[BayesianEvidence] = []
    posterior = _clamp_probability(_as_float(prior, 0.5))

    support_lr = _as_float(getattr(config, "lr_market_consensus_support", 2.5), 2.5)
    against_lr = _as_float(getattr(config, "lr_market_consensus_against", 0.4), 0.4)
    if direction == "UP":
        if entry_price > 0.80:
            evidence_log.append(BayesianEvidence("market_consensus_support", support_lr))
            posterior = _bayesian_update(posterior, support_lr)
        elif entry_price < 0.20:
            evidence_log.append(BayesianEvidence("market_consensus_against", against_lr))
            posterior = _bayesian_update(posterior, against_lr)
    elif direction == "DOWN":
        if entry_price > 0.80:
            evidence_log.append(BayesianEvidence("market_consensus_support", support_lr))
            posterior = _bayesian_update(posterior, support_lr)
        elif entry_price < 0.20:
            evidence_log.append(BayesianEvidence("market_consensus_against", against_lr))
            posterior = _bayesian_update(posterior, against_lr)

    volume_support_lr = _as_float(getattr(config, "lr_volume_spike_support", 1.8), 1.8)
    if volume_value >= 1.5:
        evidence_log.append(BayesianEvidence("volume_spike_support", volume_support_lr))
        posterior = _bayesian_update(posterior, volume_support_lr)

    rsi_alignment_lr = _as_float(getattr(config, "lr_rsi_alignment", 1.5), 1.5)
    rsi_divergence_lr = _as_float(getattr(config, "lr_rsi_divergence", 0.7), 0.7)
    if direction == "UP":
        if rsi_value < 40.0:
            evidence_log.append(BayesianEvidence("rsi_alignment", rsi_alignment_lr))
            posterior = _bayesian_update(posterior, rsi_alignment_lr)
        elif rsi_value > 60.0:
            evidence_log.append(BayesianEvidence("rsi_divergence", rsi_divergence_lr))
            posterior = _bayesian_update(posterior, rsi_divergence_lr)
    elif direction == "DOWN":
        if rsi_value > 60.0:
            evidence_log.append(BayesianEvidence("rsi_alignment", rsi_alignment_lr))
            posterior = _bayesian_update(posterior, rsi_alignment_lr)
        elif rsi_value < 40.0:
            evidence_log.append(BayesianEvidence("rsi_divergence", rsi_divergence_lr))
            posterior = _bayesian_update(posterior, rsi_divergence_lr)

    external_mode = str(breakdown.get("external_mode", "")).strip().lower()
    external_direction = str(breakdown.get("external_direction", "")).strip().upper()
    external_actionable = _as_float(breakdown.get("external_actionable"), 0.0) > 0.0
    if external_actionable and external_mode in {"confirm", "fusion"} and external_direction in {"UP", "DOWN"}:
        external_supported = external_direction == direction
        for source, label in (
            ("orderbook_imbalance", "orderbook"),
            ("tick_velocity", "tick_velocity"),
            ("spot_poly_divergence", "spot_poly"),
            ("probability_spike", "probability_spike"),
        ):
            score = _as_float(breakdown.get(f"external_{source}"), 0.0)
            if score <= 0.0:
                continue
            suffix = "support" if external_supported else "against"
            lr = _as_float(getattr(config, f"lr_{label}_{suffix}", 1.0), 1.0)
            evidence_log.append(BayesianEvidence(f"external_{label}_{suffix}", lr))
            posterior = _bayesian_update(posterior, lr)

    base_prior = _clamp_probability(_as_float(prior, 0.5))
    return BayesianResult(prior=base_prior, posterior=posterior, evidence_log=evidence_log)


def route_execution_mode(
    entry_price: float,
    maker_zone_min: float = 0.40,
    maker_zone_max: float = 0.60,
    config_override: str | None = None,
) -> NashResult:
    price = _clamp_probability(_as_float(entry_price, 0.0))
    override = str(config_override or "").strip().lower()
    if override in {"limit_gtc", "market_like_fok"}:
        return NashResult(
            recommended_mode=override,
            reason="config_override",
            is_maker_zone=False,
        )
    in_maker_zone = _as_float(maker_zone_min, 0.40) <= price <= _as_float(maker_zone_max, 0.60)
    mode = "limit_gtc" if in_maker_zone else "market_like_fok"
    reason = "price_in_maker_zone" if in_maker_zone else "price_outside_maker_zone"
    return NashResult(recommended_mode=mode, reason=reason, is_maker_zone=in_maker_zone)


def calculate_kelly_size(
    *,
    probability: float | None,
    probability_source: str,
    entry_price: float,
    bankroll: float,
    kelly_fraction: float,
    max_single_bet_usdc: float,
    fallback_amount: float,
) -> KellyResult:
    fallback = max(1.0, _as_float(fallback_amount, 1.0))
    source = str(probability_source or "fixed_amount")
    if probability is None:
        return KellyResult(source, 0.0, 0.0, 0.0, fallback)

    p = _clamp_probability(_as_float(probability, 0.0))
    price = _as_float(entry_price, 0.0)
    capital = max(0.0, _as_float(bankroll, 0.0))
    if price <= 0.0 or capital <= 0.0:
        return KellyResult(source, p, 0.0, 0.0, fallback)

    b = (1.0 - price) / price
    if b <= 0.0:
        return KellyResult(source, p, 0.0, 0.0, fallback)

    q = 1.0 - p
    kelly_full = ((b * p) - q) / b
    kelly_adjusted = kelly_full * _as_float(kelly_fraction, 0.0)
    if kelly_adjusted <= 0.0:
        return KellyResult(source, p, round(kelly_full, 6), round(kelly_adjusted, 6), fallback)

    amount = min(kelly_adjusted * capital, _as_float(max_single_bet_usdc, fallback))
    amount = max(fallback, amount)
    return KellyResult(
        probability_source=source,
        probability=p,
        kelly_full=round(kelly_full, 6),
        kelly_adjusted=round(kelly_adjusted, 6),
        amount=round(amount, 6),
    )
