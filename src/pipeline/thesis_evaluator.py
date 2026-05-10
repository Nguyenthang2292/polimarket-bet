from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

from src.events.schemas import EnrichedSignalEvent, MarketCandidateEvent
from src.pipeline.information_gate import InformationMetricsGate
from src.scoring.engine import ScoringEngine, OpportunityScore


@dataclass(frozen=True)
class ThesisMetrics:
    model_yes_probability: float
    market_yes_probability: float
    probability_source: str
    information_entropy_bits: float | None = None
    information_kl_bits: float | None = None
    information_ev_per_share: float | None = None
    edge_score: float | None = None
    final_confidence: float | None = None
    bayesian_prior_yes_probability: float | None = None
    bayesian_posterior_yes_probability: float | None = None


@dataclass(frozen=True)
class ThesisRevalidationResult:
    approved: bool
    reason: str
    failed_gate: str | None = None
    metrics: ThesisMetrics | None = None


class EntryThesisEvaluator:
    def __init__(
        self,
        scorer: ScoringEngine,
        information_gate: InformationMetricsGate,
    ) -> None:
        self._scorer = scorer
        self._information_gate = information_gate

    def evaluate(
        self,
        candidate: MarketCandidateEvent,
        signal: EnrichedSignalEvent,
    ) -> ThesisRevalidationResult:
        if signal.enrichment_status != "success":
            return ThesisRevalidationResult(
                approved=False,
                reason=f"enrichment_failed status={signal.enrichment_status}",
                failed_gate="enrichment",
            )

        p_model = (
            signal.bayesian_posterior_yes_probability
            if signal.bayesian_posterior_yes_probability is not None
            else signal.predicted_yes_probability
        )

        if p_model is None:
            return ThesisRevalidationResult(
                approved=False,
                reason="missing_model_probability",
                failed_gate="data_availability",
            )

        prob_source = "bayesian" if signal.bayesian_posterior_yes_probability is not None else "raw"
        
        # 1. Information Gate
        info_result = self._information_gate.evaluate(candidate, signal)
        
        metrics = ThesisMetrics(
            model_yes_probability=p_model,
            market_yes_probability=candidate.implied_prob_yes,
            probability_source=prob_source,
            information_entropy_bits=info_result.metrics.entropy_bits if info_result.metrics else None,
            information_kl_bits=info_result.metrics.kl_bits if info_result.metrics else None,
            information_ev_per_share=info_result.metrics.ev_per_share if info_result.metrics else None,
            bayesian_prior_yes_probability=signal.bayesian_prior_yes_probability,
            bayesian_posterior_yes_probability=signal.bayesian_posterior_yes_probability,
        )

        if not info_result.approved:
            return ThesisRevalidationResult(
                approved=False,
                reason=f"information_gate_failed reason={info_result.reason}",
                failed_gate="information_theory",
                metrics=metrics,
            )

        # 2. EV Gate
        if self._str_flag("EV_GATE_ENABLED", True):
            ev_side, ev_prob, mkt_price = self._resolve_ev_contract(p_model, candidate.implied_prob_yes)
            ev = self._calculate_ev(ev_prob, mkt_price)
            ev_threshold = self._float_env("EV_MIN_THRESHOLD", 0.0)
            
            if ev < ev_threshold:
                return ThesisRevalidationResult(
                    approved=False,
                    reason=f"ev_below_threshold ev={ev:.4f} threshold={ev_threshold:.4f} side={ev_side}",
                    failed_gate="ev",
                    metrics=metrics,
                )

        # 3. Longshot Gate
        if self._str_flag("LONGSHOT_GATE_ENABLED", True):
            side, your_prob, token_price = self._resolve_ev_contract(p_model, candidate.implied_prob_yes)
            ev = self._calculate_ev(your_prob, token_price)
            
            longshot_price_ceiling = self._float_env("LONGSHOT_PRICE_CEILING", 0.10)
            near_certainty_price_floor = self._float_env("NEAR_CERTAINTY_PRICE_FLOOR", 0.90)
            
            zone = None
            required_ev = 0.0
            if token_price < longshot_price_ceiling:
                zone = "longshot"
                required_ev = self._float_env("LONGSHOT_MIN_EV", 0.07)
            elif token_price > near_certainty_price_floor:
                zone = "near_certainty"
                required_ev = self._float_env("NEAR_CERTAINTY_MIN_EV", 0.0)
                
            if zone is not None and ev < required_ev:
                return ThesisRevalidationResult(
                    approved=False,
                    reason=f"longshot_bias_gate zone={zone} ev={ev:.4f} required={required_ev:.4f}",
                    failed_gate="longshot",
                    metrics=metrics,
                )

        # 4. Scoring Engine
        agreement_ratio = signal.agreement_ratio if signal.agreement_ratio is not None else 0.5
        # For scoring, we use the same probability as DecisionEngine (raw if available for edge)
        raw_model_yes = signal.base_predicted_yes_probability if signal.base_predicted_yes_probability is not None else signal.predicted_yes_probability
        scoring_prob = raw_model_yes if raw_model_yes is not None else p_model

        score = self._scorer.compute(
            market_id=candidate.market_id,
            implied_prob_market=candidate.implied_prob_yes,
            implied_prob_grok=scoring_prob,
            agreement_ratio=agreement_ratio,
            source_quality=signal.source_quality or 0.5,
            signal_stability=signal.confidence_score or 0.5,
            liquidity=candidate.liquidity,
        )

        metrics = dataclass_update(
            metrics,
            edge_score=score.edge_score,
            final_confidence=score.final_confidence,
        )

        if not score.passes_gate:
            gate_fail_reason = "score_gate_failed"
            if not score.meets_edge_gate:
                gate_fail_reason = f"edge_below_gate score={score.edge_score:.3f} gate={score.edge_score_gate:.3f}"
            elif not score.meets_confidence_gate:
                gate_fail_reason = f"confidence_below_gate score={score.final_confidence:.3f} gate={score.confidence_gate:.3f}"
            
            return ThesisRevalidationResult(
                approved=False,
                reason=gate_fail_reason,
                failed_gate="scoring",
                metrics=metrics,
            )

        return ThesisRevalidationResult(
            approved=True,
            reason="thesis_valid",
            metrics=metrics,
        )

    @staticmethod
    def _str_flag(name: str, default: bool = False) -> bool:
        val = str(os.getenv(name, "")).lower().strip()
        if not val:
            return default
        return val in ("true", "1", "yes", "on")

    @staticmethod
    def _float_env(name: str, default: float) -> float:
        val = str(os.getenv(name, "")).strip()
        if not val:
            return default
        try:
            return float(val)
        except ValueError:
            return default

    @staticmethod
    def _calculate_ev(your_probability: float, market_price: float) -> float:
        profit_per_contract = 1.0 - market_price
        cost_per_contract = market_price
        return (your_probability * profit_per_contract) - ((1.0 - your_probability) * cost_per_contract)

    @staticmethod
    def _resolve_ev_contract(
        predicted_yes_probability: float,
        implied_prob_yes: float,
    ) -> tuple[str, float, float]:
        if predicted_yes_probability >= implied_prob_yes:
            return "YES", predicted_yes_probability, implied_prob_yes
        return "NO", 1.0 - predicted_yes_probability, 1.0 - implied_prob_yes


def dataclass_update(obj: Any, **kwargs: Any) -> Any:
    from dataclasses import replace
    return replace(obj, **kwargs)
