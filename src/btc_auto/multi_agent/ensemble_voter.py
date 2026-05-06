from __future__ import annotations

from src.multi_agent.capital_tracker import CapitalLimitExceeded
from src.multi_agent.ensemble_voter import EnsembleVoter as _EnsembleVoter
from src.multi_agent.ensemble_voter import _to_trade_decision
from src.multi_agent.models import ConsensusDecision


class EnsembleVoter(_EnsembleVoter):
    """btc_auto compatibility EnsembleVoter preserving legacy rollback semantics."""

    async def _execute_consensus(self, decision: ConsensusDecision) -> None:
        if not self._capital_tracker.can_deploy("ensemble", decision.ensemble_size):
            self._logger.warning("ensemble capital limit reached for market=%s", decision.market_id)
            await self._emit_alert(
                "ensemble_capital_limit",
                "Ensemble capital limit reached",
                f"market={decision.market_id} size={decision.ensemble_size:.4f}",
            )
            return
        try:
            self._capital_tracker.reserve("ensemble", decision.ensemble_size)
        except CapitalLimitExceeded:
            self._logger.warning("ensemble reserve failed for market=%s", decision.market_id)
            await self._emit_alert(
                "capital_limit_hit",
                "Ensemble reserve rejected",
                f"market={decision.market_id} size={decision.ensemble_size:.4f}",
            )
            return

        self._active_consensuses.add(decision.market_id)
        self._reserved_by_market[decision.market_id] = max(float(decision.ensemble_size), 0.0)
        self._market_opened_at[decision.market_id] = decision.timestamp
        self._logger.info(
            "consensus_opened market=%s direction=%s size=%.4f avg_conf=%.4f",
            decision.market_id,
            decision.direction.value,
            decision.ensemble_size,
            decision.avg_confidence,
        )
        try:
            self._logger.info(
                "CONSENSUS %s on %s size=%.4f avg_conf=%.4f contributors=%s",
                decision.direction.value,
                decision.market_id,
                decision.ensemble_size,
                decision.avg_confidence,
                len(decision.contributing_agents),
            )
            await self._signal_repo.save_consensus(decision)
        except Exception:
            released = self._release_market_state(decision.market_id)
            self._logger.exception("save_consensus failed for market=%s", decision.market_id)
            self._logger.info(
                "consensus_closed market=%s source=persist_fail released=%.4f",
                decision.market_id,
                released,
            )
            await self._emit_alert(
                "consensus_closed",
                "Consensus persistence failed",
                f"market={decision.market_id} released={released:.4f}",
            )
            return

        try:
            await self._emit_decision(decision)
            await self._emit_alert(
                "consensus_reached",
                "Consensus reached",
                (
                    f"market={decision.market_id} direction={decision.direction.value} "
                    f"size={decision.ensemble_size:.4f}"
                ),
            )
        except Exception:
            self._logger.exception("post_consensus_emit failed for market=%s", decision.market_id)

        if not self._config.execution_enabled:
            self._logger.info(
                "execution_dry_run market=%s side=%s stake=%.4f",
                decision.market_id,
                decision.direction.value,
                decision.ensemble_size,
            )
            return
        if self._execution_gateway is None:
            self._logger.warning(
                "execution gateway unavailable for market=%s while execution_enabled=true; keeping reservation as dry-run",
                decision.market_id,
            )
            return
        if not self._is_gateway_available():
            await self._close_consensus_for_retry(
                decision,
                log_message=(
                    "execution skipped by gateway circuit breaker for market=%s - "
                    "capital released for retry"
                ),
                alert_title="Execution skipped (circuit open)",
            )
            return

        trade_decision = _to_trade_decision(decision)
        self._logger.info(
            "execution_attempt market=%s side=%s stake=%.4f mode=live",
            decision.market_id,
            decision.direction.value,
            decision.ensemble_size,
        )
        try:
            result = await self._execution_gateway.execute(trade_decision)
        except Exception:
            self._mark_gateway_failure()
            released = self._release_market_state(decision.market_id)
            self._logger.exception("execution gateway failed for market=%s", decision.market_id)
            self._logger.warning(
                "execution_failed market=%s error=exception released=%.4f",
                decision.market_id,
                released,
            )
            await self._emit_alert(
                "consensus_closed",
                "Consensus execution exception",
                f"market={decision.market_id} released={released:.4f}",
            )
            return

        if result.success:
            self._mark_gateway_success()
            self._logger.info(
                "execution_success market=%s order_id=%s fill_price=%.4f fill_size=%.4f",
                decision.market_id,
                result.order_id,
                result.fill_price or 0.0,
                result.fill_size or 0.0,
            )
            return

        self._mark_gateway_failure()
        released = self._release_market_state(decision.market_id)
        self._logger.warning(
            "execution_failed market=%s error=%s",
            decision.market_id,
            result.error_message,
        )
        await self._emit_alert(
            "consensus_closed",
            "Consensus execution failed",
            (
                f"market={decision.market_id} error={result.error_message} "
                f"released={released:.4f}"
            ),
        )


__all__ = ["EnsembleVoter"]
