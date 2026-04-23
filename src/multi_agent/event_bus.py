from __future__ import annotations

import asyncio
import inspect
import logging
from collections import defaultdict
from typing import Any, Awaitable, Callable

Handler = Callable[[Any], Awaitable[Any] | Any]


class EventBus:
    # None = no timeout (default: business logic handlers like on_signal_event
    # do multiple I/O operations that can legitimately exceed any fixed limit).
    # Set a float (seconds) only for lightweight notification-only handlers.
    HANDLER_TIMEOUT_SEC: float | None = None

    def __init__(self) -> None:
        self._subscribers: dict[str, list[Handler]] = defaultdict(list)
        self._logger = logging.getLogger("multi_agent.event_bus")

    def subscribe(self, event_type: str, handler: Handler) -> None:
        key = str(event_type).strip()
        self._subscribers[key].append(handler)

    async def publish(self, event: Any) -> None:
        event_type = getattr(event, "event_type", type(event).__name__)
        await self.publish_all(str(event_type), event)

    async def publish_all(self, event_type: str, event: Any) -> None:
        handlers = list(self._subscribers.get(str(event_type), []))
        if not handlers:
            return

        async def _run(handler: Handler) -> None:
            try:
                result = handler(event)
                if inspect.isawaitable(result):
                    timeout = self.HANDLER_TIMEOUT_SEC
                    if timeout is not None:
                        await asyncio.wait_for(result, timeout=timeout)
                    else:
                        await result
            except asyncio.TimeoutError:
                self._logger.warning(
                    "event handler timed out for event_type=%s handler=%s",
                    event_type,
                    getattr(handler, "__qualname__", repr(handler)),
                )
            except Exception:
                self._logger.exception("event handler failed for event_type=%s", event_type)

        await asyncio.gather(*(_run(handler) for handler in handlers), return_exceptions=True)

