from __future__ import annotations

import os
from typing import Any, Callable

import dearpygui.dearpygui as dpg

from src.gui.event_bus import AppEventBus

PANELS = ["control", "tp", "iching", "btc_auto", "hedge", "pipeline", "paper", "wallet_copy"]
PANEL_LABELS = {
    "control": "CTRL",
    "tp": "TP",
    "iching": "IQUE",
    "btc_auto": "BTCA",
    "pipeline": "PIPE",
    "paper": "PAPER",
    "hedge": "HEDGE",
    "wallet_copy": "WCOPY",
}
SIDEBAR_WIDTH = 72
PANEL_REGISTRY: dict[str, Any] = {}


def _pick_font_path() -> str | None:
    env_font = os.getenv("POLYMARKET_GUI_FONT_PATH")
    candidates: list[str] = [
        "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/tahoma.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/System/Library/Fonts/SFNS.ttf",
    ]
    if env_font:
        candidates.insert(0, env_font)

    for path in candidates:
        if os.path.exists(path):
            return path
    return None


class App:
    def __init__(self, bus: AppEventBus) -> None:
        self._bus = bus
        self._active_panel = "control"

    def build(self) -> None:
        dpg.create_context()
        self._configure_global_font()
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

    def _configure_global_font(self) -> None:
        font_path = _pick_font_path()
        if font_path is None:
            return

        font_size = int(os.getenv("POLYMARKET_GUI_FONT_SIZE", "18"))
        with dpg.font_registry(tag="global_font_registry"):
            with dpg.font(font_path, font_size, tag="global_ui_font"):
                dpg.add_font_range_hint(dpg.mvFontRangeHint_Default)
                dpg.add_font_range_hint(dpg.mvFontRangeHint_Vietnamese)
                # Bổ sung các dải ký tự hay gặp trong output LLM để tránh hiện "?".
                add_font_range = getattr(dpg, "add_font_range", None)
                if callable(add_font_range):
                    add_font_range(0x2000, 0x206F)  # General punctuation
                    add_font_range(0x2190, 0x21FF)  # Arrows
                    add_font_range(0x2200, 0x22FF)  # Math operators
                    add_font_range(0x2500, 0x257F)  # Box drawing
                    add_font_range(0x25A0, 0x25FF)  # Geometric symbols
                    add_font_range(0x2600, 0x26FF)  # Misc symbols
                    add_font_range(0x2B00, 0x2BFF)  # Misc arrows/symbols
        dpg.bind_font("global_ui_font")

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
                    callback=self._make_switch_panel_callback(name),
                )

    def _make_switch_panel_callback(self, panel_name: str) -> Callable[[Any, Any], None]:
        def _callback(_sender: Any, _app_data: Any) -> None:
            self._switch_panel(panel_name)

        return _callback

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
