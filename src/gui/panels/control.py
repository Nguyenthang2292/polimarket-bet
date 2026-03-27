from __future__ import annotations

from typing import Any, Callable, TypedDict

import dearpygui.dearpygui as dpg

from src.config import settings
from src.gui.event_bus import AppEventBus
from src.gui.models.control_proxy import ControlProxy
from src.gui.panels.base import BasePanel

STRATEGIES = [
    "CLASSIC",
    "ANTI",
    "FIBONACCI",
    "DALEMBERT",
    "PAROLI",
    "OSCARS_GRIND",
    "LABOUCHERE",
    "AUTO",
]
RISK_PROFILES = ["LIGHT", "BALANCED", "AGGRESSIVE"]

# Some DearPyGui APIs used here are available at runtime but absent in our
# static type stubs. Route those calls via an Any alias to keep mypy clean.
_dpg_any: Any = dpg


class CircuitBreakerState(TypedDict):
    state: str
    failures: int
    threshold: int


class ControlPanel(BasePanel):
    def __init__(self, bus: AppEventBus, proxy: ControlProxy) -> None:
        super().__init__(bus, tag="panel_control")
        self._proxy = proxy
        self._kill_switch_active = False

    def build(self, visible: bool = True) -> None:
        with dpg.child_window(tag=self._tag, show=visible, border=False):
            dpg.add_text("CONTROL PANEL", color=(247, 37, 133))
            dpg.add_separator()
            dpg.add_spacer(height=8)

            with dpg.group(horizontal=True):
                dpg.add_button(
                    label="ACTIVATE KILL SWITCH",
                    callback=self._on_kill_switch,
                    width=220,
                )
                dpg.add_text("", tag="ks_status_text")
            self._bus.subscribe("CONTROL_STATUS", self._refresh_kill_switch)

            dpg.add_spacer(height=12)

            dpg.add_text("Circuit Breaker", color=(255, 214, 10))
            dpg.add_text("", tag="cb_state_text")
            _dpg_any.add_progress_bar(tag="cb_progress", default_value=0.0, width=300)
            dpg.add_button(label="Reset Circuit Breaker", callback=self._on_cb_reset)
            self._bus.subscribe("CONTROL_STATUS", self._refresh_circuit_breaker)

            dpg.add_spacer(height=12)

            dpg.add_text("Risk Profile", color=(76, 201, 240))
            with dpg.group(horizontal=True):
                for profile in RISK_PROFILES:
                    dpg.add_button(
                        label=profile,
                        tag=f"rp_btn_{profile}",
                        callback=self._make_risk_profile_callback(profile),
                        width=100,
                    )

            dpg.add_spacer(height=12)

            dpg.add_checkbox(
                label="Dry Run",
                tag="dry_run_toggle",
                default_value=bool(settings.dry_run),
                callback=self._on_dry_run_toggle,
            )
            dpg.add_checkbox(
                label="Martingale Enabled",
                tag="martingale_toggle",
                default_value=bool(settings.martingale_enabled),
                callback=self._on_martingale_toggle,
            )
            dpg.add_checkbox(
                label="Paper Mode",
                tag="paper_mode_toggle",
                default_value=bool(settings.paper_mode),
                callback=self._on_paper_mode_toggle,
            )

            dpg.add_spacer(height=12)

            dpg.add_text("Martingale Strategy", color=(76, 201, 240))
            _dpg_any.add_combo(
                items=STRATEGIES,
                tag="strategy_combo",
                default_value="CLASSIC",
                callback=self._on_strategy_changed,
                width=220,
            )

    def _make_risk_profile_callback(self, profile: str) -> Callable[[Any, Any], None]:
        def _callback(_sender: Any, _app_data: Any) -> None:
            self._on_risk_profile(profile)

        return _callback

    def _on_dry_run_toggle(self, _sender: Any, app_data: Any) -> None:
        self._proxy.set_dry_run(bool(app_data))

    def _on_martingale_toggle(self, _sender: Any, app_data: Any) -> None:
        self._proxy.set_martingale_enabled(bool(app_data))

    def _on_paper_mode_toggle(self, _sender: Any, app_data: Any) -> None:
        self._proxy.set_paper_mode(bool(app_data))

    def _on_strategy_changed(self, _sender: Any, app_data: Any) -> None:
        self._proxy.set_martingale_strategy(str(app_data))

    def _on_kill_switch(self, *_args: object) -> None:
        with dpg.window(label="Confirm", modal=True, tag="ks_confirm_modal", width=360, height=120):
            dpg.add_text("Activate kill switch? This only affects this process.")
            with dpg.group(horizontal=True):
                dpg.add_button(label="Yes", width=90, callback=self._confirm_kill_switch)
                dpg.add_button(label="Cancel", width=90, callback=self._cancel_kill_switch)

    def _cancel_kill_switch(self, *_args: object) -> None:
        if _dpg_any.does_item_exist("ks_confirm_modal"):
            _dpg_any.delete_item("ks_confirm_modal")

    def _confirm_kill_switch(self, *_args: object) -> None:
        if _dpg_any.does_item_exist("ks_confirm_modal"):
            _dpg_any.delete_item("ks_confirm_modal")
        self._proxy.activate_kill_switch()
        self._refresh_kill_switch({"kill_switch_active": True})

    def _on_cb_reset(self, *_args: object) -> None:
        with dpg.window(label="Confirm", modal=True, tag="cb_confirm_modal", width=320, height=100):
            dpg.add_text("Reset circuit breaker?")
            with dpg.group(horizontal=True):
                dpg.add_button(label="Yes", width=90, callback=self._confirm_cb_reset)
                dpg.add_button(label="Cancel", width=90, callback=self._cancel_cb_reset)

    def _cancel_cb_reset(self, *_args: object) -> None:
        if _dpg_any.does_item_exist("cb_confirm_modal"):
            _dpg_any.delete_item("cb_confirm_modal")

    def _confirm_cb_reset(self, *_args: object) -> None:
        if _dpg_any.does_item_exist("cb_confirm_modal"):
            _dpg_any.delete_item("cb_confirm_modal")
        self._proxy.reset_circuit_breaker()

    def _on_risk_profile(self, profile: str) -> None:
        self._proxy.set_risk_profile(profile)

    def _refresh_kill_switch(self, payload: dict[str, Any] | None) -> None:
        active = self._kill_switch_active
        if isinstance(payload, dict) and "kill_switch_active" in payload:
            active = bool(payload["kill_switch_active"])
            self._kill_switch_active = active

        text = "Status: ACTIVE" if active else "Status: INACTIVE"
        color = (247, 37, 133) if active else (123, 237, 159)
        dpg.set_value("ks_status_text", text)
        dpg.configure_item("ks_status_text", color=color)

    def _refresh_circuit_breaker(self, payload: dict[str, Any] | None) -> None:
        state: CircuitBreakerState | None = None
        if isinstance(payload, dict):
            cb_state = payload.get("circuit_breaker")
            if isinstance(cb_state, dict):
                state = {
                    "state": str(cb_state.get("state", "CLOSED")),
                    "failures": int(cb_state.get("failures", 0)),
                    "threshold": int(cb_state.get("threshold", 1)),
                }
        if state is None:
            raw_state = self._proxy.circuit_breaker_state()
            state = {
                "state": str(raw_state.get("state", "CLOSED")),
                "failures": int(raw_state.get("failures", 0)),
                "threshold": int(raw_state.get("threshold", 1)),
            }

        colors = {
            "CLOSED": (123, 237, 159),
            "OPEN": (247, 37, 133),
            "HALF_OPEN": (255, 214, 10),
        }
        color = colors.get(state["state"], (200, 200, 200))
        dpg.set_value(
            "cb_state_text",
            f"State: {state['state']} ({state['failures']}/{state['threshold']} failures)",
        )
        dpg.configure_item("cb_state_text", color=color)

        threshold = state["threshold"] or 1
        progress = state["failures"] / threshold
        dpg.set_value("cb_progress", min(progress, 1.0))
