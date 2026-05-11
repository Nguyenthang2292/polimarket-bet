from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

_LOGGER = logging.getLogger(__name__)

DRAWDOWN_TRIGGER_PCT = 15.0
CONSECUTIVE_LOSS_TRIGGER = 5


class EventMonitor:
    def __init__(
        self,
        data_collector: Any,
        on_emergency: Callable[[Any, Any], Awaitable[None]],
        poll_interval_sec: int = 60,
        drawdown_trigger_pct: float = DRAWDOWN_TRIGGER_PCT,
        consecutive_loss_trigger: int = CONSECUTIVE_LOSS_TRIGGER,
        throttle_sec: int = 300,
    ) -> None:
        self._collector = data_collector
        self._on_emergency = on_emergency
        self._poll = poll_interval_sec
        self._drawdown_trigger_pct = drawdown_trigger_pct
        self._consecutive_loss_trigger = consecutive_loss_trigger
        self._throttle_sec = throttle_sec
        self._last_triggered = 0.0

    async def run(self) -> None:
        while True:
            await asyncio.sleep(self._poll)
            try:
                perf, ctx = await self._collector.collect()
                if self._should_trigger(perf):
                    now = time.monotonic()
                    if now - self._last_triggered > self._throttle_sec:
                        self._last_triggered = now
                        _LOGGER.warning(
                            "event_monitor.emergency_triggered drawdown=%.1f%% losses=%d",
                            perf.ensemble_drawdown_pct,
                            perf.consecutive_losses,
                        )
                        await self._on_emergency(perf, ctx)
            except Exception:
                _LOGGER.exception("event_monitor.poll_failed")

    def _should_trigger(self, perf: Any) -> bool:
        return (
            float(perf.ensemble_drawdown_pct) > self._drawdown_trigger_pct
            or int(perf.consecutive_losses) >= self._consecutive_loss_trigger
        )
