from __future__ import annotations

import asyncio
import logging
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from .models import AgentRuntimeConfig, AgentSignal, AgentStatus, SignalEvent

if TYPE_CHECKING:
    from .event_bus import EventBus


class BaseAgent(ABC):
    DEGRADED_THRESHOLD = 1
    FAILED_THRESHOLD = 3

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

    @abstractmethod
    async def evaluate(self) -> AgentSignal | None:
        ...

    async def run_loop(
        self,
        event_bus: "EventBus",
        *,
        stop_event: asyncio.Event | None = None,
    ) -> None:
        while True:
            if stop_event is not None and stop_event.is_set():
                return
            try:
                signal = await self.evaluate()
                self._last_evaluated = datetime.now(timezone.utc)
                self._consecutive_errors = 0
                self._update_status(AgentStatus.HEALTHY)
                if signal is not None:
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
        return min(self.interval * (2 ** self._consecutive_errors), 300.0)

    def _update_status(self, new_status: AgentStatus) -> None:
        if self.status != new_status:
            self._logger.info("[%s] status %s -> %s", self.name, self.status.value, new_status.value)
            self.status = new_status
