from __future__ import annotations

import logging
import inspect
from datetime import datetime, timezone
from typing import Awaitable, Callable

from src.events.schemas import TradeDecisionEvent

from .capital_tracker import CapitalLimitExceeded, CapitalTracker
from .coverage_tracker import CoverageTracker
from .execution_gateway import ExecutionGateway
from .event_bus import EventBus
from .health_monitor import HealthMonitor
from .models import ConsensusDecision, EnsembleConfig, OverlapConfig, SignalDirection, SignalEvent
from .signal_history_repo import SignalHistoryRepository
from .signal_store import SignalStore


def _to_trade_decision(decision: ConsensusDecision) -> TradeDecisionEvent:
    return TradeDecisionEvent(
        market_id=decision.market_id,
        action="ENTER",
        side=decision.direction.value,
        stake_usdc=decision.ensemble_size,
        profile="ensemble",
        sizing_mode="fixed_ensemble",
        reasons=[f"agent:{name}" for name in decision.contributing_agents],
    )


class EnsembleVoter:
    def __init__(
        self,
        *,
        event_bus: EventBus,
        capital_tracker: CapitalTracker,
        health_monitor: HealthMonitor,
        signal_store: SignalStore,
        signal_repo: SignalHistoryRepository,
        config: EnsembleConfig,
        coverage_tracker: CoverageTracker | None = None,
        overlap_config: OverlapConfig | None = None,
        execution_gateway: ExecutionGateway | None = None,
        decision_listener: Callable[[ConsensusDecision], Awaitable[None] | None] | None = None,
        alert_callback: Callable[[str, str, str], Awaitable[None] | None] | None = None,
    ) -> None:
        self._event_bus = event_bus
        self._capital_tracker = capital_tracker
        self._health_monitor = health_monitor
        self._signal_store = signal_store
        self._signal_repo = signal_repo
        self._config = config
        self._coverage_tracker = coverage_tracker
        self._overlap_config = overlap_config or OverlapConfig()
        self._execution_gateway = execution_gateway
        self._decision_listener = decision_listener
        self._alert_callback = alert_callback
        self._logger = logging.getLogger("multi_agent.ensemble_voter")
        self._active_consensuses: set[str] = set()
        event_bus.subscribe("agent_signal", self.on_signal_event)

    @property
    def active_markets(self) -> set[str]:
        return set(self._active_consensuses)

    async def on_signal_event(self, event: SignalEvent) -> None:
        self._signal_store.upsert(event.agent_name, event.signal)
        try:
            await self._signal_repo.save_signal(event.agent_name, event.signal)
        except Exception:
            self._logger.exception("save_signal failed for market=%s", event.signal.market_id)

        market_id = event.signal.market_id
        decision = self._evaluate_consensus(market_id)
        if decision is None:
            return
        if market_id in self._active_consensuses:
            return
        await self._execute_consensus(decision)

    def _evaluate_consensus(self, market_id: str) -> ConsensusDecision | None:
        required_coverage_agents = (
            self._overlap_config.min_coverage_agents
            if self._overlap_config.min_coverage_agents > 0
            else self._health_monitor.healthy_count
        )
        if (
            self._overlap_config.enabled
            and self._overlap_config.require_overlap_for_consensus
            and self._coverage_tracker is not None
            and self._coverage_tracker.covered_agents(
                market_id,
                within_seconds=self._overlap_config.coverage_window_seconds,
            )
            < required_coverage_agents
        ):
            self._logger.info("consensus blocked_by_overlap market=%s", market_id)
            return None

        healthy_count = self._health_monitor.healthy_count
        threshold = max(self._config.min_consensus, int(healthy_count * 0.5))
        valid = self._signal_store.get_valid_signals(market_id)
        yes_group = [item for item in valid if item.signal.direction == SignalDirection.YES]
        no_group = [item for item in valid if item.signal.direction == SignalDirection.NO]

        for direction, group in (
            (SignalDirection.YES, yes_group),
            (SignalDirection.NO, no_group),
        ):
            if len(group) < threshold:
                continue
            avg_size = sum(item.signal.size for item in group) / len(group)
            avg_confidence = sum(item.signal.confidence for item in group) / len(group)
            return ConsensusDecision(
                market_id=market_id,
                direction=direction,
                contributing_agents=[item.agent_name for item in group],
                avg_confidence=avg_confidence,
                ensemble_size=avg_size * self._config.size_multiplier,
                timestamp=datetime.now(timezone.utc),
            )
        return None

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
            self._active_consensuses.discard(decision.market_id)
            self._capital_tracker.release("ensemble", decision.ensemble_size)
            self._logger.exception("save_consensus failed for market=%s", decision.market_id)
            await self._emit_alert(
                "consensus_closed",
                "Consensus persistence failed",
                f"market={decision.market_id}",
            )
            return
        await self._emit_decision(decision)
        await self._emit_alert(
            "consensus_reached",
            "Consensus reached",
            (
                f"market={decision.market_id} direction={decision.direction.value} "
                f"size={decision.ensemble_size:.4f}"
            ),
        )

        if not self._config.execution_enabled:
            self._logger.info("execution disabled for market=%s (dry-run)", decision.market_id)
            return
        if self._execution_gateway is None:
            self._logger.warning(
                "execution gateway unavailable for market=%s while execution_enabled=true",
                decision.market_id,
            )
            return

        trade_decision = _to_trade_decision(decision)
        try:
            result = await self._execution_gateway.execute(trade_decision)
        except Exception:
            self._active_consensuses.discard(decision.market_id)
            self._capital_tracker.release("ensemble", decision.ensemble_size)
            self._logger.exception("execution gateway failed for market=%s", decision.market_id)
            await self._emit_alert(
                "consensus_closed",
                "Consensus execution exception",
                f"market={decision.market_id}",
            )
            return

        if result.success:
            self._logger.info(
                "execution success market=%s order_id=%s fill_price=%.4f fill_size=%.4f",
                decision.market_id,
                result.order_id,
                result.fill_price or 0.0,
                result.fill_size or 0.0,
            )
            return

        self._active_consensuses.discard(decision.market_id)
        self._capital_tracker.release("ensemble", decision.ensemble_size)
        self._logger.warning(
            "execution failed market=%s error=%s",
            decision.market_id,
            result.error_message,
        )
        await self._emit_alert(
            "consensus_closed",
            "Consensus execution failed",
            f"market={decision.market_id} error={result.error_message}",
        )

    async def _emit_decision(self, decision: ConsensusDecision) -> None:
        callback = self._decision_listener
        if callback is None:
            return
        result = callback(decision)
        if inspect.isawaitable(result):
            await result

    async def _emit_alert(self, event_type: str, title: str, detail: str) -> None:
        callback = self._alert_callback
        if callback is None:
            return
        result = callback(str(event_type), str(title), str(detail))
        if inspect.isawaitable(result):
            await result
