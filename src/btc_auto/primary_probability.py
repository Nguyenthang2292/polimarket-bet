from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal

from src.btc_auto import PrimaryProbabilityConfig
from src.btc_auto.ev_engine import calculate_ev


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _clamp_probability(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def _clamp_probability_for_logit(value: float) -> float:
    return max(1e-6, min(1.0 - 1e-6, float(value)))


def _sigmoid(value: float) -> float:
    x = float(value)
    if x >= 0:
        z = math.exp(-x)
        return 1.0 / (1.0 + z)
    z = math.exp(x)
    return z / (1.0 + z)


def _logit(probability: float) -> float:
    p = _clamp_probability_for_logit(probability)
    return math.log(p / (1.0 - p))


def _normal_cdf(value: float) -> float:
    return 0.5 * (1.0 + math.erf(float(value) / math.sqrt(2.0)))


@dataclass(slots=True)
class PriceObservation:
    timestamp: datetime
    price: float


@dataclass(slots=True)
class PrimaryProbabilityInput:
    symbol: str
    current_price: float
    strike_price: float | None
    closes_at: datetime
    observations: list[PriceObservation]
    market_up_price: float
    market_down_price: float
    fee_rate: float = 0.0


@dataclass(slots=True)
class PrimaryProbabilityResult:
    up_probability: float
    trade_probability: float
    direction: Literal["UP", "DOWN", "NEUTRAL"]
    score: int
    base_probability: float
    final_probability: float
    sigma_annual: float
    mean_sigma_annual: float
    momentum_roc: float
    reversion_signal: float
    time_remaining_sec: float
    edge_pp: float
    margin_pp: float
    ev: float
    ev_roi: float
    passes: bool
    skip_reason: str
    probability_source: str = "primary_probability"


def build_observations_from_candles(candles: list[list[float]]) -> list[PriceObservation]:
    observations: list[PriceObservation] = []
    for row in candles:
        if len(row) < 5:
            continue
        try:
            ts_raw = float(row[0])
            close = float(row[4])
        except (TypeError, ValueError):
            continue
        if close <= 0.0:
            continue
        if ts_raw > 1e12:
            ts_raw = ts_raw / 1000.0
        try:
            ts = datetime.fromtimestamp(ts_raw, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            continue
        observations.append(PriceObservation(timestamp=ts, price=close))
    return observations


def compute_ewma_sigma(
    observations: list[PriceObservation],
    config: PrimaryProbabilityConfig,
) -> tuple[float, float]:
    if len(observations) < 2:
        return float(config.min_sigma_annual), float(config.min_sigma_annual)

    sorted_obs = sorted(observations, key=lambda item: _as_utc(item.timestamp))
    lam = max(0.0, min(0.999, float(config.ewma_lambda)))
    seconds_per_year = max(1.0, float(config.seconds_per_year))

    prev_price = float(sorted_obs[0].price)
    prev_ts = _as_utc(sorted_obs[0].timestamp)
    ewma_var_per_sec = 0.0
    sigma_samples: list[float] = []
    initialized = False

    for obs in sorted_obs[1:]:
        price = float(obs.price)
        ts = _as_utc(obs.timestamp)
        if price <= 0.0 or prev_price <= 0.0:
            prev_price = price
            prev_ts = ts
            continue
        dt = max((ts - prev_ts).total_seconds(), 1.0)
        ret = math.log(price / prev_price)
        var_per_sec = (ret * ret) / dt
        if not initialized:
            ewma_var_per_sec = var_per_sec
            initialized = True
        else:
            ewma_var_per_sec = (lam * ewma_var_per_sec) + ((1.0 - lam) * var_per_sec)
        sigma = math.sqrt(max(ewma_var_per_sec * seconds_per_year, 0.0))
        sigma = min(max(sigma, float(config.min_sigma_annual)), float(config.max_sigma_annual))
        sigma_samples.append(sigma)
        prev_price = price
        prev_ts = ts

    if not sigma_samples:
        fallback = float(config.min_sigma_annual)
        return fallback, fallback
    current_sigma = sigma_samples[-1]
    mean_sigma = sum(sigma_samples) / float(len(sigma_samples))
    return float(current_sigma), float(mean_sigma)


def compute_black_scholes_binary_probability(
    *,
    spot_price: float,
    strike_price: float,
    sigma_annual: float,
    time_remaining_sec: float,
    seconds_per_year: float,
) -> float:
    s = float(spot_price)
    k = float(strike_price)
    sigma = float(sigma_annual)
    if s <= 0.0 or k <= 0.0 or sigma <= 0.0:
        return 0.5

    t = max(float(time_remaining_sec), 1.0) / max(float(seconds_per_year), 1.0)
    if t <= 0.0:
        return 0.5

    denom = sigma * math.sqrt(t)
    if denom <= 0.0:
        return 0.5
    d2 = (math.log(s / k) - (0.5 * sigma * sigma * t)) / denom
    return _clamp_probability(_normal_cdf(d2))


def compute_momentum_roc(observations: list[PriceObservation], lookback: int) -> float:
    if len(observations) < 2:
        return 0.0
    prices = [float(item.price) for item in observations if float(item.price) > 0.0]
    if len(prices) < 2:
        return 0.0
    idx = max(0, len(prices) - 1 - max(1, int(lookback)))
    baseline = prices[idx]
    current = prices[-1]
    if baseline <= 0.0:
        return 0.0
    return (current / baseline) - 1.0


def compute_reversion_signal(observations: list[PriceObservation], lookback: int) -> float:
    prices = [float(item.price) for item in observations if float(item.price) > 0.0]
    if len(prices) < 2:
        return 0.0
    window = prices[-max(2, int(lookback)) :]
    mean_price = sum(window) / float(len(window))
    current = prices[-1]
    if current <= 0.0:
        return 0.0
    return (mean_price - current) / current


class PrimaryProbabilityEngine:
    def __init__(self, config: PrimaryProbabilityConfig) -> None:
        self._config = config

    def evaluate(
        self,
        data: PrimaryProbabilityInput,
        *,
        now: datetime | None = None,
    ) -> PrimaryProbabilityResult:
        baseline = self._empty_result("disabled")
        if not self._config.enabled:
            return baseline

        current = float(data.current_price)
        strike = data.strike_price
        if strike is None:
            return self._empty_result("missing_strike")
        strike_value = float(strike)
        if current <= 0.0 or strike_value <= 0.0:
            return self._empty_result("invalid_price")

        now_ts = _as_utc(now or datetime.now(timezone.utc))
        close_ts = _as_utc(data.closes_at)
        time_remaining_sec = (close_ts - now_ts).total_seconds()
        if time_remaining_sec <= 0.0:
            return self._empty_result("expired")

        observations = [item for item in data.observations if float(item.price) > 0.0]
        if len(observations) < int(self._config.min_observations):
            return self._empty_result("insufficient_observations")

        sigma_annual, mean_sigma_annual = compute_ewma_sigma(observations, self._config)
        sigma_multiplier = float(self._config.sigma_multiplier)
        if mean_sigma_annual > 0.0 and sigma_multiplier > 0.0:
            if sigma_annual > (sigma_multiplier * mean_sigma_annual):
                result = self._empty_result("sigma_anomaly")
                result.sigma_annual = sigma_annual
                result.mean_sigma_annual = mean_sigma_annual
                result.time_remaining_sec = time_remaining_sec
                return result

        base_up = compute_black_scholes_binary_probability(
            spot_price=current,
            strike_price=strike_value,
            sigma_annual=sigma_annual,
            time_remaining_sec=time_remaining_sec,
            seconds_per_year=float(self._config.seconds_per_year),
        )

        momentum_roc = 0.0
        reversion_signal = 0.0
        final_up = base_up
        if time_remaining_sec > float(self._config.near_expiry_guard_sec):
            momentum_roc = compute_momentum_roc(observations, int(self._config.momentum_lookback))
            reversion_signal = compute_reversion_signal(observations, int(self._config.reversion_lookback))
            logit = _logit(base_up)
            logit += float(self._config.logit_momentum_weight) * momentum_roc
            logit += float(self._config.logit_reversion_weight) * reversion_signal
            final_up = _clamp_probability(_sigmoid(logit))

        dead_zone = float(self._config.dead_zone)
        if abs(final_up - 0.5) < dead_zone:
            result = self._empty_result("dead_zone")
            result.up_probability = final_up
            result.base_probability = base_up
            result.final_probability = final_up
            result.sigma_annual = sigma_annual
            result.mean_sigma_annual = mean_sigma_annual
            result.momentum_roc = momentum_roc
            result.reversion_signal = reversion_signal
            result.time_remaining_sec = time_remaining_sec
            return result

        direction_threshold = float(self._config.direction_threshold)
        direction: Literal["UP", "DOWN", "NEUTRAL"]
        trade_probability: float
        market_price: float
        if final_up >= direction_threshold:
            direction = "UP"
            trade_probability = final_up
            market_price = _clamp_probability(float(data.market_up_price))
        elif final_up <= (1.0 - direction_threshold):
            direction = "DOWN"
            trade_probability = 1.0 - final_up
            market_price = _clamp_probability(float(data.market_down_price))
        else:
            result = self._empty_result("direction_neutral")
            result.up_probability = final_up
            result.base_probability = base_up
            result.final_probability = final_up
            result.sigma_annual = sigma_annual
            result.mean_sigma_annual = mean_sigma_annual
            result.momentum_roc = momentum_roc
            result.reversion_signal = reversion_signal
            result.time_remaining_sec = time_remaining_sec
            return result

        edge_pp = abs(trade_probability - market_price)
        if edge_pp < float(self._config.min_edge_pp):
            result = self._empty_result("edge_too_small")
            result.up_probability = final_up
            result.trade_probability = trade_probability
            result.direction = direction
            result.base_probability = base_up
            result.final_probability = final_up
            result.sigma_annual = sigma_annual
            result.mean_sigma_annual = mean_sigma_annual
            result.momentum_roc = momentum_roc
            result.reversion_signal = reversion_signal
            result.time_remaining_sec = time_remaining_sec
            result.edge_pp = edge_pp
            return result

        margin_pp = trade_probability - market_price
        if margin_pp < float(self._config.min_margin_pp):
            result = self._empty_result("margin_too_small")
            result.up_probability = final_up
            result.trade_probability = trade_probability
            result.direction = direction
            result.base_probability = base_up
            result.final_probability = final_up
            result.sigma_annual = sigma_annual
            result.mean_sigma_annual = mean_sigma_annual
            result.momentum_roc = momentum_roc
            result.reversion_signal = reversion_signal
            result.time_remaining_sec = time_remaining_sec
            result.edge_pp = edge_pp
            result.margin_pp = margin_pp
            return result

        ev_result = calculate_ev(
            market_price=market_price,
            your_probability=trade_probability,
            min_ev_threshold=float(self._config.min_ev_threshold),
            fee_rate=max(0.0, float(data.fee_rate)),
        )
        if not ev_result.passes:
            result = self._empty_result("ev_too_small")
            result.up_probability = final_up
            result.trade_probability = trade_probability
            result.direction = direction
            result.base_probability = base_up
            result.final_probability = final_up
            result.sigma_annual = sigma_annual
            result.mean_sigma_annual = mean_sigma_annual
            result.momentum_roc = momentum_roc
            result.reversion_signal = reversion_signal
            result.time_remaining_sec = time_remaining_sec
            result.edge_pp = edge_pp
            result.margin_pp = margin_pp
            result.ev = float(ev_result.ev)
            result.ev_roi = float(ev_result.roi)
            return result

        score = int(round(_clamp_probability(trade_probability) * 100.0))
        return PrimaryProbabilityResult(
            up_probability=final_up,
            trade_probability=trade_probability,
            direction=direction,
            score=max(0, min(100, score)),
            base_probability=base_up,
            final_probability=final_up,
            sigma_annual=sigma_annual,
            mean_sigma_annual=mean_sigma_annual,
            momentum_roc=momentum_roc,
            reversion_signal=reversion_signal,
            time_remaining_sec=time_remaining_sec,
            edge_pp=edge_pp,
            margin_pp=margin_pp,
            ev=float(ev_result.ev),
            ev_roi=float(ev_result.roi),
            passes=True,
            skip_reason="",
            probability_source="primary_probability",
        )

    @staticmethod
    def _empty_result(skip_reason: str) -> PrimaryProbabilityResult:
        return PrimaryProbabilityResult(
            up_probability=0.5,
            trade_probability=0.5,
            direction="NEUTRAL",
            score=50,
            base_probability=0.5,
            final_probability=0.5,
            sigma_annual=0.0,
            mean_sigma_annual=0.0,
            momentum_roc=0.0,
            reversion_signal=0.0,
            time_remaining_sec=0.0,
            edge_pp=0.0,
            margin_pp=0.0,
            ev=0.0,
            ev_roi=0.0,
            passes=False,
            skip_reason=skip_reason,
            probability_source="primary_probability",
        )
