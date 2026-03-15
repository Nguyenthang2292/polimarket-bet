from __future__ import annotations

import structlog

from src.db.models import RiskProfileConfig
from src.events.schemas import EnrichedSignalEvent, MarketCandidateEvent, TradeDecisionEvent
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
    ) -> None:
        self.bankroll = bankroll
        self.open_positions = open_positions
        self.daily_loss_pct = daily_loss_pct
        self._scorer = ScoringEngine()
        self._gate = RiskGate()
        self._sizer = PositionSizer()
        self._martingale_engine = martingale_engine
        self._martingale_repo = martingale_repo

    def decide(
        self,
        candidate: MarketCandidateEvent,
        signal: EnrichedSignalEvent,
        profile: RiskProfileConfig,
        sizing_mode: str,
    ) -> TradeDecisionEvent:
        reasons: list[str] = []

        if signal.grok_status != "success" or signal.agreement_ratio is None:
            reasons.append("grok signal unavailable or failed")
            return self._skip(candidate.market_id, profile, reasons)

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
            return self._skip(candidate.market_id, profile, reasons)

        risk_result = self._gate.evaluate(
            profile=profile,
            current_open_positions=self.open_positions,
            daily_loss_pct=self.daily_loss_pct,
            spread=candidate.spread,
            liquidity=candidate.liquidity,
        )
        if not risk_result.approved:
            reasons.append(risk_result.rejection_reason)
            return self._skip(candidate.market_id, profile, reasons)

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
            return self._skip(candidate.market_id, profile, reasons)

        reasons.append(f"edge_score={score.edge_score:.3f}, confidence={score.final_confidence:.3f}")
        return TradeDecisionEvent(
            market_id=candidate.market_id,
            action="ENTER",
            side=score.side,
            stake_usdc=stake,
            profile=profile.name,
            sizing_mode=sizing_mode,
            reasons=reasons,
        )

    def _skip(self, market_id: str, profile: RiskProfileConfig, reasons: list[str]) -> TradeDecisionEvent:
        return TradeDecisionEvent(
            market_id=market_id,
            action="SKIP",
            profile=profile.name,
            sizing_mode="none",
            reasons=reasons,
        )
