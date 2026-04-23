from __future__ import annotations

import asyncio
import logging
import random
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Callable

from ._utils import call_maybe_async
from .models import AgentRuntimeConfig, AgentSignal, AgentStatus, SignalEvent

if TYPE_CHECKING:
    from .coverage_tracker import CoverageTracker
    from .event_bus import EventBus


class BaseAgent(ABC):
    DEGRADED_THRESHOLD = 1
    FAILED_THRESHOLD = 3
    MAX_SIGNALS_PER_CYCLE = 10

    def __init__(
        self,
        name: str,
        interval: float,
        config: AgentRuntimeConfig | None = None,
    ) -> None:
        self.name = name
        self.interval = max(float(interval), 0.01)
        self.config = config
        self.status: AgentStatus = AgentStatus.HEALTHY
        self._consecutive_errors: int = 0
        self._last_evaluated: datetime | None = None
        self._logger = logging.getLogger(f"multi_agent.{name}")
        self._status_change_hook: Callable[[str, AgentStatus, AgentStatus], Any] | None = None
        self._background_tasks: set[asyncio.Task[Any]] = set()
        self._signals_this_cycle: int = 0

    @abstractmethod
    async def evaluate(self) -> AgentSignal | None:
        ...

    async def evaluate_market(
        self,
        market_id: str,
        *,
        context: dict[str, Any],
    ) -> AgentSignal | None:
        """Override to participate in overlap coordination."""
        _ = (market_id, context)
        return None

    async def run_loop(
        self,
        event_bus: "EventBus",
        *,
        stop_event: asyncio.Event | None = None,
        focus_context_provider: Callable[[str], dict[str, Any]] | None = None,
        coverage_tracker: "CoverageTracker | None" = None,
        fallback_allow_uncoordinated: bool = True,
    ) -> None:
        while True:
            self._signals_this_cycle = 0
            if stop_event is not None and stop_event.is_set():
                return
            try:
                focus_context = (
                    focus_context_provider(self.name) if focus_context_provider is not None else {}
                )
                overlap_active = "focus_set" in focus_context
                focus_markets = tuple(
                    market_id
                    for market_id in focus_context.get("focus_markets", ())
                    if str(market_id).strip()
                )
                supports_focus_markets = type(self).evaluate_market is not BaseAgent.evaluate_market
                active_focus_markets = focus_markets if supports_focus_markets else ()

                for market_id in active_focus_markets:
                    try:
                        focus_signal = await self.evaluate_market(
                            str(market_id),
                            context=focus_context,
                        )
                        if coverage_tracker is not None:
                            coverage_tracker.record(
                                self.name,
                                str(market_id),
                                "SIGNAL" if focus_signal is not None else "SKIP",
                            )
                        if focus_signal is not None:
                            if self._signals_this_cycle >= self.MAX_SIGNALS_PER_CYCLE:
                                self._logger.warning(
                                    "[%s] cycle signal limit reached (%s), dropping focus signal",
                                    self.name,
                                    self.MAX_SIGNALS_PER_CYCLE,
                                )
                                continue
                            self._signals_this_cycle += 1
                            await event_bus.publish(SignalEvent(agent_name=self.name, signal=focus_signal))
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        if coverage_tracker is not None:
                            coverage_tracker.record(self.name, str(market_id), "ERROR")
                        self._logger.exception(
                            "[%s] evaluate_market() error market=%s",
                            self.name,
                            market_id,
                        )

                signal = None
                if fallback_allow_uncoordinated or not overlap_active:
                    signal = await self.evaluate()
                self._last_evaluated = datetime.now(timezone.utc)
                self._consecutive_errors = 0
                self._update_status(AgentStatus.HEALTHY)
                if signal is not None:
                    if self._signals_this_cycle >= self.MAX_SIGNALS_PER_CYCLE:
                        self._logger.warning(
                            "[%s] cycle signal limit reached (%s), dropping signal",
                            self.name,
                            self.MAX_SIGNALS_PER_CYCLE,
                        )
                    else:
                        self._signals_this_cycle += 1
                        await event_bus.publish(SignalEvent(agent_name=self.name, signal=signal))
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self._consecutive_errors += 1
                self._logger.exception(
                    "[%s] evaluate() error #%s: %s",
                    self.name,
                    self._consecutive_errors,
                    exc,
                )
                if self._consecutive_errors >= self.FAILED_THRESHOLD:
                    self._update_status(AgentStatus.FAILED)
                elif self._consecutive_errors >= self.DEGRADED_THRESHOLD:
                    self._update_status(AgentStatus.DEGRADED)
            await asyncio.sleep(self._compute_backoff())

    def _compute_backoff(self) -> float:
        if self._consecutive_errors == 0:
            return self.interval
        base = min(self.interval * (2 ** self._consecutive_errors), 300.0)
        jitter = random.uniform(0.0, min(base * 0.2, 30.0))
        return base + jitter

    def set_status_change_hook(
        self,
        hook: Callable[[str, AgentStatus, AgentStatus], Any] | None,
    ) -> None:
        self._status_change_hook = hook

    def _update_status(self, new_status: AgentStatus) -> None:
        if self.status != new_status:
            old_status = self.status
            self._logger.info("[%s] status %s -> %s", self.name, self.status.value, new_status.value)
            self.status = new_status
            hook = self._status_change_hook
            if hook is None:
                return
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                return

            task = loop.create_task(call_maybe_async(hook, self.name, old_status, new_status))
            self._background_tasks.add(task)
            task.add_done_callback(self._background_tasks.discard)

            def _log_task_error(completed: asyncio.Task[Any]) -> None:
                if completed.cancelled():
                    return
                exc = completed.exception()
                if exc is not None:
                    self._logger.debug("status_change_hook_failed: %s", exc)

            task.add_done_callback(_log_task_error)
