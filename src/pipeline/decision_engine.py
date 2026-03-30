from __future__ import annotations

from typing import Any

import structlog

from src.db.models import RiskProfileConfig
from src.events.schemas import EnrichedSignalEvent, MarketCandidateEvent, TradeDecisionEvent, utc_now
from src.risk.gate import RiskGate
from src.risk.sizing import PositionSizer
from src.scoring.engine import ScoringEngine


logger = structlog.get_logger()


class DecisionEngine:
    def __init__(
        self,
        bankroll: float,
        open_positions: int,
        daily_loss_pct: float,
        martingale_engine=None,
        martingale_repo=None,
        event_bus: Any | None = None,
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

    def decide(
        self,
        candidate: MarketCandidateEvent,
        signal: EnrichedSignalEvent,
        profile: RiskProfileConfig,
        sizing_mode: str,
    ) -> TradeDecisionEvent:
        reasons: list[str] = []
        score = None

        if signal.grok_status != "success" or signal.agreement_ratio is None:
            reasons.append("grok signal unavailable or failed")
            decision = self._skip(candidate.market_id, profile, reasons)
            self._publish_paper_signal_event(
                candidate=candidate,
                signal=signal,
                profile=profile,
                sizing_mode=sizing_mode,
                decision=decision,
                reasons=reasons,
                score=score,
                summary="grok signal unavailable or failed",
            )
            self._publish_live_signal_event(
                candidate=candidate,
                signal=signal,
                profile=profile,
                sizing_mode=sizing_mode,
                decision=decision,
                reasons=reasons,
                summary="grok signal unavailable or failed",
            )
            self._publish_paper_log_line(
                level="warning",
                message=f"paper decision skipped for {candidate.market_id}: grok signal unavailable or failed",
                market_id=candidate.market_id,
            )
            return decision

        score = self._scorer.compute(
            market_id=candidate.market_id,
            implied_prob_market=candidate.implied_prob_yes,
            implied_prob_grok=signal.confidence_score or 0.5,
            agreement_ratio=signal.agreement_ratio,
            source_quality=signal.source_quality or 0.5,
            signal_stability=signal.agreement_ratio,
            liquidity=candidate.liquidity,
        )

        if not score.passes_gate:
            reasons.append(f"agreement_ratio={signal.agreement_ratio:.2f} < 0.60 gate")
            decision = self._skip(candidate.market_id, profile, reasons)
            self._publish_paper_signal_event(
                candidate=candidate,
                signal=signal,
                profile=profile,
                sizing_mode=sizing_mode,
                decision=decision,
                reasons=reasons,
                score=score,
                summary="agreement ratio below gate",
            )
            self._publish_live_signal_event(
                candidate=candidate,
                signal=signal,
                profile=profile,
                sizing_mode=sizing_mode,
                decision=decision,
                reasons=reasons,
                summary="agreement ratio below gate",
            )
            self._publish_paper_log_line(
                level="warning",
                message=f"paper decision skipped for {candidate.market_id}: agreement ratio below gate",
                market_id=candidate.market_id,
            )
            return decision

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
            self._publish_paper_signal_event(
                candidate=candidate,
                signal=signal,
                profile=profile,
                sizing_mode=sizing_mode,
                decision=decision,
                reasons=reasons,
                score=score,
                summary=risk_result.rejection_reason,
            )
            self._publish_live_signal_event(
                candidate=candidate,
                signal=signal,
                profile=profile,
                sizing_mode=sizing_mode,
                decision=decision,
                reasons=reasons,
                summary=risk_result.rejection_reason,
            )
            self._publish_paper_log_line(
                level="warning",
                message=f"paper decision skipped for {candidate.market_id}: {risk_result.rejection_reason}",
                market_id=candidate.market_id,
            )
            return decision

        if sizing_mode == "kelly":
            odds = 1 / candidate.implied_prob_yes if candidate.implied_prob_yes > 0 else 2.0
            stake = self._sizer.compute_kelly(
                bankroll=self.bankroll,
                win_prob=signal.confidence_score or 0.5,
                odds=odds,
                kelly_fraction=profile.kelly_fraction,
                kelly_cap_pct=profile.kelly_cap_pct,
            )
        else:
            stake = self._sizer.compute_percent(
                bankroll=self.bankroll,
                stake_pct=profile.max_stake_trade_pct,
                min_stake=5.0,
                max_stake=self.bankroll * profile.max_stake_trade_pct / 100,
            )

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

        if stake <= 0:
            reasons.append("computed stake is zero - negative edge")
            decision = self._skip(candidate.market_id, profile, reasons)
            self._publish_paper_signal_event(
                candidate=candidate,
                signal=signal,
                profile=profile,
                sizing_mode=sizing_mode,
                decision=decision,
                reasons=reasons,
                score=score,
                summary="computed stake is zero - negative edge",
            )
            self._publish_live_signal_event(
                candidate=candidate,
                signal=signal,
                profile=profile,
                sizing_mode=sizing_mode,
                decision=decision,
                reasons=reasons,
                summary="computed stake is zero - negative edge",
            )
            self._publish_paper_log_line(
                level="warning",
                message=f"paper decision skipped for {candidate.market_id}: computed stake is zero - negative edge",
                market_id=candidate.market_id,
            )
            return decision

        reasons.append(f"edge_score={score.edge_score:.3f}, confidence={score.final_confidence:.3f}")
        decision = TradeDecisionEvent(
            market_id=candidate.market_id,
            action="ENTER",
            side=score.side,
            stake_usdc=stake,
            profile=profile.name,
            sizing_mode=sizing_mode,
            reasons=reasons,
        )
        self._publish_paper_signal_event(
            candidate=candidate,
            signal=signal,
            profile=profile,
            sizing_mode=sizing_mode,
            decision=decision,
            reasons=reasons,
            score=score,
            summary="trade entry approved",
        )
        self._publish_live_signal_event(
            candidate=candidate,
            signal=signal,
            profile=profile,
            sizing_mode=sizing_mode,
            decision=decision,
            reasons=reasons,
            summary="trade entry approved",
        )
        self._publish_paper_log_line(
            level="info",
            message=f"paper decision enter for {candidate.market_id}: stake={stake:.2f} side={score.side} confidence={score.final_confidence:.3f}",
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
                "grok_status": signal.grok_status,
                "confidence_score": signal.confidence_score,
                "agreement_ratio": signal.agreement_ratio,
                "source_quality": signal.source_quality,
                "edge_score": getattr(score, "edge_score", None),
                "final_confidence": getattr(score, "final_confidence", None),
                "passes_gate": getattr(score, "passes_gate", None),
                "reasons": list(reasons),
                "summary": summary,
                "timestamp": utc_now().isoformat(),
            },
        )

    def _publish_live_signal_event(
        self,
        *,
        candidate: MarketCandidateEvent,
        signal: EnrichedSignalEvent,
        profile: RiskProfileConfig,
        sizing_mode: str,
        decision: TradeDecisionEvent,
        reasons: list[str],
        summary: str,
    ) -> None:
        if self._event_bus is None:
            return

        self._event_bus.publish(
            "LIVE_SIGNAL_EVENT",
            {
                "market_id": candidate.market_id,
                "phase": "DECIDED",
                "action": decision.action,
                "side": decision.side,
                "stake_usdc": decision.stake_usdc,
                "profile": profile.name,
                "sizing_mode": sizing_mode,
                "grok_status": signal.grok_status,
                "grok_model": signal.grok_model,
                "confidence_score": signal.confidence_score,
                "agreement_ratio": signal.agreement_ratio,
                "source_quality": signal.source_quality,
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
