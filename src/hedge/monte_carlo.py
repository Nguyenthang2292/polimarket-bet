from __future__ import annotations

import random
from dataclasses import dataclass
from statistics import mean
from typing import Iterable

from src.hedge.runtime_config import HedgeRuntimeConfig


@dataclass(frozen=True, slots=True)
class HedgeMonteCarloStats:
    expected_pnl: float
    expected_roi: float
    prob_profit: float
    prob_breakeven_or_better: float
    high_prob_win_prob_breakeven_or_better: float
    high_prob_win_p50_pnl: float
    p5_pnl: float
    p50_pnl: float
    p95_pnl: float
    cvar_95: float
    max_draw_proxy: float
    mc_risk_score: float


@dataclass(frozen=True, slots=True)
class HedgeMonteCarloResult:
    selected_weight_a: float
    stats: HedgeMonteCarloStats
    objective_score: float


class HedgeMonteCarloEngine:
    def __init__(self, *, runtime_config: HedgeRuntimeConfig, seed: int | None = None) -> None:
        self._config = runtime_config
        self._rng = random.Random(seed)

    def run(
        self,
        *,
        mode: str,
        candidate_weights_a: Iterable[float],
        total_capital: float,
        entry_price_a: float,
        entry_price_b: float,
        fee_rate_a: float,
        fee_rate_b: float,
        slippage_rate_a: float,
        slippage_rate_b: float,
        p_model_a: float,
        p_mkt_a: float,
        hrs: float,
        high_prob_leg: str,
        delta_cap: float,
    ) -> HedgeMonteCarloResult:
        best_result: HedgeMonteCarloResult | None = None
        for weight_a in candidate_weights_a:
            clamped_weight_a = _clamp(float(weight_a), 0.0, 1.0)
            stake_a = total_capital * clamped_weight_a
            stake_b = total_capital - stake_a
            stats = self._simulate_candidate(
                total_capital=total_capital,
                stake_a=stake_a,
                stake_b=stake_b,
                entry_price_a=entry_price_a,
                entry_price_b=entry_price_b,
                fee_rate_a=fee_rate_a,
                fee_rate_b=fee_rate_b,
                slippage_rate_a=slippage_rate_a,
                slippage_rate_b=slippage_rate_b,
                p_model_a=p_model_a,
                p_mkt_a=p_mkt_a,
                hrs=hrs,
                high_prob_leg=high_prob_leg,
                delta_cap=delta_cap,
            )
            objective = self._objective_score(
                mode=mode,
                stats=stats,
                total_capital=total_capital,
                high_prob_leg=high_prob_leg,
                weight_a=clamped_weight_a,
            )
            candidate_result = HedgeMonteCarloResult(
                selected_weight_a=clamped_weight_a,
                stats=stats,
                objective_score=objective,
            )
            if best_result is None or candidate_result.objective_score > best_result.objective_score:
                best_result = candidate_result

        if best_result is None:
            raise ValueError("No Monte Carlo candidate generated")
        return best_result

    def _simulate_candidate(
        self,
        *,
        total_capital: float,
        stake_a: float,
        stake_b: float,
        entry_price_a: float,
        entry_price_b: float,
        fee_rate_a: float,
        fee_rate_b: float,
        slippage_rate_a: float,
        slippage_rate_b: float,
        p_model_a: float,
        p_mkt_a: float,
        hrs: float,
        high_prob_leg: str,
        delta_cap: float,
    ) -> HedgeMonteCarloStats:
        paths = max(int(self._config.monte_carlo.interactive_paths), 100)
        sigma = (
            self._config.monte_carlo.prob_sigma_min
            + self._config.monte_carlo.prob_sigma_hrs * (1.0 - _clamp(hrs, 0.0, 1.0))
            + self._config.monte_carlo.prob_sigma_drift * abs(float(p_model_a) - float(p_mkt_a))
        )
        p_floor = _clamp(float(p_mkt_a) - delta_cap, 0.0, 1.0)
        p_ceil = _clamp(float(p_mkt_a) + delta_cap, 0.0, 1.0)

        pnl_values: list[float] = []
        high_prob_win_pnl_values: list[float] = []
        for _ in range(paths):
            # Truncated normal via rejection sampling (max 50 attempts before clamp fallback).
            p_true_a = _clamp(p_floor, 0.0, 1.0)
            for _ in range(50):
                candidate = self._rng.gauss(p_model_a, sigma)
                if p_floor <= candidate <= p_ceil:
                    p_true_a = candidate
                    break
            else:
                p_true_a = _clamp(self._rng.gauss(p_model_a, sigma), p_floor, p_ceil)
            outcome_a_wins = self._rng.random() <= p_true_a

            slip_mult_a = self._rng.triangular(
                self._config.monte_carlo.slippage_multiplier_min,
                self._config.monte_carlo.slippage_multiplier_max,
                self._config.monte_carlo.slippage_multiplier_mode,
            )
            slip_mult_b = self._rng.triangular(
                self._config.monte_carlo.slippage_multiplier_min,
                self._config.monte_carlo.slippage_multiplier_max,
                self._config.monte_carlo.slippage_multiplier_mode,
            )
            fee_jitter_a = 1.0 + self._rng.uniform(
                -self._config.monte_carlo.fee_jitter_pct,
                self._config.monte_carlo.fee_jitter_pct,
            )
            fee_jitter_b = 1.0 + self._rng.uniform(
                -self._config.monte_carlo.fee_jitter_pct,
                self._config.monte_carlo.fee_jitter_pct,
            )

            effective_fee_a = max(0.0, fee_rate_a * fee_jitter_a)
            effective_fee_b = max(0.0, fee_rate_b * fee_jitter_b)
            effective_slip_a = max(0.0, slippage_rate_a * slip_mult_a)
            effective_slip_b = max(0.0, slippage_rate_b * slip_mult_b)

            payout = (stake_a / entry_price_a) if outcome_a_wins else (stake_b / entry_price_b)
            reserve_total = (
                stake_a * (effective_fee_a + effective_slip_a)
                + stake_b * (effective_fee_b + effective_slip_b)
            )
            pnl = payout - total_capital - reserve_total
            pnl_values.append(pnl)
            high_prob_leg_wins = outcome_a_wins if high_prob_leg == "a" else not outcome_a_wins
            if high_prob_leg_wins:
                high_prob_win_pnl_values.append(pnl)

        pnl_sorted = sorted(pnl_values)
        high_prob_win_sorted = sorted(high_prob_win_pnl_values) if high_prob_win_pnl_values else pnl_sorted
        expected_pnl = mean(pnl_values)
        expected_roi = expected_pnl / total_capital
        prob_profit = sum(1 for value in pnl_values if value > 0.0) / len(pnl_values)
        prob_breakeven_or_better = sum(1 for value in pnl_values if value >= 0.0) / len(pnl_values)
        high_prob_win_prob_breakeven_or_better = (
            sum(1 for value in high_prob_win_sorted if value >= 0.0) / len(high_prob_win_sorted)
        )
        high_prob_win_p50_pnl = _quantile(high_prob_win_sorted, 0.50)
        p5 = _quantile(pnl_sorted, 0.05)
        p50 = _quantile(pnl_sorted, 0.50)
        p95 = _quantile(pnl_sorted, 0.95)
        tail_count = max(int(len(pnl_sorted) * 0.05), 1)
        cvar_95 = mean(pnl_sorted[:tail_count])
        max_draw_proxy = min(pnl_sorted)

        p50_component = _logistic(self._config.monte_carlo.mc_p50_sigmoid_k * (p50 / total_capital))
        tail_component = _logistic(self._config.monte_carlo.mc_cvar_sigmoid_k * (cvar_95 / total_capital))
        mc_risk_score = _clamp(
            0.50 * prob_profit + 0.30 * p50_component + 0.20 * tail_component,
            0.0,
            1.0,
        )

        return HedgeMonteCarloStats(
            expected_pnl=expected_pnl,
            expected_roi=expected_roi,
            prob_profit=prob_profit,
            prob_breakeven_or_better=prob_breakeven_or_better,
            high_prob_win_prob_breakeven_or_better=high_prob_win_prob_breakeven_or_better,
            high_prob_win_p50_pnl=high_prob_win_p50_pnl,
            p5_pnl=p5,
            p50_pnl=p50,
            p95_pnl=p95,
            cvar_95=cvar_95,
            max_draw_proxy=max_draw_proxy,
            mc_risk_score=mc_risk_score,
        )

    def _objective_score(
        self,
        *,
        mode: str,
        stats: HedgeMonteCarloStats,
        total_capital: float,
        high_prob_leg: str,
        weight_a: float,
    ) -> float:
        resolved_mode = str(mode or "").strip().lower()
        if resolved_mode == "aggressive":
            upside = stats.p95_pnl / total_capital
            tail_penalty = max(0.0, -stats.cvar_95 / total_capital)
            return upside - (0.35 * tail_penalty) + (0.05 * stats.mc_risk_score)

        if resolved_mode == "safestest":
            high_weight = weight_a if high_prob_leg == "a" else (1.0 - weight_a)
            conditional_prob_breakeven = getattr(
                stats,
                "high_prob_win_prob_breakeven_or_better",
                stats.prob_breakeven_or_better,
            )
            conditional_p50_pnl = getattr(stats, "high_prob_win_p50_pnl", stats.p50_pnl)
            median_near_flat_penalty = abs(conditional_p50_pnl) / total_capital
            return (
                conditional_prob_breakeven
                - (0.25 * median_near_flat_penalty)
                + (0.05 * high_weight)
            )

        return stats.mc_risk_score


def _quantile(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    if len(values) == 1:
        return float(values[0])
    idx = _clamp(q, 0.0, 1.0) * (len(values) - 1)
    lower = int(idx)
    upper = min(lower + 1, len(values) - 1)
    fraction = idx - lower
    return (values[lower] * (1.0 - fraction)) + (values[upper] * fraction)


def _logistic(value: float) -> float:
    bounded = _clamp(float(value), -60.0, 60.0)
    return 1.0 / (1.0 + pow(2.718281828459045, -bounded))


def _clamp(value: float, minimum: float, maximum: float) -> float:
    return max(minimum, min(maximum, float(value)))
