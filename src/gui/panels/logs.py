from __future__ import annotations

from collections import deque
from typing import Any

import dearpygui.dearpygui as dpg

from src.gui.event_bus import AppEventBus
from src.gui.models.log_capture import LogCapture
from src.gui.panels.base import BasePanel

LEVEL_COLORS = {
    "debug": (150, 150, 150),
    "info": (76, 201, 240),
    "warning": (255, 214, 10),
    "warn": (255, 214, 10),
    "error": (247, 37, 133),
    "critical": (247, 37, 133),
}
MAX_LINES = 500


class LogPanel(BasePanel):
    def __init__(self, bus: AppEventBus, capture: LogCapture) -> None:
        super().__init__(bus, tag="panel_logs")
        self._capture = capture
        self._active_levels: set[str] = set(LEVEL_COLORS.keys())
        self._filter_text = ""
        self._lines: deque[dict[str, Any]] = deque(maxlen=MAX_LINES)

    def build(self, visible: bool = True) -> None:
        with dpg.child_window(tag=self._tag, show=visible, border=False):
            dpg.add_text("LIVE LOGS", color=(255, 214, 10))
            dpg.add_separator()
            dpg.add_spacer(height=4)

            with dpg.group(horizontal=True):
                for level in ["debug", "info", "warning", "error"]:
                    dpg.add_button(
                        label=level.upper(),
                        tag=f"log_filter_{level}",
                        callback=lambda _s, _a, value=level: self._toggle_level(value),
                        width=70,
                    )

                dpg.add_input_text(
                    tag="log_filter_text",
                    hint="filter...",
                    width=220,
                    callback=self._on_filter_text,
                )
                dpg.add_button(label="Clear", callback=self._clear_logs)

            dpg.add_spacer(height=4)
            dpg.add_input_text(
                tag="log_output",
                multiline=True,
                readonly=True,
                width=-1,
                height=-1,
            )

        self._bus.subscribe("LOG_LINE", self._on_log_line)
        self._bus.subscribe("DATA_UPDATED", self._sync_capture)
        self._bus.subscribe("AWS_STATUS", self._sync_capture)

    def _toggle_level(self, level: str) -> None:
        if level in self._active_levels:
            self._active_levels.discard(level)
        else:
            self._active_levels.add(level)
        self._redraw()

    def _on_filter_text(self, _sender, value: str) -> None:
        self._filter_text = value.lower()
        self._redraw()

    def _on_log_line(self, payload: dict[str, Any]) -> None:
        self._sync_capture(None)
        self._lines.append(payload)
        self._redraw()

    def _sync_capture(self, _payload) -> None:
        for line in self._capture.drain():
            self._lines.append(line)
        self._redraw()

    def _redraw(self) -> None:
        visible = [
            line
            for line in self._lines
            if line.get("level", "info") in self._active_levels
            and (
                not self._filter_text
                or self._filter_text in str(line.get("message", "")).lower()
            )
        ]

        text = "\n".join(
            f"[{str(line.get('level', 'info')).upper()[:4]}] {line.get('logger', '')} {line.get('message', '')}"
            for line in visible[-200:]
        )
        dpg.set_value("log_output", text)

    def _clear_logs(self, *_args) -> None:
        self._lines.clear()
        dpg.set_value("log_output", "")