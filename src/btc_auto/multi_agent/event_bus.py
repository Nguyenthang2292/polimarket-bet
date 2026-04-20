from __future__ import annotations

import inspect
import logging
from collections import defaultdict
from typing import Any, Awaitable, Callable

Handler = Callable[[Any], Awaitable[Any] | Any]


class EventBus:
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
        for handler in handlers:
            try:
                result = handler(event)
                if inspect.isawaitable(result):
                    await result
            except Exception:
                self._logger.exception("event handler failed for event_type=%s", event_type)

