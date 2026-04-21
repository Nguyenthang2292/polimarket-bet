from __future__ import annotations

import logging
from datetime import datetime, timezone

from .capital_tracker import CapitalLimitExceeded, CapitalTracker
from .event_bus import EventBus
from .health_monitor import HealthMonitor
from .models import ConsensusDecision, EnsembleConfig, SignalDirection, SignalEvent
from .signal_history_repo import SignalHistoryRepository
from .signal_store import SignalStore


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
    ) -> None:
        self._event_bus = event_bus
        self._capital_tracker = capital_tracker
        self._health_monitor = health_monitor
        self._signal_store = signal_store
        self._signal_repo = signal_repo
        self._config = config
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
            return
        try:
            self._capital_tracker.reserve("ensemble", decision.ensemble_size)
        except CapitalLimitExceeded:
            self._logger.warning("ensemble reserve failed for market=%s", decision.market_id)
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
        # TODO: execution gateway wiring in Task 11+
