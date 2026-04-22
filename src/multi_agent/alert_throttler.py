from __future__ import annotations

import asyncio
import inspect
import logging
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Callable

LOGGER = logging.getLogger(__name__)


class AlertSeverity(str, Enum):
    CRITICAL = "CRITICAL"
    WARNING = "WARNING"
    INFO = "INFO"


@dataclass(slots=True)
class Alert:
    event_type: str
    severity: AlertSeverity
    title: str
    detail: str
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    dedupe_key: str = ""


EVENT_SEVERITY: dict[str, AlertSeverity] = {
    "agent_failed": AlertSeverity.CRITICAL,
    "capital_limit_hit": AlertSeverity.CRITICAL,
    "consensus_reached": AlertSeverity.CRITICAL,
    "consensus_closed": AlertSeverity.CRITICAL,
    "gemini_total_failure": AlertSeverity.CRITICAL,
    "ensemble_capital_limit": AlertSeverity.CRITICAL,
    "agent_degraded": AlertSeverity.WARNING,
    "gemini_fallback": AlertSeverity.WARNING,
    "agent_recovered": AlertSeverity.INFO,
    "threshold_changed": AlertSeverity.INFO,
}


class AlertThrottler:
    WARNING_WINDOW_SEC = 60
    CRITICAL_COOLDOWN_SEC = 300
    DAILY_SUMMARY_HOUR_UTC = 0
    DAILY_SUMMARY_MINUTE_UTC = 0

    def __init__(
        self,
        notifier: Any,
        *,
        now_provider: Callable[[], datetime] | None = None,
    ) -> None:
        self._notifier = notifier
        self._now = now_provider or (lambda: datetime.now(timezone.utc))
        self._warning_buffer: list[Alert] = []
        self._info_buffer: list[Alert] = []
        self._last_critical: dict[str, datetime] = {}
        self._last_daily_flush_date: str = ""

    async def submit(self, alert: Alert) -> None:
        if alert.severity == AlertSeverity.CRITICAL:
            await self._handle_critical(alert)
            return
        if alert.severity == AlertSeverity.WARNING:
            self._warning_buffer.append(alert)
            return
        self._info_buffer.append(alert)

    async def submit_event(
        self,
        *,
        event_type: str,
        title: str,
        detail: str,
        dedupe_key: str = "",
    ) -> None:
        severity = EVENT_SEVERITY.get(str(event_type).strip(), AlertSeverity.INFO)
        await self.submit(
            Alert(
                event_type=str(event_type).strip(),
                severity=severity,
                title=str(title).strip(),
                detail=str(detail).strip(),
                dedupe_key=str(dedupe_key).strip(),
            )
        )

    async def run_flusher(self, stop_event: asyncio.Event) -> None:
        interval = max(int(self.WARNING_WINDOW_SEC), 1)
        while not stop_event.is_set():
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=float(interval))
            except asyncio.TimeoutError:
                pass
            await self._flush_warnings()
            if self._is_daily_summary_time():
                await self._flush_daily()

    async def _handle_critical(self, alert: Alert) -> None:
        key = alert.dedupe_key or alert.event_type
        now = self._now()
        last = self._last_critical.get(key)
        if last is not None and (now - last).total_seconds() < self.CRITICAL_COOLDOWN_SEC:
            return
        self._last_critical[key] = now
        await self._send(self._format_critical(alert), level="error")

    async def _flush_warnings(self) -> None:
        if not self._warning_buffer:
            return
        bucket = list(self._warning_buffer)
        self._warning_buffer.clear()
        grouped: dict[str, list[Alert]] = defaultdict(list)
        for alert in bucket:
            grouped[alert.event_type].append(alert)

        lines = ["⚠️ *Warning Aggregation* (last 60s)", ""]
        for event_type, alerts in sorted(grouped.items()):
            lines.append(f"*{event_type}*: {len(alerts)}")
            for item in alerts[:3]:
                lines.append(f"- {item.title}: {item.detail}")
            if len(alerts) > 3:
                lines.append(f"- ... {len(alerts) - 3} more")
            lines.append("")
        await self._send("\n".join(lines).strip(), level="warning")

    async def _flush_daily(self) -> None:
        if not self._info_buffer:
            return
        today = self._now().strftime("%Y-%m-%d")
        if self._last_daily_flush_date == today:
            return

        bucket = list(self._info_buffer)
        self._info_buffer.clear()
        grouped: dict[str, int] = defaultdict(int)
        for alert in bucket:
            grouped[alert.event_type] += 1

        lines = [f"📊 *Daily Summary* {today}", ""]
        for event_type, count in sorted(grouped.items()):
            lines.append(f"- {event_type}: {count}")
        await self._send("\n".join(lines), level="info")
        self._last_daily_flush_date = today

    def _is_daily_summary_time(self) -> bool:
        now = self._now()
        return (
            now.hour == self.DAILY_SUMMARY_HOUR_UTC
            and now.minute == self.DAILY_SUMMARY_MINUTE_UTC
        )

    async def _send(self, text: str, *, level: str) -> None:
        try:
            result = self._notifier.send_async(str(text), level=level)
            if inspect.isawaitable(result):
                await result
        except Exception:
            LOGGER.warning("alert_throttler_send_failed", exc_info=True)

    @staticmethod
    def _format_critical(alert: Alert) -> str:
        return f"🚨 *{alert.title}*\n{alert.detail}"
