from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from src.btc_auto.parallax_models import BTCWindow


@dataclass(slots=True)
class BTCWindowScheduler:
    market_window_seconds: int = 300
    fetch_before_open_sec: int = 30
    start_after_open_sec: int = 2
    stop_buying_before_close_sec: int = 15

    def _normalize_now(self, now: datetime | None = None) -> datetime:
        current = now or datetime.now(timezone.utc)
        if current.tzinfo is None:
            current = current.replace(tzinfo=timezone.utc)
        return current.astimezone(timezone.utc)

    def current_window_ts(self, now: datetime | None = None) -> int:
        current = self._normalize_now(now)
        window = int(self.market_window_seconds)
        return int(current.timestamp() // window) * window

    def next_window_ts(self, now: datetime | None = None) -> int:
        return self.current_window_ts(now) + int(self.market_window_seconds)

    def slug_for(self, window_open_ts: int | None = None) -> str:
        ts = self.current_window_ts() if window_open_ts is None else int(window_open_ts)
        return f"btc-updown-5m-{ts}"

    def ms_until(self, target_ts: int, now: datetime | None = None) -> int:
        current = self._normalize_now(now)
        delta_ms = int((int(target_ts) - int(current.timestamp())) * 1000)
        return max(0, delta_ms)

    def current_window(self, now: datetime | None = None) -> BTCWindow:
        open_ts = self.current_window_ts(now)
        close_ts = open_ts + int(self.market_window_seconds)
        return BTCWindow(
            slug=self.slug_for(open_ts),
            window_open_ts=open_ts,
            window_close_ts=close_ts,
            opens_at=datetime.fromtimestamp(open_ts, tz=timezone.utc),
            closes_at=datetime.fromtimestamp(close_ts, tz=timezone.utc),
        )

    def next_window(self, now: datetime | None = None) -> BTCWindow:
        open_ts = self.next_window_ts(now)
        close_ts = open_ts + int(self.market_window_seconds)
        return BTCWindow(
            slug=self.slug_for(open_ts),
            window_open_ts=open_ts,
            window_close_ts=close_ts,
            opens_at=datetime.fromtimestamp(open_ts, tz=timezone.utc),
            closes_at=datetime.fromtimestamp(close_ts, tz=timezone.utc),
        )
