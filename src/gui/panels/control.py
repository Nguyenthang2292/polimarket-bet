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
        self._subscriptions_bound = False
        self._active_risk_theme: Any | None = None
        self._inactive_risk_theme: Any | None = None

    def build(self, visible: bool = True) -> None:
        self._ensure_themes()

        with dpg.child_window(tag=self._tag, show=visible, border=False):
            with dpg.group(horizontal=True):
                dpg.add_text("CONTROL PANEL", color=(247, 37, 133))
                dpg.add_spacer(width=8)
                dpg.add_button(
                    label="?",
                    width=28,
                    callback=self._on_help,
                    tag="control_help_button",
                )

            dpg.add_separator()
            dpg.add_spacer(height=10)

            with dpg.group(horizontal=True):
                self._build_left_column()
                dpg.add_spacer(width=10)
                self._build_summary_box()

        self._bind_subscriptions()
        self._refresh_kill_switch(None)
        self._refresh_circuit_breaker(None)
        self._refresh_summary(None)
        self._update_risk_highlight(self._current_risk_profile())

    def _build_left_column(self) -> None:
        with dpg.group():
            self._build_kill_switch_section()
            dpg.add_spacer(height=12)
            self._build_circuit_breaker_section()
            dpg.add_spacer(height=12)
            self._build_risk_profile_section()
            dpg.add_spacer(height=12)
            self._build_toggle_section()
            dpg.add_spacer(height=12)
            self._build_strategy_section()

    def _build_summary_box(self) -> None:
        with dpg.child_window(width=-1, border=True, autosize_y=True, no_scrollbar=True):
            dpg.add_text("CURRENT CONFIG", color=(76, 201, 240))
            dpg.add_separator()
            dpg.add_spacer(height=8)

            self._summary_row("Kill Switch", "sum_ks_status")
            self._summary_row("Circuit Breaker", "sum_cb_state")
            dpg.add_separator()
            self._summary_row("Risk Profile", "sum_risk_profile")
            self._summary_row("Dry Run", "sum_dry_run")
            self._summary_row("Martingale", "sum_martingale")
            self._summary_row("Paper Mode", "sum_paper")
            dpg.add_separator()
            self._summary_row("Strategy", "sum_strategy")

    def _build_kill_switch_section(self) -> None:
        dpg.add_text("Kill Switch", color=(247, 37, 133))
        with dpg.group(horizontal=True):
            dpg.add_button(
                label="ACTIVATE KILL SWITCH",
                callback=self._on_kill_switch,
                width=220,
                tag="ks_btn_activate",
            )
            dpg.add_text("", tag="ks_status_text")
        self._attach_tooltip(
            "ks_btn_activate",
            [
                "Stops all new trading orders immediately.",
                "Only affects this process; restart required to clear.",
            ],
        )

    def _build_circuit_breaker_section(self) -> None:
        dpg.add_text("Circuit Breaker", color=(255, 214, 10))
        dpg.add_text("", tag="cb_state_text")
        _dpg_any.add_progress_bar(tag="cb_progress", default_value=0.0, width=300)
        dpg.add_button(label="Reset Circuit Breaker", callback=self._on_cb_reset, tag="cb_btn_reset")
        self._attach_tooltip(
            "cb_state_text",
            [
                "Auto-pauses trading after repeated failures.",
                "Half-opens after cooldown, and can be reset manually.",
            ],
        )
        self._attach_tooltip(
            "cb_btn_reset",
            [
                "Resets failure counters back to zero.",
                "Use only after the underlying issue is confirmed fixed.",
            ],
        )

    def _build_risk_profile_section(self) -> None:
        dpg.add_text("Risk Profile", color=(76, 201, 240))
        with dpg.group(horizontal=True):
            for profile in RISK_PROFILES:
                button_tag = f"rp_btn_{profile}"
                dpg.add_button(
                    label=profile,
                    tag=button_tag,
                    callback=self._make_risk_profile_callback(profile),
                    width=100,
                )
                self._attach_tooltip(button_tag, [self._risk_profile_tooltip(profile)])

    def _build_toggle_section(self) -> None:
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
        self._attach_tooltip(
            "dry_run_toggle",
            [
                "Runs the trading pipeline without placing real orders.",
                "Useful for testing logic and reviewing signals safely.",
            ],
        )
        self._attach_tooltip(
            "martingale_toggle",
            [
                "Increases stake after losses using the selected strategy.",
                "Only enable when bankroll and risk model can absorb drawdown.",
            ],
        )
        self._attach_tooltip(
            "paper_mode_toggle",
            [
                "Trades against the paper ledger instead of live markets.",
                "Results are stored in DynamoDB for later analysis.",
            ],
        )

    def _build_strategy_section(self) -> None:
        dpg.add_text("Martingale Strategy", color=(76, 201, 240))
        _dpg_any.add_combo(
            items=STRATEGIES,
            tag="strategy_combo",
            default_value=self._current_strategy(),
            callback=self._on_strategy_changed,
            width=220,
        )
        self._attach_tooltip(
            "strategy_combo",
            [
                "Selects how stake sizing evolves while Martingale is enabled.",
                "The selected strategy is persisted locally across restarts.",
            ],
        )

    def _bind_subscriptions(self) -> None:
        if self._subscriptions_bound:
            return
        self._bus.subscribe("CONTROL_STATUS", self._refresh_kill_switch)
        self._bus.subscribe("CONTROL_STATUS", self._refresh_circuit_breaker)
        self._bus.subscribe("CONTROL_STATUS", self._refresh_summary)
        self._subscriptions_bound = True

    def _attach_tooltip(self, parent: str, lines: list[str]) -> None:
        with _dpg_any.tooltip(parent):
            for idx, line in enumerate(lines):
                if idx:
                    dpg.add_spacer(height=2)
                dpg.add_text(line, wrap=260)

    def _summary_row(self, label: str, tag: str) -> None:
        with dpg.group(horizontal=True):
            dpg.add_text(f"{label}:")
            dpg.add_spacer(width=8)
            dpg.add_text("", tag=tag)

    def _ensure_themes(self) -> None:
        if self._active_risk_theme is not None and self._inactive_risk_theme is not None:
            return

        with dpg.theme() as self._active_risk_theme:
            with dpg.theme_component(dpg.mvButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (76, 201, 240, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (100, 220, 255, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (56, 181, 214, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Text, (0, 0, 0, 255))

        with dpg.theme() as self._inactive_risk_theme:
            with dpg.theme_component(dpg.mvButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (50, 50, 60, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (70, 70, 80, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (90, 90, 100, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Text, (150, 150, 150, 255))

    def _make_risk_profile_callback(self, profile: str) -> Callable[[Any, Any], None]:
        def _callback(_sender: Any, _app_data: Any) -> None:
            self._on_risk_profile(profile)

        return _callback

    def _on_dry_run_toggle(self, _sender: Any, app_data: Any) -> None:
        self._proxy.set_dry_run(bool(app_data))
        self._refresh_summary(None)

    def _on_martingale_toggle(self, _sender: Any, app_data: Any) -> None:
        self._proxy.set_martingale_enabled(bool(app_data))
        self._refresh_summary(None)

    def _on_paper_mode_toggle(self, _sender: Any, app_data: Any) -> None:
        self._proxy.set_paper_mode(bool(app_data))
        self._refresh_summary(None)

    def _on_strategy_changed(self, _sender: Any, app_data: Any) -> None:
        self._proxy.set_martingale_strategy(str(app_data))
        self._refresh_summary(None)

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
        self._refresh_summary(None)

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
        self._refresh_circuit_breaker(None)
        self._refresh_summary(None)

    def _on_risk_profile(self, profile: str) -> None:
        self._proxy.set_risk_profile(profile)
        self._update_risk_highlight(profile)
        self._refresh_summary(None)

    def _on_help(self, *_args: object) -> None:
        modal_tag = "control_help_modal"
        if _dpg_any.does_item_exist(modal_tag):
            _dpg_any.configure_item(modal_tag, show=True)
            return

        with dpg.window(
            label="Help - Control Panel",
            modal=True,
            tag=modal_tag,
            width=560,
            height=620,
            no_resize=True,
            no_move=True,
        ):
            dpg.add_text("How to use the control surface", color=(76, 201, 240))
            dpg.add_separator()
            dpg.add_spacer(height=6)
            self._help_section(
                "Kill Switch",
                [
                    "Stops new trading immediately for this process.",
                    "Use when market conditions are unstable or an execution fault is detected.",
                    "It is intentionally irreversible without restarting the app.",
                ],
            )
            self._help_section(
                "Circuit Breaker",
                [
                    "Automatically pauses trading after repeated failures.",
                    "The breaker can be reset after the underlying issue is understood and resolved.",
                    "Half-open recovery happens automatically after the cooldown window.",
                ],
            )
            self._help_section(
                "Risk Profile",
                [
                    "LIGHT keeps exposure small and conservative.",
                    "BALANCED is the default middle ground.",
                    "AGGRESSIVE allows the largest exposure and should only be used with high confidence.",
                ],
            )
            self._help_section(
                "Dry Run, Martingale, Paper Mode",
                [
                    "Dry Run disables real order submission while preserving the pipeline.",
                    "Martingale scales stake after losses according to the selected strategy.",
                    "Paper Mode uses simulated bankroll and persists results to DynamoDB.",
                ],
            )
            self._help_section(
                "Strategy",
                [
                    "CLASSIC: doubles stake after each loss, reset after a win.",
                    "ANTI: doubles stake after each win, reset after a loss.",
                    "FIBONACCI: increases stake by Fibonacci sequence to recover losses gradually.",
                    "DALEMBERT: increases 1 step after loss, decreases 1 step after win.",
                    "PAROLI: anti-martingale variant that scales on win streaks, reset on loss.",
                    "OSCARS_GRIND: slow progression; increase only after net profit target is reached.",
                    "LABOUCHERE: uses a cancellation sequence (higher complexity, higher variance).",
                    "AUTO: lets the system choose the most suitable strategy for current conditions.",
                    "Selection is persisted locally and restored on next startup.",
                ],
            )

    def _help_section(self, title: str, lines: list[str]) -> None:
        dpg.add_text(title, color=(247, 37, 133))
        for line in lines:
            dpg.add_text(f"- {line}", wrap=520)
        dpg.add_spacer(height=8)

    def _refresh_kill_switch(self, payload: dict[str, Any] | None) -> None:
        active = self._kill_switch_active
        if isinstance(payload, dict) and "kill_switch_active" in payload:
            active = bool(payload["kill_switch_active"])
            self._kill_switch_active = active
        elif self._proxy is not None:
            active = bool(self._proxy.kill_switch_active())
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

    def _refresh_summary(self, payload: dict[str, Any] | None) -> None:
        control_state = payload if isinstance(payload, dict) else {}
        kill_switch_active = bool(control_state.get("kill_switch_active", self._proxy.kill_switch_active()))

        cb_payload = control_state.get("circuit_breaker")
        if isinstance(cb_payload, dict):
            cb_state = {
                "state": str(cb_payload.get("state", "CLOSED")),
                "failures": int(cb_payload.get("failures", 0)),
                "threshold": int(cb_payload.get("threshold", 1)),
            }
        else:
            raw_state = self._proxy.circuit_breaker_state()
            cb_state = {
                "state": str(raw_state.get("state", "CLOSED")),
                "failures": int(raw_state.get("failures", 0)),
                "threshold": int(raw_state.get("threshold", 1)),
            }

        dpg.set_value("sum_ks_status", "ACTIVE" if kill_switch_active else "INACTIVE")
        dpg.set_value("sum_cb_state", f"{cb_state['state']} ({cb_state['failures']}/{cb_state['threshold']})")
        dpg.set_value("sum_risk_profile", self._current_risk_profile())
        dpg.set_value("sum_dry_run", "ON" if bool(settings.dry_run) else "OFF")
        dpg.set_value("sum_martingale", "ON" if bool(settings.martingale_enabled) else "OFF")
        dpg.set_value("sum_paper", "ON" if bool(settings.paper_mode) else "OFF")
        dpg.set_value("sum_strategy", self._current_strategy())

    def _update_risk_highlight(self, active_profile: str | None = None) -> None:
        current = self._normalize_profile(active_profile or self._current_risk_profile())
        for profile in RISK_PROFILES:
            theme = self._active_risk_theme if profile == current else self._inactive_risk_theme
            if theme is not None and dpg.does_item_exist(f"rp_btn_{profile}"):
                dpg.bind_item_theme(f"rp_btn_{profile}", theme)

    def _current_risk_profile(self) -> str:
        return self._normalize_profile(self._text_value(settings.risk_profile))

    def _current_strategy(self) -> str:
        return self._text_value(settings.martingale_strategy) or "CLASSIC"

    @staticmethod
    def _risk_profile_tooltip(profile: str) -> str:
        if profile == "LIGHT":
            return "Protective mode: max 3 Martingale steps and 5% exposure."
        if profile == "BALANCED":
            return "Balanced mode: max 5 steps and 10% exposure."
        return "Aggressive mode: max 8 steps and 20% exposure. Higher risk."

    @staticmethod
    def _normalize_profile(value: str) -> str:
        return value.strip().upper()

    @staticmethod
    def _text_value(value: Any) -> str:
        raw = getattr(value, "value", value)
        return str(raw)
