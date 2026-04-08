from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _clamp_unit_interval(value: float) -> float:
    return max(0.0, min(float(value), 1.0))


def compute_hrs(uncertainty_score: float, mispricing_symmetry: float) -> float:
    """HRS = uncertainty_score * 0.60 + mispricing_symmetry * 0.40."""
    uncertainty = _clamp_unit_interval(uncertainty_score)
    symmetry = _clamp_unit_interval(mispricing_symmetry)
    return (uncertainty * 0.60) + (symmetry * 0.40)


def map_recommendation_label(
    worst_case_net: float,
    hrs: float,
    *,
    final_hybrid_score: float | None = None,
    execute_threshold: float = 0.48,
    strong_threshold: float = 0.68,
) -> str:
    if final_hybrid_score is not None:
        score = float(final_hybrid_score)
        if score >= float(strong_threshold):
            return "Strong Hedge"
        if score >= float(execute_threshold):
            return "Marginal Hedge"
        return "Below Threshold"

    if float(worst_case_net) <= 0.0:
        return "No Hedge"
    if float(hrs) >= 0.60:
        return "Strong Hedge"
    if float(hrs) >= 0.35:
        return "Marginal Hedge"
    return "Hedge Exists"


@dataclass(slots=True, frozen=True)
class HedgeMarket:
    input_link: str
    market_id: str
    slug: str
    question: str
    outcome_labels: tuple[str, str]
    outcome_token_ids: dict[str, str]
    outcome_prices: dict[str, float]
    is_live: bool
    closed: bool
    created_at: datetime = field(default_factory=_utc_now)

    def token_for_outcome(self, outcome_label: str) -> str:
        token_id = self.outcome_token_ids.get(str(outcome_label))
        if not token_id:
            raise KeyError(f"Missing token id for outcome '{outcome_label}'")
        return token_id


@dataclass(slots=True, frozen=True)
class HedgeResearchSnapshot:
    source_weights: dict[str, float]
    uncertainty_score: float
    mispricing_symmetry: float
    hrs: float
    # HRS-only recommendation (profitability gate is applied after calculation).
    hrs_label: str
    source_outputs: dict[str, str] = field(default_factory=dict)
    # Per-source detail from meta-judge: {"grok": {"winner": "Yes", "confidence": 0.7}, ...}
    source_details: dict[str, dict[str, Any]] = field(default_factory=dict)
    meta_judge_raw: str | None = None
    market_prob_a: float = 0.5
    market_prob_b: float = 0.5
    gemini_prob_a: float = 0.5
    gemini_prob_b: float = 0.5
    gemini_confidence: float = 0.0
    model_prob_a: float = 0.5
    model_prob_b: float = 0.5
    probability_note: str | None = None
    created_at: datetime = field(default_factory=_utc_now)

    def to_payload(self) -> dict[str, Any]:
        return {
            "source_weights": dict(self.source_weights),
            "uncertainty_score": float(self.uncertainty_score),
            "mispricing_symmetry": float(self.mispricing_symmetry),
            "hrs": float(self.hrs),
            "hrs_label": self.hrs_label,
            "source_outputs": dict(self.source_outputs),
            "source_details": {k: dict(v) for k, v in self.source_details.items()},
            "meta_judge_raw": self.meta_judge_raw,
            "market_prob_a": float(self.market_prob_a),
            "market_prob_b": float(self.market_prob_b),
            "gemini_prob_a": float(self.gemini_prob_a),
            "gemini_prob_b": float(self.gemini_prob_b),
            "gemini_confidence": float(self.gemini_confidence),
            "model_prob_a": float(self.model_prob_a),
            "model_prob_b": float(self.model_prob_b),
            "probability_note": self.probability_note,
            "created_at": self.created_at.isoformat(),
        }


