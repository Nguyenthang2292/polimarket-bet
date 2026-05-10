from __future__ import annotations

import os
from typing import Any

import structlog

from src.db.models import RiskProfileConfig
from src.events.schemas import EnrichedSignalEvent, MarketCandidateEvent, TradeDecisionEvent, utc_now
from src.risk.gate import RiskGate
from src.risk.sizing import PositionSizer
from src.scoring.engine import ScoringEngine
from src.pipeline.information_gate import InformationMetricsGate, InformationGateConfig
from src.pipeline.thesis_evaluator import EntryThesisEvaluator
from src.config import settings


logger = structlog.get_logger()


def _str_flag(name: str, default: bool = False) -> bool:
    val = str(os.getenv(name, "")).lower().strip()
    if not val:
        return default
    return val in ("true", "1", "yes", "on")


def _float_env(name: str, default: float) -> float:
    val = str(os.getenv(name, "")).strip()
    if not val:
        return default
    try:
        return float(val)
    except ValueError:
        return default


def _calculate_ev(your_probability: float, market_price: float) -> float:
    profit_per_contract = 1.0 - market_price
    cost_per_contract = market_price
    return (your_probability * profit_per_contract) - ((1.0 - your_probability) * cost_per_contract)


def _resolve_ev_contract(
    predicted_yes_probability: float,
    implied_prob_yes: float,
) -> tuple[str, float, float]:
    if predicted_yes_probability >= implied_prob_yes:
        return "YES", predicted_yes_probability, implied_prob_yes
    return "NO", 1.0 - predicted_yes_probability, 1.0 - implied_prob_yes


def _effective_yes_probability(signal: EnrichedSignalEvent) -> float | None:
    if signal.bayesian_posterior_yes_probability is not None:
        return signal.bayesian_posterior_yes_probability
    return signal.predicted_yes_probability


def _probability_source(signal: EnrichedSignalEvent) -> str:
    return "bayesian" if signal.bayesian_posterior_yes_probability is not None else "raw"


def _raw_model_yes_probability(signal: EnrichedSignalEvent) -> float | None:
    if signal.base_predicted_yes_probability is not None:
        return signal.base_predicted_yes_probability
    return signal.predicted_yes_probability


def _compact_text(value: str | None, *, max_len: int = 220) -> str | None:
    if value is None:
        return None
    text = " ".join(str(value).split())
    if not text:
        return None
    if len(text) <= max_len:
        return text
    return f"{text[: max_len - 3].rstrip()}..."


def _describe_enrichment_failure(signal: EnrichedSignalEvent) -> str:
    parts: list[str] = [f"enrichment failed: status={signal.enrichment_status}"]
    if signal.enrichment_source:
        parts.append(f"source={signal.enrichment_source}")
    if signal.missing_sources:
        normalized = ",".join(str(item).strip() for item in signal.missing_sources if str(item).strip())
        if normalized:
            parts.append(f"missing={normalized}")
    if signal.degraded:
        parts.append("degraded=true")
    if signal.fallback_used:
        parts.append("fallback=true")
    detail = _compact_text(signal.raw_analysis)
    if detail:
        parts.append(detail)
    return "; ".join(parts)


