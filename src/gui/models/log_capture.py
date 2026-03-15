from __future__ import annotations

from collections import deque
from typing import Any

import structlog

_MAX_LINES = 500


class LogCapture:
    def __init__(self) -> None:
        self._buffer: deque[dict[str, Any]] = deque(maxlen=_MAX_LINES)
        self._original_config: dict[str, Any] | None = None

    def _processor(self, logger: Any, method: str, event_dict: dict[str, Any]) -> dict[str, Any]:
        # structlog wraps the underlying logger in _logger; stdlib logger has .name
        underlying = getattr(logger, "_logger", logger)
        logger_name = str(
            event_dict.get("logger")
            or getattr(underlying, "name", "")
            or getattr(logger, "name", "")
        )
        message = str(event_dict.get("event", ""))
        data = {
            key: value
            for key, value in event_dict.items()
            if key not in {"event", "logger", "_record"}
        }
        self._buffer.append(
            {
                "level": method,
                "logger": logger_name,
                "message": message,
                "data": data,
            }
        )
        return event_dict

    def install(self) -> None:
        if self._original_config is not None:
            return

        current = structlog.get_config().copy()
        processors = list(current.get("processors", []))
        self._original_config = current

        structlog.configure(
            processors=[self._processor, *processors],
            context_class=current.get("context_class"),
            wrapper_class=current.get("wrapper_class"),
            logger_factory=structlog.stdlib.LoggerFactory(),
            cache_logger_on_first_use=current.get("cache_logger_on_first_use", False),
        )

    def uninstall(self) -> None:
        if self._original_config is None:
            return

        structlog.configure(**self._original_config)
        self._original_config = None

    def drain(self) -> list[dict[str, Any]]:
        lines = list(self._buffer)
        self._buffer.clear()
        return lines