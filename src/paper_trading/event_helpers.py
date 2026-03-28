from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from src.config import settings
from src.gui.event_bus import AppEventBus


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _paper_event_payload(
    *,
    source: str,
    scope: str,
    state: str,
    message: str | None = None,
    **details: Any,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "source": source,
        "scope": scope,
        "state": state,
        "paper_mode": settings.paper_mode,
        "timestamp": _utc_now_iso(),
    }
    if message is not None:
        payload["message"] = message
    for key, value in details.items():
        if value is not None:
            payload[key] = value
    return payload


def publish_paper_status(
    bus: AppEventBus,
    *,
    source: str,
    scope: str,
    state: str,
    message: str | None = None,
    **details: Any,
) -> None:
    bus.publish(
        "PAPER_STATUS",
        _paper_event_payload(
            source=source,
            scope=scope,
            state=state,
            message=message,
            **details,
        ),
    )


def publish_paper_log_line(
    bus: AppEventBus,
    *,
    source: str,
    message: str,
    level: str = "info",
    state: str | None = None,
    **details: Any,
) -> None:
    effective_state = state or ("RUNNING" if settings.paper_mode else "STOPPED")
    payload = _paper_event_payload(
        source=source,
        scope="engine",
        state=effective_state,
        message=message,
        level=level,
        **details,
    )
    payload["level"] = level
    bus.publish("PAPER_LOG_LINE", payload)
