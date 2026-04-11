from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Any, cast

import dearpygui.dearpygui as dpg

from src.gui.event_bus import AppEventBus


class BasePanel(ABC):
    def __init__(self, bus: AppEventBus, tag: str) -> None:
        self._bus = bus
        self._tag = tag

    @abstractmethod
    def build(self, visible: bool = True) -> None:
        ...

    def show(self) -> None:
        dpg.configure_item(self._tag, show=True)

    def hide(self) -> None:
        dpg.configure_item(self._tag, show=False)

    # ── Shared helper methods ─────────────────────────────────────────────

    @staticmethod
    def _payload_dict(payload: Any) -> dict[str, Any]:
        if isinstance(payload, dict):
            # Normalize keys to string so return type is always dict[str, Any].
            raw_payload = cast(dict[Any, Any], payload)
            return {str(key): value for key, value in raw_payload.items()}
        return {}

    @staticmethod
    def _set_text_color(tag: str, color: tuple[int, int, int]) -> None:
        if dpg.does_item_exist(tag):
            dpg.configure_item(tag, color=color)

    @staticmethod
    def _set_text_value(tag: str, value: Any) -> None:
        if dpg.does_item_exist(tag):
            dpg.set_value(tag, value)

    @staticmethod
    def _compute_age(opened_at_raw: Any, now: datetime) -> str:
        if not opened_at_raw:
            return "-"
        try:
            dt = datetime.fromisoformat(str(opened_at_raw).replace("Z", "+00:00"))
            minutes = int((now - dt).total_seconds() // 60)
            if minutes < 60:
                return f"{minutes}m"
            hours = minutes // 60
            if hours < 24:
                return f"{hours}h"
            days, remaining_hours = divmod(hours, 24)
            return f"{days}d {remaining_hours}h"
        except Exception:
            return "-"

    @staticmethod
    def _compute_time_to_close(
        resolve_time_raw: Any,
        now: datetime,
    ) -> tuple[str, tuple[int, int, int] | None]:
        """Return (display_text, color_or_None) for time remaining until market close."""
        if not resolve_time_raw:
            return "-", None
        try:
            if isinstance(resolve_time_raw, datetime):
                resolve_dt = resolve_time_raw
            else:
                resolve_dt = datetime.fromisoformat(str(resolve_time_raw).replace("Z", "+00:00"))
            if resolve_dt.tzinfo is None:
                resolve_dt = resolve_dt.replace(tzinfo=timezone.utc)
            remaining_secs = int((resolve_dt - now).total_seconds())
            if remaining_secs <= 0:
                return "Expired", (247, 37, 133)
            minutes_total = remaining_secs // 60
            hours_total = minutes_total // 60
            days = hours_total // 24
            if days > 0:
                return f"{days}d {hours_total % 24}h", None
            if hours_total >= 4:
                return f"{hours_total}h {minutes_total % 60}m", None
            if hours_total >= 1:
                return f"{hours_total}h {minutes_total % 60}m", (255, 214, 10)  # yellow — < 4h
            return f"{minutes_total}m", (247, 37, 133)  # red — < 1h
        except Exception:
            return "-", None

    @staticmethod
    def _compute_duration(start: datetime, end: datetime | None) -> str:
        if end is None:
            return "-"
        delta = end - start
        total_seconds = int(delta.total_seconds())
        hours, rem = divmod(total_seconds, 3600)
        minutes, _ = divmod(rem, 60)
        if hours < 24:
            return f"{hours}h {minutes}m"
        days, hours = divmod(hours, 24)
        return f"{days}d {hours}h"

    @staticmethod
    def _parse_datetime(value: Any) -> datetime | None:
        if value is None:
            return None
        if isinstance(value, datetime):
            return value
        try:
            return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except Exception:
            return None

    @staticmethod
    def _normalize_timestamp(value: Any) -> str | None:
        dt = BasePanel._parse_datetime(value)
        if dt is None:
            return None if value is None else str(value)
        return dt.isoformat()

    @staticmethod
    def _format_timestamp(value: Any) -> str:
        dt = BasePanel._parse_datetime(value)
        if dt is None:
            return "-" if value is None else str(value)
        return dt.astimezone(timezone.utc).strftime("%H:%M:%S")

    @staticmethod
    def _normalize_action(value: Any) -> str:
        if value is None:
            return "-"
        return str(value).upper()

    @staticmethod
    def _coerce_float(value: Any) -> float | None:
        if value is None:
            return None
        try:
            return float(value)
        except Exception:
            return None

    @staticmethod
    def _format_ratio(value: Any) -> str:
        if value is None:
            return "-"
        try:
            return f"{float(value):.1%}"
        except Exception:
            return "-"

    @staticmethod
    def _format_reasons(reasons: Any, *, as_list: bool = False) -> list[str] | str:
        if reasons is None:
            return [] if as_list else "-"
        if isinstance(reasons, str):
            values = [reasons]
        elif isinstance(reasons, (list, tuple)):
            items = list(cast(list[Any] | tuple[Any, ...], reasons))
            values = [str(item) for item in items if str(item).strip()]
        else:
            values = [str(reasons)]
        values = [value.strip() for value in values if value.strip()]
        if as_list:
            return values
        if not values:
            return "-"
        return "\n".join(f"- {item}" for item in values)

    @staticmethod
    def _truncate(value: Any, max_len: int) -> str:
        text = str(value or "-")
        if len(text) <= max_len:
            return text
        return f"{text[: max_len - 3]}..."

    @staticmethod
    def _status_color(status: str) -> tuple[int, int, int]:
        palette = {
            "RUNNING": (123, 237, 159),
            "OK": (123, 237, 159),
            "IDLE": (160, 160, 160),
            "STOPPED": (247, 37, 133),
            "ERROR": (247, 37, 133),
            "SCANNING": (255, 214, 10),
            "LOCKED": (255, 214, 10),
            "ENRICHING": (76, 201, 240),
            "DECIDING": (255, 159, 67),
            "EXECUTING": (123, 237, 159),
            "SKIPPED": (160, 160, 160),
        }
        return palette.get(str(status).upper(), (220, 220, 220))

    @staticmethod
    def _action_color(action: Any) -> tuple[int, int, int]:
        value = str(action or "-").upper()
        palette = {
            "ENTER": (123, 237, 159),
            "EXIT": (255, 159, 67),
            "SKIP": (160, 160, 160),
        }
        return palette.get(value, (220, 220, 220))
