from __future__ import annotations

from dataclasses import dataclass
import threading
import time
from typing import Callable, Generic, TypeVar

T = TypeVar("T")


@dataclass(slots=True)
class _CacheEntry(Generic[T]):
    value: T
    expires_at: float
    stale_until: float


class ShortCache(Generic[T]):
    def __init__(self, *, time_source: Callable[[], float] | None = None) -> None:
        self._time_source = time_source or time.monotonic
        self._entries: dict[str, _CacheEntry[T]] = {}
        self._lock = threading.Lock()

    def get_fresh(self, key: str) -> T | None:
        now = self._time_source()
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            if now <= entry.expires_at:
                return entry.value
            if now > entry.stale_until:
                self._entries.pop(key, None)
        return None

    def get_stale(self, key: str) -> T | None:
        now = self._time_source()
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            if now <= entry.stale_until:
                return entry.value
            self._entries.pop(key, None)
        return None

    def set(self, *, key: str, value: T, ttl_seconds: float, stale_if_error_seconds: float) -> None:
        now = self._time_source()
        ttl = max(float(ttl_seconds), 0.0)
        stale_extra = max(float(stale_if_error_seconds), 0.0)
        entry = _CacheEntry(
            value=value,
            expires_at=now + ttl,
            stale_until=now + ttl + stale_extra,
        )
        with self._lock:
            self._entries[key] = entry

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
