from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from src.btc_auto import BTCAutoConfig, SignalResult

from .models import ArbOpportunity, DCAOpportunity, Opportunity, StrategyOpportunity, SymbolSignalSnapshot, TradeOpportunity

_LOGGER = logging.getLogger(__name__)


class CandidatePolicyMixin:
    _config: BTCAutoConfig
    last_symbol_signals: list[SymbolSignalSnapshot]

    def _record_symbol_signal(self, symbol: str, signal: SignalResult) -> None:
        self.last_symbol_signals.append(
            {
                "symbol": symbol,
                "direction": str(signal.direction),
                "score": int(signal.score),
                "breakdown": signal.breakdown,
            }
        )

    @staticmethod
    def _resolve_probability(breakdown: dict[str, Any]) -> float | None:
        for key in ("posterior_probability", "primary_probability", "ml_probability", "bm_probability"):
            value = breakdown.get(key)
            if value is None:
                continue
            try:
                return float(value)
            except (TypeError, ValueError):
                continue
        return None

    @staticmethod
    def _primary_skip_allows_fallback(skip_reason: str) -> bool:
        return skip_reason in {
            "missing_strike",
            "insufficient_observations",
            "invalid_price",
        }

    def _apply_market_signal_policy(
        self,
        signal: SignalResult,
        external: Any,
    ) -> bool:
        cfg = self._config.market_signal_layer
        if external is None or not cfg.enabled or cfg.mode == "shadow":
            return False

        fusion = getattr(external, "fusion", None)
        if fusion is None:
            return False

        ext_direction = fusion.direction
        ext_score = float(fusion.score)
        ext_confidence = float(fusion.confidence)
        ext_actionable = bool(fusion.actionable)

        signal.breakdown["external_block_reason"] = ""

        if cfg.mode == "confirm":
            if cfg.block_on_strong_opposition and ext_actionable and signal.direction != "NEUTRAL":
                if ext_direction != signal.direction and ext_direction != "NEUTRAL":
                    signal.breakdown["external_block_reason"] = "strong_opposition"
                    _LOGGER.info(
                        "[BTCA][EXTERNAL] symbol=%s BLOCK external_dir=%s signal_dir=%s score=%.1f",
                        signal.breakdown.get("symbol", ""),
                        ext_direction,
                        signal.direction,
                        ext_score,
                    )
                    return True

        if cfg.mode == "fusion":
            if signal.direction == "NEUTRAL":
                if cfg.allow_neutral_to_signal and ext_actionable:
                    signal.direction = ext_direction
                    signal.score = max(signal.score, int(ext_score))
                    signal.breakdown["external_block_reason"] = "fusion_set_direction"
                    return False
                return False

            if cfg.block_on_strong_opposition and ext_actionable:
                if ext_direction != signal.direction and ext_direction != "NEUTRAL":
                    signal.breakdown["external_block_reason"] = "strong_opposition"
                    _LOGGER.info(
                        "[BTCA][EXTERNAL] symbol=%s BLOCK external_dir=%s signal_dir=%s score=%.1f",
                        signal.breakdown.get("symbol", ""),
                        ext_direction,
                        signal.direction,
                        ext_score,
                    )
                    return True

        return False

    def _apply_external_score_boost(
        self,
        signal: SignalResult,
        external: Any,
    ) -> None:
        cfg = self._config.market_signal_layer
        if external is None or not cfg.enabled or cfg.mode not in {"confirm", "fusion"}:
            return
        fusion = getattr(external, "fusion", None)
        if fusion is None:
            return
        if not fusion.actionable:
            return
        if fusion.direction != signal.direction or fusion.direction == "NEUTRAL":
            return
        ext_score = float(fusion.score)
        boost = min(10.0, max(0.0, (ext_score - cfg.min_fusion_score) * 0.25))
        old_score = signal.score
        signal.score = min(100, int(round(signal.score + boost)))
        signal.breakdown["external_score_boost"] = signal.score - old_score

    def _rank_all(
        self,
        arb: list[ArbOpportunity],
        dca: list[DCAOpportunity],
        strategy_opps: list[StrategyOpportunity],
        momentum: list[TradeOpportunity],
    ) -> Opportunity | None:
        if arb:
            return max(arb, key=lambda item: item.expected_profit_usdc)
        if dca:
            return min(dca, key=lambda item: (item.existing_entries, item.current_price))
        if strategy_opps:
            strategy_opps.sort(key=lambda item: (item.decision.priority, -item.decision.score))
            return strategy_opps[0]
        if momentum:
            momentum.sort(key=self._ranking_key)
            return momentum[0]
        return None

    @staticmethod
    def _ranking_key(opportunity: TradeOpportunity) -> tuple[int, int, datetime, float, str]:
        return (
            -int(opportunity.score),
            -int(opportunity.priority_boost),
            opportunity.market.closes_at,
            -float(opportunity.market.liquidity),
            str(opportunity.symbol),
        )
