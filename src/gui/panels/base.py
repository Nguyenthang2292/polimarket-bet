from __future__ import annotations

from abc import ABC, abstractmethod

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