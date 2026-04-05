from __future__ import annotations

from typing import Any

import src.gui.panels.base as base_panel_module
import src.gui.panels.manual_signal as manual_signal_module
from src.gui.event_bus import AppEventBus


class _FakeDPG:
    def __init__(self, *, width: int = 640) -> None:
        self.values: dict[str, Any] = {}
        self.configured: dict[str, dict[str, Any]] = {}
        self._width = width

    def does_item_exist(self, _tag: str) -> bool:
        return True

    def set_value(self, tag: str, value: Any) -> None:
        self.values[tag] = value

    def configure_item(self, tag: str, **kwargs: Any) -> None:
        self.configured.setdefault(tag, {}).update(kwargs)

    def get_item_rect_size(self, _tag: str) -> list[int]:
        return [self._width, 220]


class _FakeRunner:
    def run_in_thread(self, _raw_input: str) -> None:
        return None


def _patch_fake_dpg(monkeypatch, fake_dpg: _FakeDPG) -> None:
    monkeypatch.setattr(manual_signal_module, "dpg", fake_dpg)
    monkeypatch.setattr(base_panel_module, "dpg", fake_dpg)


def test_on_iching_keeps_full_text_and_wraps_to_box_width(monkeypatch) -> None:
    fake_dpg = _FakeDPG(width=700)
    _patch_fake_dpg(monkeypatch, fake_dpg)

    panel = manual_signal_module.ManualSignalPanel(bus=AppEventBus(), runner=_FakeRunner())
    interpretation = "A" * 2000

    panel._on_iching(
        {
            "verdict": "no",
            "interpretation": interpretation,
        }
    )

    assert fake_dpg.values["ms_iching_verdict"] == "Verdict: NO"
    assert fake_dpg.values["ms_iching_interp"] == interpretation
    assert fake_dpg.configured["ms_iching_verdict"]["color"] == (247, 37, 133)
    assert fake_dpg.configured["ms_iching_interp"]["wrap"] == 676


def test_on_iching_uses_default_wrap_when_box_size_unavailable(monkeypatch) -> None:
    class _NoRectDPG(_FakeDPG):
        def get_item_rect_size(self, _tag: str) -> list[int]:
            raise RuntimeError("not ready")

    fake_dpg = _NoRectDPG()
    _patch_fake_dpg(monkeypatch, fake_dpg)

    panel = manual_signal_module.ManualSignalPanel(bus=AppEventBus(), runner=_FakeRunner())
    panel._on_iching({"verdict": "yes", "interpretation": "full text"})

    assert fake_dpg.values["ms_iching_verdict"] == "Verdict: YES"
    assert fake_dpg.values["ms_iching_interp"] == "full text"
    assert fake_dpg.configured["ms_iching_verdict"]["color"] == (123, 237, 159)
    assert fake_dpg.configured["ms_iching_interp"]["wrap"] == 400
