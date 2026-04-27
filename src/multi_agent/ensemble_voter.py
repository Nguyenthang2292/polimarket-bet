from __future__ import annotations

import asyncio
import logging
import weakref
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

from src.events.schemas import TradeDecisionEvent

from ._utils import call_maybe_async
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
    GATEWAY_CIRCUIT_OPEN_THRESHOLD = 5
    GATEWAY_CIRCUIT_RESET_AFTER_SEC = 120.0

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
        self._reserved_by_market: dict[str, float] = {}
        self._market_opened_at: dict[str, datetime] = {}
        self._market_locks: weakref.WeakValueDictionary[str, asyncio.Lock] = (
            weakref.WeakValueDictionary()
        )
        self._gateway_consecutive_failures: int = 0
        self._gateway_circuit_opened_at: datetime | None = None
        event_bus.subscribe("agent_signal", self.on_signal_event)
        event_bus.subscribe("position_closed", self.on_position_closed_event)

    @property
    def active_markets(self) -> set[str]:
        return set(self._active_consensuses)

    def market_opened_at(self, market_id: str) -> datetime | None:
        key = str(market_id or "").strip()
        if not key:
            return None
        return self._market_opened_at.get(key)

    def _get_market_lock(self, market_id: str) -> asyncio.Lock:
        key = str(market_id)
        lock = self._market_locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._market_locks[key] = lock
        return lock

    @staticmethod
    def _read_event_field(event: Any, key: str, default: Any = None) -> Any:
        if isinstance(event, dict):
            return event.get(key, default)
        return getattr(event, key, default)

    def _release_market_state(self, market_id: str) -> float:
        key = str(market_id or "").strip()
        if not key:
            return 0.0
        released = max(float(self._reserved_by_market.pop(key, 0.0)), 0.0)
        self._active_consensuses.discard(key)
        self._market_opened_at.pop(key, None)
        if released > 0.0:
            self._capital_tracker.release("ensemble", released)
        return released

    async def on_position_closed_event(self, event: Any) -> None:
        market_id = str(self._read_event_field(event, "market_id", "")).strip()
        if not market_id:
            return
        profile = str(self._read_event_field(event, "profile", "")).strip().lower()
        if profile and profile not in {"ensemble", "multi_agent"}:
            return
        source = str(self._read_event_field(event, "source", "position_closed")).strip() or "position_closed"
        await self.close_market_position(market_id, source=source)

    async def close_market_position(self, market_id: str, *, source: str = "external") -> bool:
        key = str(market_id or "").strip()
        if not key:
            return False
        market_lock = self._get_market_lock(key)
        async with market_lock:
            if key not in self._active_consensuses:
                return False
            released = self._release_market_state(key)
        self._logger.info("consensus_closed market=%s source=%s released=%.4f", key, source, released)
        await self._emit_alert(
            "consensus_closed",
            "Consensus closed (position exited)",
            f"market={key} source={source} released={released:.4f}",
        )
        return True

    async def on_signal_event(self, event: SignalEvent) -> None:
        self._signal_store.upsert(event.agent_name, event.signal)
        try:
            await self._signal_repo.save_signal(event.agent_name, event.signal)
        except Exception:
            self._logger.exception("save_signal failed for market=%s", event.signal.market_id)

        market_id = event.signal.market_id
        market_lock = self._get_market_lock(market_id)
        async with market_lock:
            if market_id in self._active_consensuses:
                return
            decision = self._evaluate_consensus(market_id)
            if decision is None:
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
            covered = self._coverage_tracker.covered_agents(
                market_id,
                within_seconds=self._overlap_config.coverage_window_seconds,
            )
            self._logger.info(
                "threshold_check market=%s coverage=BLOCK coverage_count=%s required_coverage=%s",
                market_id,
                covered,
                required_coverage_agents,
            )
            return None
        self._logger.info(
            "threshold_check market=%s coverage=PASS coverage_count=%s required_coverage=%s",
            market_id,
            (
                self._coverage_tracker.covered_agents(
                    market_id,
                    within_seconds=self._overlap_config.coverage_window_seconds,
                )
                if self._coverage_tracker is not None
                else required_coverage_agents
            ),
            required_coverage_agents,
        )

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
                self._logger.info(
                    "vote_check market=%s direction=%s votes=%s threshold=%s result=BLOCK",
                    market_id,
                    direction.value,
                    len(group),
                    threshold,
                )
                continue
            self._logger.info(
                "vote_check market=%s direction=%s votes=%s threshold=%s result=PASS",
                market_id,
                direction.value,
                len(group),
                threshold,
            )

            total_weight = sum(item.signal.confidence for item in group)
            avg_confidence = total_weight / len(group)

            if self._config.min_weighted_vote > 0.0 and total_weight < self._config.min_weighted_vote:
                self._logger.info(
                    "weight_check market=%s direction=%s total_weight=%.3f required=%.3f result=BLOCK",
                    market_id,
                    direction.value,
                    total_weight,
                    self._config.min_weighted_vote,
                )
                continue
            self._logger.info(
                "weight_check market=%s direction=%s total_weight=%.3f required=%.3f result=PASS",
                market_id,
                direction.value,
                total_weight,
                self._config.min_weighted_vote,
            )

            if (
                self._config.min_avg_confidence > 0.0
                and avg_confidence < self._config.min_avg_confidence
            ):
                self._logger.info(
                    "avg_conf_check market=%s direction=%s avg_conf=%.3f required=%.3f result=BLOCK",
                    market_id,
                    direction.value,
                    avg_confidence,
                    self._config.min_avg_confidence,
                )
                continue
            self._logger.info(
                "avg_conf_check market=%s direction=%s avg_conf=%.3f required=%.3f result=PASS",
                market_id,
                direction.value,
                avg_confidence,
                self._config.min_avg_confidence,
            )

            if total_weight <= 0.0:
                continue

            weighted_size = (
                sum(item.signal.size * item.signal.confidence for item in group) / total_weight
            )
            self._logger.info(
                "consensus_check market=%s direction=%s result=PASS contributors=%s",
                market_id,
                direction.value,
                len(group),
            )
            return ConsensusDecision(
                market_id=market_id,
                direction=direction,
                contributing_agents=[item.agent_name for item in group],
                avg_confidence=avg_confidence,
                ensemble_size=weighted_size * self._config.size_multiplier,
                timestamp=datetime.now(timezone.utc),
            )
        self._logger.info(
            "consensus_check market=%s direction=NONE result=BLOCK contributors=0",
            market_id,
        )
        return None

    def _is_gateway_available(self) -> bool:
        if self._gateway_consecutive_failures < self.GATEWAY_CIRCUIT_OPEN_THRESHOLD:
            return True
        if self._gateway_circuit_opened_at is None:
            return False

        elapsed = (
            datetime.now(timezone.utc) - self._gateway_circuit_opened_at
        ).total_seconds()
        if elapsed >= self.GATEWAY_CIRCUIT_RESET_AFTER_SEC:
            self._logger.info("gateway circuit reset after cooldown")
            self._gateway_consecutive_failures = 0
            self._gateway_circuit_opened_at = None
            return True
        return False

    def _mark_gateway_success(self) -> None:
        if self._gateway_consecutive_failures > 0:
            self._logger.info("gateway failure counter reset")
        self._gateway_consecutive_failures = 0
        self._gateway_circuit_opened_at = None

    def _mark_gateway_failure(self) -> None:
        self._gateway_consecutive_failures += 1
        if (
            self._gateway_consecutive_failures >= self.GATEWAY_CIRCUIT_OPEN_THRESHOLD
            and self._gateway_circuit_opened_at is None
        ):
            self._gateway_circuit_opened_at = datetime.now(timezone.utc)
            self._logger.warning(
                "gateway circuit opened after %s failures",
                self._gateway_consecutive_failures,
            )
            self._logger.warning(
                "execution_circuit_open failures=%s",
                self._gateway_consecutive_failures,
            )

    async def _close_consensus_for_retry(
        self,
        decision: ConsensusDecision,
        *,
        log_message: str,
        alert_title: str,
    ) -> None:
        released = self._release_market_state(decision.market_id)
        self._logger.warning(log_message, decision.market_id)
        self._logger.info(
            "consensus_closed market=%s source=execution_retry released=%.4f",
            decision.market_id,
            released,
        )
        await self._emit_alert(
            "consensus_closed",
            alert_title,
            f"market={decision.market_id} released={released:.4f}",
        )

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
        self._market_opened_at[decision.market_id] = datetime.now(timezone.utc)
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
            self._logger.exception("save_consensus failed for market=%s", decision.market_id)
            await self._emit_alert(
                "consensus_closed",
                "Consensus persistence failed (continuing)",
                f"market={decision.market_id}",
            )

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
            await self._close_consensus_for_retry(
                decision,
                log_message=(
                    "execution gateway unavailable for market=%s while execution_enabled=true "
                    "- capital released for retry"
                ),
                alert_title="Execution unavailable",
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

    async def _emit_decision(self, decision: ConsensusDecision) -> None:
        callback = self._decision_listener
        if callback is None:
            return
        await call_maybe_async(callback, decision)

    async def _emit_alert(self, event_type: str, title: str, detail: str) -> None:
        callback = self._alert_callback
        if callback is None:
            return
        await call_maybe_async(callback, str(event_type), str(title), str(detail))
