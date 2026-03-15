from __future__ import annotations

from typing import Any

import dearpygui.dearpygui as dpg

from src.gui.event_bus import AppEventBus

PANELS = ["control", "aws", "pipeline", "logs", "positions"]
PANEL_LABELS = {
    "control": "CTRL",
    "aws": "AWS",
    "pipeline": "PIPE",
    "logs": "LOGS",
    "positions": "POS",
}
SIDEBAR_WIDTH = 72
PANEL_REGISTRY: dict[str, Any] = {}


class App:
    def __init__(self, bus: AppEventBus) -> None:
        self._bus = bus
        self._active_panel = "control"

    def build(self) -> None:
        dpg.create_context()
        dpg.create_viewport(title="Polymarket Bot Dashboard", width=1100, height=700)
        dpg.setup_dearpygui()

        with dpg.window(tag="main_window", no_title_bar=True, no_resize=True, no_move=True):
            with dpg.group(horizontal=True):
                self._build_sidebar()
                with dpg.group(tag="panel_container"):
                    for name in PANELS:
                        panel = PANEL_REGISTRY.get(name)
                        if panel is not None:
                            panel.build(visible=(name == self._active_panel))

        dpg.set_primary_window("main_window", True)

    def _build_sidebar(self) -> None:
        with dpg.child_window(width=SIDEBAR_WIDTH, tag="sidebar", border=False):
            dpg.add_spacer(height=8)
            dpg.add_text("BOT", color=(100, 100, 100))
            dpg.add_spacer(height=8)
            for name in PANELS:
                dpg.add_button(
                    label=PANEL_LABELS[name],
                    tag=f"sidebar_btn_{name}",
                    width=56,
                    height=40,
                    callback=lambda _s, _a, panel=name: self._switch_panel(panel),
                )

    def _switch_panel(self, name: str) -> None:
        if self._active_panel == name:
            return

        old_panel = PANEL_REGISTRY.get(self._active_panel)
        if old_panel is not None:
            old_panel.hide()

        self._active_panel = name

        new_panel = PANEL_REGISTRY.get(name)
        if new_panel is not None:
            new_panel.show()

    def run(self) -> None:
        self.build()
        dpg.show_viewport()
        while dpg.is_dearpygui_running():
            self._bus.drain()
            dpg.render_dearpygui_frame()
        dpg.destroy_context()