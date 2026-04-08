from __future__ import annotations

import math
from dataclasses import dataclass

from src.hedge.runtime_config import HedgeRuntimeConfig


@dataclass(frozen=True, slots=True)
class HedgeDecisionResult:
    ev_net: float
    ev_roi: float
    ev_score: float
    base_hybrid_score: float
    final_hybrid_score: float
    hybrid_label: str
    execute_allowed: bool


class HedgeDecisionEngine:
    def __init__(self, *, runtime_config: HedgeRuntimeConfig) -> None:
        self._config = runtime_config

    def evaluate(
        self,
        *,
        net_if_a_wins: float,
        net_if_b_wins: float,
        total_capital: float,
        p_model_a: float,
        p_model_b: float,
        hrs: float,
        mc_risk_score: float | None,
    ) -> HedgeDecisionResult:
        if total_capital <= 0:
            raise ValueError("total_capital must be > 0")

        p_a = max(0.0, min(1.0, float(p_model_a)))
        p_b = max(0.0, min(1.0, float(p_model_b)))
        norm = p_a + p_b
        if norm <= 0:
            raise ValueError("Invalid model probabilities")
        p_a = p_a / norm
        p_b = 1.0 - p_a

        ev_net = (p_a * float(net_if_a_wins)) + (p_b * float(net_if_b_wins))
        ev_roi = ev_net / float(total_capital)
        ev_score = _logistic(self._config.hybrid.ev_sigmoid_k * ev_roi)

        weights_sum = self._config.hybrid.ev_weight + self._config.hybrid.hrs_weight
        ev_weight = self._config.hybrid.ev_weight / weights_sum
        hrs_weight = self._config.hybrid.hrs_weight / weights_sum
        hrs_clamped = max(0.0, min(1.0, float(hrs)))
        base_hybrid = (ev_weight * ev_score) + (hrs_weight * hrs_clamped)

        final_hybrid = float(base_hybrid)
        if mc_risk_score is not None:
            mc_clamped = max(0.0, min(1.0, float(mc_risk_score)))
            final_hybrid = (
                (1.0 - self._config.hybrid.mc_weight) * base_hybrid
                + self._config.hybrid.mc_weight * mc_clamped
            )

        label = self._label_from_score(final_hybrid)
        execute_allowed = bool(final_hybrid >= self._config.hybrid.execute_threshold)
        return HedgeDecisionResult(
            ev_net=ev_net,
            ev_roi=ev_roi,
            ev_score=ev_score,
            base_hybrid_score=base_hybrid,
            final_hybrid_score=final_hybrid,
            hybrid_label=label,
            execute_allowed=execute_allowed,
        )

    def _label_from_score(self, score: float) -> str:
        if score >= self._config.hybrid.strong_threshold:
            return "Strong Hedge"
        if score >= self._config.hybrid.execute_threshold:
            return "Marginal Hedge"
        return "Below Threshold"


def display_hybrid_label(label: str) -> str:
    if str(label).strip().lower() == "below threshold":
        return "Hedge Exists - Score Too Low"
    return str(label)


def _logistic(value: float) -> float:
    bounded = max(-60.0, min(60.0, float(value)))
    return 1.0 / (1.0 + math.exp(-bounded))
