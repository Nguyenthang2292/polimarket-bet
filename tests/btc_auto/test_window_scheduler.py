from __future__ import annotations

from datetime import datetime, timezone

from src.btc_auto.window_scheduler import BTCWindowScheduler


def test_scheduler_aligns_to_five_minute_boundaries() -> None:
    scheduler = BTCWindowScheduler()
    now = datetime(2026, 5, 8, 12, 3, 17, tzinfo=timezone.utc)

    current = scheduler.current_window_ts(now)
    next_window = scheduler.next_window_ts(now)

    assert current % 300 == 0
    assert next_window - current == 300
    assert scheduler.slug_for(current) == f"btc-updown-5m-{current}"


def test_scheduler_builds_window_dataclass() -> None:
    scheduler = BTCWindowScheduler()
    window = scheduler.next_window(datetime(2026, 5, 8, 12, 3, 17, tzinfo=timezone.utc))

    assert window.slug.startswith("btc-updown-5m-")
    assert window.window_close_ts - window.window_open_ts == 300