class DecisionEngine:
    def __init__(
        self,
        bankroll: float,
        open_positions: int,
        daily_loss_pct: float,
        martingale_engine=None,
        martingale_repo=None,
        event_bus: Any | None = None,
        information_gate: InformationMetricsGate | None = None,
    ) -> None:
        self.bankroll = bankroll
        self.open_positions = open_positions
        self.daily_loss_pct = daily_loss_pct
        self._scorer = ScoringEngine()
        self._gate = RiskGate()
        self._sizer = PositionSizer()
        self._martingale_engine = martingale_engine
        self._martingale_repo = martingale_repo
        self._event_bus = event_bus
        self._information_gate = information_gate or InformationMetricsGate(
            InformationGateConfig.from_settings(settings)
        )
        self._thesis_evaluator = EntryThesisEvaluator(self._scorer, self._information_gate)

    def decide(
        self,
        candidate: MarketCandidateEvent,
        signal: EnrichedSignalEvent,
        profile: RiskProfileConfig,
        sizing_mode: str,
    ) -> TradeDecisionEvent:
        reasons: list[str] = []

        predicted_yes_probability = _effective_yes_probability(signal)
        raw_model_yes_probability = _raw_model_yes_probability(signal)
        probability_source = _probability_source(signal)

        if signal.bayesian_prior_yes_probability is not None and signal.bayesian_posterior_yes_probability is not None:
            lr = signal.bayesian_likelihood_ratio
            adj_lr = signal.bayesian_adjusted_likelihood_ratio
            reliability = signal.bayesian_reliability
            raw_for_reason = (
                raw_model_yes_probability
                if raw_model_yes_probability is not None
                else signal.bayesian_posterior_yes_probability
            )
            reasons.append(
                (
                    f"bayes prior={signal.bayesian_prior_yes_probability:.3f} "
                    f"raw={raw_for_reason:.3f} "
                    f"posterior={signal.bayesian_posterior_yes_probability:.3f} "
                    f"lr={(lr if lr is not None else 0.0):.3f} "
                    f"adj_lr={(adj_lr if adj_lr is not None else 0.0):.3f} "
                    f"reliability={(reliability if reliability is not None else 0.0):.3f} "
                    f"updates={signal.bayesian_update_count} "
                    f"duplicate={'true' if signal.bayesian_duplicate_evidence else 'false'} "
                    f"capped={'true' if signal.bayesian_posterior_capped else 'false'} "
                    f"anchor_gap={(signal.bayesian_market_anchor_gap if signal.bayesian_market_anchor_gap is not None else 0.0):.3f}"
                ),
            )

        thesis_result = self._thesis_evaluator.evaluate(candidate, signal)
        
        if not thesis_result.approved:
            failure_reason = thesis_result.reason
            metrics = thesis_result.metrics

            if thesis_result.failed_gate == "enrichment":
                failure_reason = _describe_enrichment_failure(signal)
            elif thesis_result.failed_gate == "data_availability":
                failure_reason = "missing predicted_yes_probability"
            elif thesis_result.failed_gate == "information_theory":
                if not failure_reason.startswith("information_gate_failed reason="):
                    failure_reason = f"information_gate_failed reason={failure_reason}"
            elif thesis_result.failed_gate == "ev" and metrics is not None:
                model_probability = metrics.model_yes_probability
                ev_side, ev_probability, market_price = _resolve_ev_contract(
                    model_probability,
                    candidate.implied_prob_yes,
                )
                ev_threshold = _float_env("EV_MIN_THRESHOLD", 0.0)
                ev = _calculate_ev(ev_probability, market_price)
                roi = (ev / market_price * 100.0) if market_price > 0 else 0.0
                raw_details = (
                    f" raw_model_yes={raw_model_yes_probability:.3f}"
                    if probability_source == "bayesian" and raw_model_yes_probability is not None
                    else ""
                )
                failure_reason = (
                    f"EV below threshold={ev:.4f} side={ev_side} ROI={roi:.1f}% "
                    f"(model_yes={model_probability:.3f} probability_source={probability_source}{raw_details} "
                    f"market_yes={candidate.implied_prob_yes:.3f}, token_price={market_price:.3f}, "
                    f"threshold={ev_threshold:.4f})"
                )
            elif thesis_result.failed_gate == "longshot" and metrics is not None:
                model_probability = metrics.model_yes_probability
                side, your_probability, token_price = _resolve_ev_contract(
                    model_probability,
                    candidate.implied_prob_yes,
                )
                ev = _calculate_ev(your_probability, token_price)
                zone = None
                required_ev = 0.0
                longshot_price_ceiling = _float_env("LONGSHOT_PRICE_CEILING", 0.10)
                near_certainty_price_floor = _float_env("NEAR_CERTAINTY_PRICE_FLOOR", 0.90)
                if token_price < longshot_price_ceiling:
                    zone = "longshot"
                    required_ev = _float_env("LONGSHOT_MIN_EV", 0.07)
                elif token_price > near_certainty_price_floor:
                    zone = "near_certainty"
                    required_ev = _float_env("NEAR_CERTAINTY_MIN_EV", 0.0)
                raw_details = (
                    f" raw_model_yes={raw_model_yes_probability:.3f}"
                    if probability_source == "bayesian" and raw_model_yes_probability is not None
                    else ""
                )
                if zone is not None:
                    failure_reason = (
                        f"longshot_bias_gate: zone={zone} side={side} token_price={token_price:.3f} "
                        f"ev={ev:.4f} required_ev={required_ev:.4f} "
                        f"(model_yes={model_probability:.3f} probability_source={probability_source}{raw_details} "
                        f"market_yes={candidate.implied_prob_yes:.3f})"
                    )
            elif thesis_result.failed_gate == "scoring" and metrics is not None:
                edge_score = metrics.edge_score
                final_confidence = metrics.final_confidence
                scoring_probability = (
                    raw_model_yes_probability
                    if raw_model_yes_probability is not None
                    else predicted_yes_probability
                )
                edge_gate = _float_env("EDGE_SCORE_GATE", float(getattr(settings, "edge_score_gate", 0.035)))
                confidence_gate = _float_env(
                    "CONFIDENCE_THRESHOLD",
                    float(getattr(settings, "confidence_threshold", 0.60)),
                )
                if (
                    edge_score is not None
                    and scoring_probability is not None
                    and predicted_yes_probability is not None
                    and abs(edge_score) < edge_gate
                ):
                    failure_reason = (
                        f"abs(edge_score)={abs(edge_score):.3f} "
                        f"(scoring_model={scoring_probability:.3f}, effective_model={predicted_yes_probability:.3f}, "
                        f"market={candidate.implied_prob_yes:.3f}, probability_source={probability_source}) "
                        f"< {edge_gate:.3f} gate"
                    )
                elif final_confidence is not None and final_confidence < confidence_gate:
                    failure_reason = (
                        f"final_confidence={final_confidence:.3f} < {confidence_gate:.3f} gate"
                    )

            reasons.append(failure_reason)
            decision = self._skip(candidate.market_id, profile, reasons)
            if thesis_result.metrics:
                decision.model_yes_probability = thesis_result.metrics.model_yes_probability
                decision.market_yes_probability = thesis_result.metrics.market_yes_probability
                decision.information_entropy_bits = thesis_result.metrics.information_entropy_bits
                decision.information_kl_bits = thesis_result.metrics.information_kl_bits
                decision.information_ev_per_share = thesis_result.metrics.information_ev_per_share
                decision.edge_score = thesis_result.metrics.edge_score
                decision.final_confidence = thesis_result.metrics.final_confidence
            
            decision.information_gate_passed = thesis_result.failed_gate != "information_theory"
            decision.information_gate_reason = failure_reason if not thesis_result.approved else "passed"

            self._publish_paper_signal_event(
                candidate=candidate,
                signal=signal,
                profile=profile,
                sizing_mode=sizing_mode,
                decision=decision,
                reasons=reasons,
                score=None,
                summary=failure_reason,
            )
            self._publish_paper_log_line(
                level="warning",
                message=f"paper decision skipped for {candidate.market_id}: {failure_reason}",
                market_id=candidate.market_id,
            )
            return decision

        if thesis_result.metrics and thesis_result.reason != "thesis_valid":
            reasons.append(thesis_result.reason)

        risk_result = self._gate.evaluate(
            profile=profile,
            current_open_positions=self.open_positions,
            daily_loss_pct=self.daily_loss_pct,
            spread=candidate.spread,
            liquidity=candidate.liquidity,
        )
        if not risk_result.approved:
            reasons.append(risk_result.rejection_reason)
            decision = self._skip(candidate.market_id, profile, reasons)
            if thesis_result.metrics:
                 decision.model_yes_probability = thesis_result.metrics.model_yes_probability
                 decision.market_yes_probability = thesis_result.metrics.market_yes_probability
                 decision.information_entropy_bits = thesis_result.metrics.information_entropy_bits
                 decision.information_kl_bits = thesis_result.metrics.information_kl_bits
                 decision.information_ev_per_share = thesis_result.metrics.information_ev_per_share
                 decision.edge_score = thesis_result.metrics.edge_score
                 decision.final_confidence = thesis_result.metrics.final_confidence

            self._publish_paper_signal_event(
                candidate=candidate,
                signal=signal,
                profile=profile,
                sizing_mode=sizing_mode,
                decision=decision,
                reasons=reasons,
                score=None,
                summary=risk_result.rejection_reason,
            )
            self._publish_paper_log_line(
                level="warning",
                message=f"paper decision skipped for {candidate.market_id}: {risk_result.rejection_reason}",
                market_id=candidate.market_id,
            )
            return decision

        def _compute_percent_fallback_stake() -> float:
            return self._sizer.compute_percent(
                bankroll=self.bankroll,
                stake_pct=profile.max_stake_trade_pct,
                min_stake=5.0,
                max_stake=self.bankroll * profile.max_stake_trade_pct / 100,
            )

        stake = 0.0
        effective_kelly_cap_pct: float | None = None
        if sizing_mode == "kelly":
            market_yes = candidate.implied_prob_yes
            if not (0.0 < market_yes < 1.0):
                reasons.append(
                    f"kelly_fallback=percent reason=invalid_market_yes market_yes={market_yes:.3f}",
                )
                self._publish_paper_log_line(
                    level="warning",
                    message=f"kelly fallback to percent for {candidate.market_id}: invalid_market_yes={market_yes:.3f}",
                    market_id=candidate.market_id,
                )
                stake = _compute_percent_fallback_stake()
            else:
                default_kelly_fraction = _float_env("KELLY_FRACTION_DEFAULT", 0.50)
                hard_cap_pct = _float_env("KELLY_HARD_CAP_PCT", 15.0)
                if not (0.0 < default_kelly_fraction <= 1.0) or hard_cap_pct < 0:
                    reasons.append("kelly_fallback=percent reason=invalid_kelly_env_config")
                    self._publish_paper_log_line(
                        level="warning",
                        message=f"kelly fallback to percent for {candidate.market_id}: invalid env config",
                        market_id=candidate.market_id,
                    )
                    stake = _compute_percent_fallback_stake()
                else:
                    kelly_fraction = (
                        profile.kelly_fraction
                        if 0.0 < profile.kelly_fraction <= 1.0
                        else default_kelly_fraction
                    )
                    if profile.kelly_cap_pct < 0:
                        reasons.append("kelly_fallback=percent reason=invalid_profile_kelly_cap_pct")
                        self._publish_paper_log_line(
                            level="warning",
                            message=(
                                f"kelly fallback to percent for {candidate.market_id}: "
                                f"invalid_profile_kelly_cap_pct={profile.kelly_cap_pct:.3f}"
                            ),
                            market_id=candidate.market_id,
                        )
                        stake = _compute_percent_fallback_stake()
                    else:
                        if thesis_result.metrics.model_yes_probability >= thesis_result.metrics.market_yes_probability:
                            kelly_side = "YES"
                            token_price = market_yes
                            win_prob = predicted_yes_probability
                        else:
                            kelly_side = "NO"
                            token_price = 1.0 - market_yes
                            win_prob = 1.0 - predicted_yes_probability

                        kelly_result = self._sizer.compute_side_aware_kelly(
                            bankroll=self.bankroll,
                            side=kelly_side,
                            token_price=token_price,
                            win_prob=win_prob,
                            kelly_fraction=kelly_fraction,
                            profile_cap_pct=profile.kelly_cap_pct,
                            hard_cap_pct=hard_cap_pct,
                        )
                        effective_kelly_cap_pct = kelly_result.effective_cap_pct
                        if kelly_result.fallback_used:
                            fallback_reason = kelly_result.fallback_reason or "kelly_fallback_unknown"
                            reasons.append(f"kelly_fallback=percent reason={fallback_reason}")
                            self._publish_paper_log_line(
                                level="warning",
                                message=f"kelly fallback to percent for {candidate.market_id}: {fallback_reason}",
                                market_id=candidate.market_id,
                            )
                            stake = _compute_percent_fallback_stake()
                        else:
                            stake = kelly_result.stake
                            reasons.append(
                                (
                                    f"kelly side={kelly_result.side} token_price={kelly_result.token_price:.3f} "
                                    f"win_prob={kelly_result.win_prob:.3f} full={kelly_result.full_kelly_fraction:.3f} "
                                    f"adjusted={kelly_result.adjusted_fraction:.3f} "
                                    f"cap={kelly_result.effective_cap_pct / 100.0:.3f} "
                                    f"capped={'true' if kelly_result.capped else 'false'} stake={stake:.2f}"
                                ),
                            )
        else:
            stake = _compute_percent_fallback_stake()

        if self._martingale_engine is not None and self._martingale_repo is not None:
            session = self._martingale_repo.get_active_session()
            if session is not None:
                from src.martingale.strategies.base import AutoSelectContext

                current_step = session.get("step", 0) if isinstance(session, dict) else session.step
                auto_ctx = AutoSelectContext(
                    confidence_score=signal.confidence_score or 0.5,
                    liquidity=candidate.liquidity,
                    spread=candidate.spread,
                    current_step=current_step,
                    drawdown_pct=0.0,
                    win_streak=0,
                )
                session_dict = session if isinstance(session, dict) else session.model_dump()
                session_dict["strategy"] = session_dict.get("strategy", "CLASSIC")
                result = self._martingale_engine.apply(
                    session=session_dict,
                    base_stake=stake,
                    bankroll=self.bankroll,
                    won_last=False,
                    auto_ctx=auto_ctx,
                )
                stake = result.stake

        if sizing_mode == "kelly" and effective_kelly_cap_pct is not None:
            final_cap_stake = self.bankroll * (effective_kelly_cap_pct / 100.0)
            if stake > final_cap_stake:
                stake = final_cap_stake
                reasons.append(
                    f"kelly_post_martingale_cap applied=true cap_pct={effective_kelly_cap_pct:.2f}",
                )

        from src.config import settings as _settings
        order_max_usdc = float(getattr(_settings, "order_max_usdc", 500.0))
        if order_max_usdc > 0 and stake > order_max_usdc:
            reasons.append(f"order_max_usdc_cap stake={stake:.2f}->{order_max_usdc:.2f}")
            stake = order_max_usdc

        if stake <= 0:
            reasons.append("computed stake is zero - negative edge")
            decision = self._skip(candidate.market_id, profile, reasons)
            if thesis_result.metrics:
                decision.model_yes_probability = thesis_result.metrics.model_yes_probability
                decision.market_yes_probability = thesis_result.metrics.market_yes_probability
                decision.information_entropy_bits = thesis_result.metrics.information_entropy_bits
                decision.information_kl_bits = thesis_result.metrics.information_kl_bits
                decision.information_ev_per_share = thesis_result.metrics.information_ev_per_share
                decision.edge_score = thesis_result.metrics.edge_score
                decision.final_confidence = thesis_result.metrics.final_confidence

            self._publish_paper_signal_event(
                candidate=candidate,
                signal=signal,
                profile=profile,
                sizing_mode=sizing_mode,
                decision=decision,
                reasons=reasons,
                score=None,
                summary="computed stake is zero - negative edge",
            )
            self._publish_paper_log_line(
                level="warning",
                message=f"paper decision skipped for {candidate.market_id}: computed stake is zero - negative edge",
                market_id=candidate.market_id,
            )
            return decision

        reasons.append(f"edge_score={thesis_result.metrics.edge_score:.3f}, confidence={thesis_result.metrics.final_confidence:.3f}")
        decision = TradeDecisionEvent(
            market_id=candidate.market_id,
            action="ENTER",
            side="YES" if thesis_result.metrics.model_yes_probability >= thesis_result.metrics.market_yes_probability else "NO",
            stake_usdc=stake,
            profile=profile.name,
            sizing_mode=sizing_mode,
            reasons=reasons,
            model_yes_probability=thesis_result.metrics.model_yes_probability,
            market_yes_probability=thesis_result.metrics.market_yes_probability,
            edge_score=thesis_result.metrics.edge_score,
            final_confidence=thesis_result.metrics.final_confidence,
            information_entropy_bits=thesis_result.metrics.information_entropy_bits,
            information_kl_bits=thesis_result.metrics.information_kl_bits,
            information_ev_per_share=thesis_result.metrics.information_ev_per_share,
            information_gate_passed=True,
            information_gate_reason=thesis_result.reason,
        )
        self._publish_paper_signal_event(
            candidate=candidate,
            signal=signal,
            profile=profile,
            sizing_mode=sizing_mode,
            decision=decision,
            reasons=reasons,
            score=None,
            summary="trade entry approved",
        )
        self._publish_paper_log_line(
            level="info",
            message=f"paper decision enter for {candidate.market_id}: stake={stake:.2f} side={decision.side} confidence={decision.final_confidence:.3f}",
            market_id=candidate.market_id,
        )
        return decision

    def _skip(self, market_id: str, profile: RiskProfileConfig, reasons: list[str]) -> TradeDecisionEvent:
        return TradeDecisionEvent(
            market_id=market_id,
            action="SKIP",
            profile=profile.name,
            sizing_mode="none",
            reasons=reasons,
        )

    def _publish_paper_signal_event(
        self,
        *,
        candidate: MarketCandidateEvent,
        signal: EnrichedSignalEvent,
        profile: RiskProfileConfig,
        sizing_mode: str,
        decision: TradeDecisionEvent,
        reasons: list[str],
        score: Any | None,
        summary: str,
    ) -> None:
        if self._event_bus is None:
            return

        self._event_bus.publish(
            "PAPER_SIGNAL_EVENT",
            {
                "market_id": candidate.market_id,
                "phase": "DECIDED",
                "action": decision.action,
                "side": decision.side,
                "stake_usdc": decision.stake_usdc,
                "profile": profile.name,
                "sizing_mode": sizing_mode,
                "execution_role": decision.execution_role,
                "execution_order_type": decision.execution_order_type,
                "execution_price_mode": decision.execution_price_mode,
                "market_category": decision.market_category,
                "nash_target_maker_ratio": decision.nash_target_maker_ratio,
                "nash_observed_maker_ratio": decision.nash_observed_maker_ratio,
                "nash_observed_taker_ratio": decision.nash_observed_taker_ratio,
                "nash_observed_contrarian_ratio": decision.nash_observed_contrarian_ratio,
                "nash_contrarian": decision.nash_contrarian,
                "nash_crowd_regime": decision.nash_crowd_regime,
                "nash_reason": decision.nash_reason,
                "model_yes_probability": decision.model_yes_probability,
                "market_yes_probability": decision.market_yes_probability,
                "enrichment_status": signal.enrichment_status,
                "enrichment_source": signal.enrichment_source,
                "grok_status": signal.enrichment_status,
                "confidence_score": signal.confidence_score,
                "predicted_yes_probability": signal.predicted_yes_probability,
                "effective_yes_probability": _effective_yes_probability(signal),
                "base_predicted_yes_probability": signal.base_predicted_yes_probability,
                "agreement_ratio": signal.agreement_ratio,
                "source_quality": signal.source_quality,
                "bayesian_prior_yes_probability": signal.bayesian_prior_yes_probability,
                "bayesian_posterior_yes_probability": signal.bayesian_posterior_yes_probability,
                "bayesian_likelihood_ratio": signal.bayesian_likelihood_ratio,
                "bayesian_adjusted_likelihood_ratio": signal.bayesian_adjusted_likelihood_ratio,
                "bayesian_reliability": signal.bayesian_reliability,
                "bayesian_update_count": signal.bayesian_update_count,
                "bayesian_evidence_hash": signal.bayesian_evidence_hash,
                "bayesian_duplicate_evidence": signal.bayesian_duplicate_evidence,
                "bayesian_posterior_capped": signal.bayesian_posterior_capped,
                "bayesian_market_anchor_gap": signal.bayesian_market_anchor_gap,
                "edge_score": decision.edge_score if decision.edge_score is not None else getattr(score, "edge_score", None),
                "final_confidence": (
                    decision.final_confidence
                    if decision.final_confidence is not None
                    else getattr(score, "final_confidence", None)
                ),
                "information_entropy_bits": decision.information_entropy_bits,
                "information_kl_bits": decision.information_kl_bits,
                "information_ev_per_share": decision.information_ev_per_share,
                "information_gate_passed": decision.information_gate_passed,
                "information_gate_reason": decision.information_gate_reason,
                "passes_gate": getattr(score, "passes_gate", None),
                "reasons": list(reasons),
                "summary": summary,
                "timestamp": utc_now().isoformat(),
            },
        )

    def _publish_paper_log_line(
        self,
        *,
        level: str,
        message: str,
        market_id: str | None = None,
    ) -> None:
        if self._event_bus is None:
            return

        self._event_bus.publish(
            "PAPER_LOG_LINE",
            {
                "level": level,
                "message": message,
                "scope": "paper",
                "market_id": market_id,
                "timestamp": utc_now().isoformat(),
            },
        )