@dataclass(slots=True, frozen=True)
class HedgeCalculationSnapshot:
    market_id: str
    stake_per_outcome: float
    outcome_a_label: str
    outcome_b_label: str
    entry_price_a: float
    entry_price_b: float
    size_a: float
    size_b: float
    total_capital: float
    gross_payout_a: float
    gross_payout_b: float
    fee_reserve_total: float
    slippage_reserve_total: float
    net_if_a_wins: float
    net_if_b_wins: float
    worst_case_net: float
    best_case_net: float
    executable: bool
    quote_age_seconds: float | None = None
    sizing_mode: str = "balanced"
    stake_a: float = 0.0
    stake_b: float = 0.0
    sizing_weight_a: float = 0.5
    sizing_weight_b: float = 0.5
    market_prob_a: float = 0.5
    market_prob_b: float = 0.5
    ev_net: float = 0.0
    ev_roi: float = 0.0
    ev_score: float = 0.5
    base_hybrid_score: float = 0.0
    mc_risk_score: float | None = None
    final_hybrid_score: float = 0.0
    hybrid_label: str = "No Hedge"
    execute_allowed: bool = False
    mc_status: str = "not_run"
    mc_expected_pnl: float | None = None
    mc_expected_roi: float | None = None
    mc_prob_profit: float | None = None
    mc_prob_breakeven_or_better: float | None = None
    mc_p5_pnl: float | None = None
    mc_p50_pnl: float | None = None
    mc_p95_pnl: float | None = None
    mc_cvar_95: float | None = None
    mc_max_draw_proxy: float | None = None
    sizing_note: str | None = None
    created_at: datetime = field(default_factory=_utc_now)

    def to_payload(self) -> dict[str, Any]:
        return {
            "market_id": self.market_id,
            "stake_per_outcome": float(self.stake_per_outcome),
            "outcome_a_label": self.outcome_a_label,
            "outcome_b_label": self.outcome_b_label,
            "entry_price_a": float(self.entry_price_a),
            "entry_price_b": float(self.entry_price_b),
            "size_a": float(self.size_a),
            "size_b": float(self.size_b),
            "total_capital": float(self.total_capital),
            "gross_payout_a": float(self.gross_payout_a),
            "gross_payout_b": float(self.gross_payout_b),
            "fee_reserve_total": float(self.fee_reserve_total),
            "slippage_reserve_total": float(self.slippage_reserve_total),
            "net_if_a_wins": float(self.net_if_a_wins),
            "net_if_b_wins": float(self.net_if_b_wins),
            "worst_case_net": float(self.worst_case_net),
            "best_case_net": float(self.best_case_net),
            "executable": bool(self.executable),
            "quote_age_seconds": self.quote_age_seconds,
            "sizing_mode": self.sizing_mode,
            "stake_a": float(self.stake_a),
            "stake_b": float(self.stake_b),
            "sizing_weight_a": float(self.sizing_weight_a),
            "sizing_weight_b": float(self.sizing_weight_b),
            "market_prob_a": float(self.market_prob_a),
            "market_prob_b": float(self.market_prob_b),
            "ev_net": float(self.ev_net),
            "ev_roi": float(self.ev_roi),
            "ev_score": float(self.ev_score),
            "base_hybrid_score": float(self.base_hybrid_score),
            "mc_risk_score": self.mc_risk_score,
            "final_hybrid_score": float(self.final_hybrid_score),
            "hybrid_label": self.hybrid_label,
            "execute_allowed": bool(self.execute_allowed),
            "mc_status": self.mc_status,
            "mc_expected_pnl": self.mc_expected_pnl,
            "mc_expected_roi": self.mc_expected_roi,
            "mc_prob_profit": self.mc_prob_profit,
            "mc_prob_breakeven_or_better": self.mc_prob_breakeven_or_better,
            "mc_p5_pnl": self.mc_p5_pnl,
            "mc_p50_pnl": self.mc_p50_pnl,
            "mc_p95_pnl": self.mc_p95_pnl,
            "mc_cvar_95": self.mc_cvar_95,
            "mc_max_draw_proxy": self.mc_max_draw_proxy,
            "sizing_note": self.sizing_note,
            "created_at": self.created_at.isoformat(),
        }


@dataclass(slots=True, frozen=True)
class HedgeLegResult:
    leg_label: str
    token_id: str
    success: bool
    order_id: str | None = None
    status: str | None = None
    fill_price: float | None = None
    fill_size: float | None = None
    error: str | None = None

    def to_payload(self) -> dict[str, Any]:
        return {
            "leg_label": self.leg_label,
            "token_id": self.token_id,
            "success": bool(self.success),
            "order_id": self.order_id,
            "status": self.status,
            "fill_price": self.fill_price,
            "fill_size": self.fill_size,
            "error": self.error,
        }


@dataclass(slots=True, frozen=True)
class HedgeExecutionResult:
    market_id: str
    success: bool
    recalc_snapshot: HedgeCalculationSnapshot
    leg_1: HedgeLegResult | None = None
    leg_2: HedgeLegResult | None = None
    partial_fill_alert: bool = False
    error: str | None = None
    created_at: datetime = field(default_factory=_utc_now)

    def to_payload(self) -> dict[str, Any]:
        return {
            "market_id": self.market_id,
            "success": bool(self.success),
            "recalc_snapshot": self.recalc_snapshot.to_payload(),
            "leg_1": None if self.leg_1 is None else self.leg_1.to_payload(),
            "leg_2": None if self.leg_2 is None else self.leg_2.to_payload(),
            "partial_fill_alert": bool(self.partial_fill_alert),
            "error": self.error,
            "created_at": self.created_at.isoformat(),
        }
