from __future__ import annotations

from dataclasses import dataclass

from src.hedge.runtime_config import HedgeRuntimeConfig


@dataclass(frozen=True, slots=True)
class HedgeSizingResult:
    mode: str
    weight_a: float
    weight_b: float
    stake_a: float
    stake_b: float
    low_prob_leg: str
    high_prob_leg: str
    sizing_note: str | None = None


class HedgeSizingStrategyEngine:
    def __init__(self, *, runtime_config: HedgeRuntimeConfig) -> None:
        self._config = runtime_config

    def compute(
        self,
        *,
        market_prob_a: float,
        market_prob_b: float,
        entry_price_a: float,
        entry_price_b: float,
        fee_rate_a: float,
        fee_rate_b: float,
        slippage_rate_a: float,
        slippage_rate_b: float,
        total_capital: float,
        mode: str,
    ) -> HedgeSizingResult:
        if total_capital <= 0:
            raise ValueError("total_capital must be > 0")
        if not (0.0 < entry_price_a < 1.0) or not (0.0 < entry_price_b < 1.0):
            raise ValueError("entry prices must be inside (0, 1)")

        resolved_mode = str(mode or "").strip().lower() or self._config.sizing.default_mode
        if resolved_mode not in {"balanced", "aggressive", "safestest"}:
            raise ValueError(f"Unsupported sizing mode: {mode}")

        low_prob_leg = "a" if market_prob_a <= market_prob_b else "b"
        high_prob_leg = "a" if low_prob_leg == "b" else "b"

        if resolved_mode == "balanced":
            weight_a, weight_b = (0.5, 0.5)
            note = "balanced: fixed 50/50 allocation"
        elif resolved_mode == "aggressive":
            weight_a, weight_b, note = self._aggressive_weights(
                market_prob_a=market_prob_a,
                market_prob_b=market_prob_b,
                low_prob_leg=low_prob_leg,
            )
        else:
            weight_a, weight_b, note = self._safestest_weights(
                high_prob_leg=high_prob_leg,
                total_capital=total_capital,
                entry_price_a=entry_price_a,
                entry_price_b=entry_price_b,
                fee_rate_a=fee_rate_a,
                fee_rate_b=fee_rate_b,
                slippage_rate_a=slippage_rate_a,
                slippage_rate_b=slippage_rate_b,
            )

        weight_a = _clamp(weight_a, 0.0, 1.0)
        weight_b = _clamp(weight_b, 0.0, 1.0)
        weight_sum = weight_a + weight_b
        if weight_sum <= 0:
            raise ValueError("Invalid weight sum")
        weight_a = weight_a / weight_sum
        weight_b = 1.0 - weight_a

        stake_a = total_capital * weight_a
        stake_b = total_capital * weight_b
        return HedgeSizingResult(
            mode=resolved_mode,
            weight_a=weight_a,
            weight_b=weight_b,
            stake_a=stake_a,
            stake_b=stake_b,
            low_prob_leg=low_prob_leg,
            high_prob_leg=high_prob_leg,
            sizing_note=note,
        )

    def candidate_weight_grid(self, *, base_weight_a: float, mode: str, low_prob_leg: str, high_prob_leg: str) -> list[float]:
        steps = max(int(self._config.monte_carlo.candidate_steps_per_side), 0)
        if steps == 0:
            return [float(base_weight_a)]

        resolved_mode = str(mode or "").strip().lower()
        weights: set[float] = {round(_clamp(float(base_weight_a), 0.0, 1.0), 6)}
        if resolved_mode == "balanced":
            for i in range(-steps, steps + 1):
                candidate = _clamp(0.5 + (i * 0.02), 0.0, 1.0)
                weights.add(round(candidate, 6))
        elif resolved_mode == "aggressive":
            tilt_cfg = self._config.sizing.aggressive
            if low_prob_leg == "a":
                lower_bound = _clamp(0.5 + tilt_cfg.tilt_min, 0.0, 1.0)
                upper_bound = _clamp(0.5 + tilt_cfg.tilt_max, 0.0, 1.0)
            else:
                lower_bound = _clamp(0.5 - tilt_cfg.tilt_max, 0.0, 1.0)
                upper_bound = _clamp(0.5 - tilt_cfg.tilt_min, 0.0, 1.0)
            for i in range(-steps, steps + 1):
                candidate = _clamp(float(base_weight_a) + (i * 0.02), lower_bound, upper_bound)
                weights.add(round(candidate, 6))
        else:
            safest = self._config.sizing.safestest
            lower = safest.min_high_prob_weight
            upper = safest.max_high_prob_weight
            span = max(upper - lower, 0.0)
            for i in range(0, max((steps * 2) + 1, 1)):
                ratio = i / max((steps * 2), 1)
                w_high = lower + (ratio * span)
                if high_prob_leg == "a":
                    weights.add(round(_clamp(w_high, 0.0, 1.0), 6))
                else:
                    weights.add(round(_clamp(1.0 - w_high, 0.0, 1.0), 6))
        return sorted(weights)

    def _aggressive_weights(
        self,
        *,
        market_prob_a: float,
        market_prob_b: float,
        low_prob_leg: str,
    ) -> tuple[float, float, str]:
        aggressive = self._config.sizing.aggressive
        edge = abs(float(market_prob_a) - float(market_prob_b))
        tilt = _clamp(
            aggressive.base_tilt + (aggressive.edge_multiplier * edge),
            aggressive.tilt_min,
            aggressive.tilt_max,
        )
        if low_prob_leg == "a":
            return (
                0.5 + tilt,
                0.5 - tilt,
                f"aggressive: tilt={tilt:.4f}, extra capital -> low_prob_leg=a",
            )
        return (
            0.5 - tilt,
            0.5 + tilt,
            f"aggressive: tilt={tilt:.4f}, extra capital -> low_prob_leg=b",
        )

    def _safestest_weights(
        self,
        *,
        high_prob_leg: str,
        total_capital: float,
        entry_price_a: float,
        entry_price_b: float,
        fee_rate_a: float,
        fee_rate_b: float,
        slippage_rate_a: float,
        slippage_rate_b: float,
    ) -> tuple[float, float, str]:
        safest_cfg = self._config.sizing.safestest
        high_price = entry_price_a if high_prob_leg == "a" else entry_price_b
        high_fee = fee_rate_a if high_prob_leg == "a" else fee_rate_b
        high_slip = slippage_rate_a if high_prob_leg == "a" else slippage_rate_b
        low_fee = fee_rate_b if high_prob_leg == "a" else fee_rate_a
        low_slip = slippage_rate_b if high_prob_leg == "a" else slippage_rate_a

        denominator = (1.0 / high_price) - high_fee - high_slip + low_fee + low_slip
        note_parts: list[str] = []
        if denominator <= 0.0:
            w_high: float | None = None
            note_parts.append("safestest: closed-form skipped (denominator <= 0)")
        else:
            w_high_star = (1.0 + low_fee + low_slip) / denominator
            if safest_cfg.min_high_prob_weight <= w_high_star <= safest_cfg.max_high_prob_weight:
                w_high = max(w_high_star, 0.5)
                note_parts.append("safestest: closed-form weight accepted")
            else:
                w_high = None
                note_parts.append("safestest: closed-form out of range, using best-effort")

        if w_high is None:
            w_high = self._best_effort_high_weight(
                high_prob_leg=high_prob_leg,
                total_capital=total_capital,
                entry_price_a=entry_price_a,
                entry_price_b=entry_price_b,
                fee_rate_a=fee_rate_a,
                fee_rate_b=fee_rate_b,
                slippage_rate_a=slippage_rate_a,
                slippage_rate_b=slippage_rate_b,
            )

        w_high = _clamp(w_high, safest_cfg.min_high_prob_weight, safest_cfg.max_high_prob_weight)
        w_high = max(w_high, 0.5)
        if high_prob_leg == "a":
            return (w_high, 1.0 - w_high, "; ".join(note_parts))
        return (1.0 - w_high, w_high, "; ".join(note_parts))

    def _best_effort_high_weight(
        self,
        *,
        high_prob_leg: str,
        total_capital: float,
        entry_price_a: float,
        entry_price_b: float,
        fee_rate_a: float,
        fee_rate_b: float,
        slippage_rate_a: float,
        slippage_rate_b: float,
    ) -> float:
        safest_cfg = self._config.sizing.safestest
        low = safest_cfg.min_high_prob_weight
        high = safest_cfg.max_high_prob_weight
        best_weight = low
        best_abs = float("inf")
        for i in range(0, 101):
            w_high = low + ((high - low) * (i / 100.0))
            if high_prob_leg == "a":
                stake_a = total_capital * w_high
                stake_b = total_capital * (1.0 - w_high)
                payout = stake_a / entry_price_a
            else:
                stake_b = total_capital * w_high
                stake_a = total_capital * (1.0 - w_high)
                payout = stake_b / entry_price_b
            reserve = (
                stake_a * (fee_rate_a + slippage_rate_a)
                + stake_b * (fee_rate_b + slippage_rate_b)
            )
            net_high_win = payout - total_capital - reserve
            current_abs = abs(net_high_win)
            if current_abs < best_abs:
                best_abs = current_abs
                best_weight = w_high
        return best_weight


def _clamp(value: float, minimum: float, maximum: float) -> float:
    return max(minimum, min(maximum, float(value)))
