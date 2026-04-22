from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from src.multi_agent.alert_throttler import Alert, AlertSeverity, AlertThrottler


class _StubNotifier:
    def __init__(self) -> None:
        self.messages: list[tuple[str, str]] = []

    def send_async(self, text: str, *, level: str = "info") -> bool:
        self.messages.append((str(text), str(level)))
        return True


class _Clock:
    def __init__(self, now: datetime) -> None:
        self._now = now

    def now(self) -> datetime:
        return self._now

    def advance(self, seconds: float) -> None:
        self._now = self._now + timedelta(seconds=seconds)


@pytest.mark.asyncio
async def test_critical_sent_immediately() -> None:
    notifier = _StubNotifier()
    clock = _Clock(datetime(2026, 4, 22, 10, 0, tzinfo=timezone.utc))
    throttler = AlertThrottler(notifier, now_provider=clock.now)

    await throttler.submit(
        Alert(
            event_type="agent_failed",
            severity=AlertSeverity.CRITICAL,
            title="Agent failed",
            detail="sniper failed",
        )
    )

    assert notifier.messages
    assert notifier.messages[0][1] == "error"


@pytest.mark.asyncio
async def test_critical_dedup_by_key_within_cooldown() -> None:
    notifier = _StubNotifier()
    clock = _Clock(datetime(2026, 4, 22, 10, 0, tzinfo=timezone.utc))
    throttler = AlertThrottler(notifier, now_provider=clock.now)

    alert = Alert(
        event_type="agent_failed",
        severity=AlertSeverity.CRITICAL,
        title="Agent failed",
        detail="sniper failed",
        dedupe_key="sniper",
    )
    await throttler.submit(alert)
    await throttler.submit(alert)
    assert len(notifier.messages) == 1

    clock.advance(301)
    await throttler.submit(alert)
    assert len(notifier.messages) == 2


@pytest.mark.asyncio
async def test_warning_aggregated_in_window() -> None:
    notifier = _StubNotifier()
    clock = _Clock(datetime(2026, 4, 22, 10, 0, tzinfo=timezone.utc))
    throttler = AlertThrottler(notifier, now_provider=clock.now)

    await throttler.submit(
        Alert(
            event_type="agent_degraded",
            severity=AlertSeverity.WARNING,
            title="Agent degraded",
            detail="sniper degraded",
        )
    )
    await throttler.submit(
        Alert(
            event_type="agent_degraded",
            severity=AlertSeverity.WARNING,
            title="Agent degraded",
            detail="copycat degraded",
        )
    )
    await throttler._flush_warnings()

    assert len(notifier.messages) == 1
    assert "Warning Aggregation" in notifier.messages[0][0]


@pytest.mark.asyncio
async def test_info_only_sent_in_daily_summary() -> None:
    notifier = _StubNotifier()
    clock = _Clock(datetime(2026, 4, 22, 0, 0, tzinfo=timezone.utc))
    throttler = AlertThrottler(notifier, now_provider=clock.now)

    await throttler.submit(
        Alert(
            event_type="agent_recovered",
            severity=AlertSeverity.INFO,
            title="Recovered",
            detail="sniper healthy",
        )
    )
    assert not notifier.messages
    await throttler._flush_daily()
    assert len(notifier.messages) == 1
    assert "Daily Summary" in notifier.messages[0][0]


@pytest.mark.asyncio
async def test_flusher_stops_when_stop_event_set() -> None:
    notifier = _StubNotifier()
    clock = _Clock(datetime(2026, 4, 22, 10, 0, tzinfo=timezone.utc))
    throttler = AlertThrottler(notifier, now_provider=clock.now)
    throttler.WARNING_WINDOW_SEC = 1
    stop_event = asyncio.Event()
    stop_event.set()

    await asyncio.wait_for(throttler.run_flusher(stop_event), timeout=1.0)
