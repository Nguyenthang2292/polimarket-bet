from __future__ import annotations

import queue
from collections import defaultdict
from typing import Any, Callable


class AppEventBus:
    def __init__(self) -> None:
        self._subscribers: dict[str, list[Callable[[Any], None]]] = defaultdict(list)
        self._queue: queue.Queue[tuple[str, Any]] = queue.Queue()

    def subscribe(self, event_type: str, callback: Callable[[Any], None]) -> None:
        self._subscribers[event_type].append(callback)

    def publish(self, event_type: str, payload: Any = None) -> None:
        """Safe to call from any thread."""
        self._queue.put((event_type, payload))

    def drain(self) -> None:
        """Call from main thread only and process all queued events."""
        while True:
            try:
                event_type, payload = self._queue.get_nowait()
            except queue.Empty:
                return

            for callback in self._subscribers.get(event_type, []):
                callback(payload)