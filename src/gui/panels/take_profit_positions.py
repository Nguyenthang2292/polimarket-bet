from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import asdict
from datetime import datetime, timezone
import threading
from typing import Any, cast

import dearpygui.dearpygui as dpg

from src.config import settings
from src.gui.event_bus import AppEventBus
from src.gui.models.control_proxy import ControlProxy
from src.gui.panels.base import BasePanel
from src.iching.weighted_agents.models import TimeCheckResult
from src.iching.weighted_agents.polymarket_link import is_supported_polymarket_link

MAX_LOG_LINES = 400
_LOG_COLORS: dict[str, tuple[int, int, int]] = {
    "debug": (150, 150, 150),
    "info": (0, 255, 65),
    "warning": (255, 214, 10),
    "error": (247, 37, 133),
}
TABLE_COLUMNS = 13
_TABLE_TAG = "tp_pos_table"
_dpg_any = cast(Any, dpg)
_TP_PANEL_INTERACTIVE_TAGS = [
    "tp_pos_enabled_input",
    "tp_pos_target_pct_input",
    "tp_pos_slippage_pct_input",
    "tp_pos_interval_sec_input",
    "tp_pos_retry_max_input",
    "tp_pos_retry_backoff_input",
    "tp_pos_start_btn",
    "tp_pos_stop_btn",
    "tp_pos_apply_btn",
]
_TAG_TIME_CHECK_BTN = "tp_time_check_btn"
_TAG_TIME_CHECK_RESULT_BOX = "tp_time_check_result_box"
_TAG_TIME_CHECK_PERIOD = "tp_time_check_period"
_TAG_TIME_CHECK_MINUTES = "tp_time_check_minutes"
_TAG_TIME_CHECK_CONFIDENCE = "tp_time_check_confidence"
_TAG_TIME_CHECK_ELAPSED = "tp_time_check_elapsed_pct"
_TAG_TIME_CHECK_WARN_EARLY = "tp_time_check_warn_early"
_TAG_TIME_CHECK_ERROR = "tp_time_check_error"
_OVERRIDE_THRESHOLD_COLOR = (247, 37, 133)
_MATRIX_TEXT_COLOR = (0, 255, 65)
EARLY_MATCH_THRESHOLD = 0.60


def _dpg_int(name: str, default: int = 0) -> int:
    value = getattr(_dpg_any, name, default)
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


class TakeProfitPositionsPanel(BasePanel):
    """Panel to display and control the TP position-level engine."""

    def __init__(
        self,
        bus: AppEventBus,
        proxy: ControlProxy,
        service: object | None = None,
        time_checker: Any | None = None,
    ) -> None:
        super().__init__(bus, tag="panel_tp")
        self._proxy = proxy
        self._service = service
        self._time_checker = time_checker
        self._subscriptions_bound = False
        self._engine_state = "STOPPED"
        self._engine_reason = "-"
        self._positions: list[dict[str, Any]] = []
        self._expanded_rows: set[str] = set()
        self._logs: deque[tuple[str, tuple[int, int, int]]] = deque(maxlen=MAX_LOG_LINES)
        self._tp_locked = False

    def _ensure_button_themes(self) -> None:
        mv_button = _dpg_int("mvButton")
        mv_text = _dpg_int("mvThemeCol_Text")
        if not dpg.does_item_exist("tp_btn_theme_orange"):
            with dpg.theme(tag="tp_btn_theme_orange"):
                with dpg.theme_component(mv_button):
                    dpg.add_theme_color(dpg.mvThemeCol_Button, (255, 140, 0, 255))
                    dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (255, 165, 0, 255))
                    dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (200, 100, 0, 255))
                    dpg.add_theme_color(mv_text, (0, 0, 0, 255))
        if not dpg.does_item_exist("tp_btn_theme_green"):
            with dpg.theme(tag="tp_btn_theme_green"):
                with dpg.theme_component(mv_button):
                    dpg.add_theme_color(dpg.mvThemeCol_Button, (39, 174, 96, 255))
                    dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (46, 204, 113, 255))
                    dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (30, 150, 80, 255))
                    dpg.add_theme_color(mv_text, (0, 0, 0, 255))
        if not dpg.does_item_exist("tp_btn_theme_red"):
            with dpg.theme(tag="tp_btn_theme_red"):
                with dpg.theme_component(mv_button):
                    dpg.add_theme_color(dpg.mvThemeCol_Button, (200, 40, 90, 255))
                    dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (230, 55, 110, 255))
                    dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (165, 28, 72, 255))
                    dpg.add_theme_color(mv_text, (255, 255, 255, 255))
        if not dpg.does_item_exist("tp_btn_theme_cyan"):
            with dpg.theme(tag="tp_btn_theme_cyan"):
                with dpg.theme_component(mv_button):
                    dpg.add_theme_color(dpg.mvThemeCol_Button, (56, 181, 214, 255))
                    dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (76, 201, 240, 255))
                    dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (40, 160, 190, 255))
                    dpg.add_theme_color(mv_text, (0, 0, 0, 255))
        if not dpg.does_item_exist("tp_input_theme_dark"):
            mv_input_float = _dpg_int("mvInputFloat", _dpg_int("mvAll", 0))
            mv_frame_bg = _dpg_int("mvThemeCol_FrameBg")
            mv_frame_bg_hovered = _dpg_int("mvThemeCol_FrameBgHovered")
            mv_frame_bg_active = _dpg_int("mvThemeCol_FrameBgActive")
            mv_border = _dpg_int("mvThemeCol_Border")
            with dpg.theme(tag="tp_input_theme_dark"):
                with dpg.theme_component(mv_input_float):
                    dpg.add_theme_color(mv_frame_bg, (36, 40, 48, 255))
                    dpg.add_theme_color(mv_frame_bg_hovered, (44, 49, 58, 255))
                    dpg.add_theme_color(mv_frame_bg_active, (52, 57, 67, 255))
                    dpg.add_theme_color(mv_border, (98, 106, 122, 255))
        if not dpg.does_item_exist("tp_locked_overlay_theme"):
            with dpg.theme(tag="tp_locked_overlay_theme"):
                with dpg.theme_component(dpg.mvAll):
                    dpg.add_theme_color(dpg.mvThemeCol_Text, (120, 120, 120, 180))
                    dpg.add_theme_color(dpg.mvThemeCol_Button, (60, 60, 60, 180))
                    dpg.add_theme_color(dpg.mvThemeCol_FrameBg, (40, 40, 40, 180))
                    dpg.add_theme_color(dpg.mvThemeCol_CheckMark, (80, 80, 80, 180))

    def build(self, visible: bool = True) -> None:
        self._ensure_button_themes()
        with dpg.child_window(tag=self._tag, show=visible, border=False):
            dpg.add_text("TAKE PROFIT POSITIONS", color=(123, 237, 159))
            dpg.add_separator()
            dpg.add_spacer(height=6)

            dpg.add_text("Enter Polymarket market link")
            with dpg.group(horizontal=True):
                dpg.add_input_text(
                    tag="tp_match_input",
                    width=560,
                    default_value="",
                    hint="https://polymarket.com/...",
                )
                dpg.add_button(
                    label="Check Time Left",
                    tag=_TAG_TIME_CHECK_BTN,
                    callback=self._on_check_time,
                    width=140,
                )

            with dpg.group(tag=_TAG_TIME_CHECK_RESULT_BOX, show=False):
                dpg.add_spacer(height=6)
                with dpg.child_window(border=True, width=-1, height=115):
                    dpg.add_text("Period: --", tag=_TAG_TIME_CHECK_PERIOD)
                    dpg.add_text("Minutes remaining: --", tag=_TAG_TIME_CHECK_MINUTES)
                    dpg.add_text("Match confidence: --", tag=_TAG_TIME_CHECK_CONFIDENCE)
                    dpg.add_text("", tag=_TAG_TIME_CHECK_ELAPSED, show=False)
                    dpg.add_text(
                        "",
                        tag=_TAG_TIME_CHECK_WARN_EARLY,
                        color=(255, 159, 67),
                        show=False,
                        wrap=420,
                    )
                    dpg.add_text(
                        "",
                        tag=_TAG_TIME_CHECK_ERROR,
                        color=(247, 37, 133),
                        show=False,
                        wrap=420,
                    )

            dpg.add_spacer(height=6)
            dpg.add_text("", tag="tp_pos_lock_notice", color=(247, 37, 133), wrap=-1)
            with dpg.group(tag="tp_panel_section_group"):
                with dpg.group(horizontal=True):
                    dpg.add_checkbox(
                        label="Enable Auto TP",
                        tag="tp_pos_enabled_input",
                        default_value=False,
                        callback=self._on_enabled_checkbox_changed,
                    )
                    dpg.add_spacer(width=12)
                    dpg.add_text("Target %")
                    _dpg_any.add_input_float(
                        tag="tp_pos_target_pct_input",
                        default_value=10.0,
                        min_value=0.1,
                        max_value=1000.0,
                        min_clamped=True,
                        max_clamped=True,
                        width=100,
                        step=0.0,
                        format="%.1f",
                    )
                    dpg.add_spacer(width=8)
                    dpg.add_text("Slippage %")
                    _dpg_any.add_input_float(
                        tag="tp_pos_slippage_pct_input",
                        default_value=2.0,
                        min_value=0.0,
                        max_value=100.0,
                        min_clamped=True,
                        max_clamped=True,
                        width=100,
                        step=0.0,
                        format="%.1f",
                    )

                dpg.add_spacer(height=6)
                with dpg.group(horizontal=True):
                    dpg.add_text("Interval (s)")
                    _dpg_any.add_input_int(
                        tag="tp_pos_interval_sec_input",
                        default_value=5,
                        min_value=1,
                        max_value=300,
                        min_clamped=True,
                        max_clamped=True,
                        width=90,
                        step=1,
                    )
                    dpg.add_spacer(width=8)
                    dpg.add_text("Retry")
                    _dpg_any.add_input_int(
                        tag="tp_pos_retry_max_input",
                        default_value=3,
                        min_value=1,
                        max_value=20,
                        min_clamped=True,
                        max_clamped=True,
                        width=90,
                        step=1,
                    )
                    dpg.add_spacer(width=8)
                    dpg.add_text("Backoff (s)")
                    _dpg_any.add_input_float(
                        tag="tp_pos_retry_backoff_input",
                        default_value=1.0,
                        min_value=0.1,
                        max_value=60.0,
                        min_clamped=True,
                        max_clamped=True,
                        width=100,
                        step=0.0,
                        format="%.1f",
                    )
                    dpg.add_spacer(width=12)
                    dpg.add_button(label="Start", tag="tp_pos_start_btn", width=90, callback=self._on_start)
                    dpg.add_button(label="Stop", tag="tp_pos_stop_btn", width=90, callback=self._on_stop)
                    dpg.add_button(label="Apply", tag="tp_pos_apply_btn", width=90, callback=self._on_apply)

                dpg.add_spacer(height=6)
                with dpg.group(horizontal=True):
                    dpg.add_text("Engine:", color=(76, 201, 240))
                    dpg.add_text(self._engine_state, tag="tp_pos_engine_state")
                    dpg.add_spacer(width=10)
                    dpg.add_text("Reason:", color=(76, 201, 240))
                    dpg.add_text(self._engine_reason, tag="tp_pos_engine_reason")
                dpg.add_text("", tag="tp_pos_mode_notice", color=(255, 159, 67), wrap=-1)

                dpg.add_spacer(height=8)
                with dpg.table(
                    tag=_TABLE_TAG,
                    header_row=True,
                    borders_innerH=True,
                    borders_outerH=True,
                    borders_innerV=True,
                    borders_outerV=True,
                    row_background=True,
                    resizable=True,
                    width=-1,
                    policy=dpg.mvTable_SizingStretchProp,
                ):
                    for label, weight in (
                        ("", 0.25),
                        ("Market", 1.95),
                        ("Outcome", 0.8),
                        ("Qty", 0.6),
                        ("Avg Entry", 0.7),
                        ("Cost (USDC)", 0.8),
                        ("Current (USDC)", 0.8),
                        ("Quote Age (s)", 0.7),
                        ("PnL (USDC)", 0.7),
                        ("PnL %", 0.6),
                        ("Threshold", 0.6),
                        ("Will Trigger", 0.7),
                        ("Last Action", 0.8),
                    ):
                        dpg.add_table_column(label=label, init_width_or_weight=weight)

                dpg.add_spacer(height=8)
                dpg.add_text("TP Logs", color=(255, 214, 10))
                _dpg_any.add_child_window(tag="tp_pos_log_container", width=-1, height=220, border=True)

        dpg.bind_item_theme(_TAG_TIME_CHECK_BTN, "tp_btn_theme_orange")
        dpg.bind_item_theme("tp_pos_start_btn", "tp_btn_theme_green")
        dpg.bind_item_theme("tp_pos_stop_btn", "tp_btn_theme_red")
        dpg.bind_item_theme("tp_pos_apply_btn", "tp_btn_theme_cyan")

        self._bind_subscriptions()
        self._sync_controls_from_settings()
        self._render_engine_status()
        self._apply_mode_state()
        self._tp_set_locked(self._tp_locked)
        self._render_positions()
        self._render_logs()

    def _bind_subscriptions(self) -> None:
        if self._subscriptions_bound:
            return
        self._bus.subscribe("CONTROL_STATUS", self._on_control_status)
        self._bus.subscribe("TP_ENGINE_STATUS", self._on_engine_status)
        self._bus.subscribe("TP_POSITIONS_UPDATED", self._on_positions_updated)
        self._bus.subscribe("TP_POSITION_TRIGGERED", self._on_position_triggered)
        self._bus.subscribe("TP_POSITION_CLOSE_RESULT", self._on_position_close_result)
        self._bus.subscribe("TP_TIME_CHECK_RESULT", self._on_time_check_result)
        self._bus.subscribe("LOG_LINE", self._on_log_line)
        self._bus.subscribe("TP_EXCLUSIVE_OWNER", self._on_exclusive_owner)
        self._subscriptions_bound = True

    def _on_enabled_checkbox_changed(self, _sender: Any, app_data: Any) -> None:
        owner = "tp" if bool(app_data) else None
        self._bus.publish("TP_EXCLUSIVE_OWNER", {"owner": owner})

    def _on_exclusive_owner(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        owner = str(data.get("owner") or "").strip().lower()
        self._tp_set_locked(owner == "btca")

    def _tp_set_locked(self, locked: bool) -> None:
        self._tp_locked = bool(locked)

        if dpg.does_item_exist("tp_panel_section_group"):
            if self._tp_locked and dpg.does_item_exist("tp_locked_overlay_theme"):
                dpg.bind_item_theme("tp_panel_section_group", "tp_locked_overlay_theme")
            else:
                dpg.bind_item_theme("tp_panel_section_group", 0)

        for tag in _TP_PANEL_INTERACTIVE_TAGS:
            if dpg.does_item_exist(tag):
                dpg.configure_item(tag, enabled=not self._tp_locked)

        notice = "Tab TP locked: BTCA TP dang nam quyen dieu khien." if self._tp_locked else ""
        self._set_text_value("tp_pos_lock_notice", notice)
        self._apply_mode_state()

    def _on_check_time(self, _sender: Any, _app_data: Any) -> None:
        raw_input = str(dpg.get_value("tp_match_input") or "").strip()
        if not raw_input:
            self._on_time_check_result(
                {
                    "match_input": "",
                    "found": False,
                    "period": None,
                    "minutes_remaining": None,
                    "match_confidence": 0.0,
                    "polymarket_confirmed": False,
                    "polymarket_market_id": None,
                    "error": "Please enter a Polymarket link to check the remaining time",
                }
            )
            return

        if not is_supported_polymarket_link(raw_input):
            self._on_time_check_result(
                {
                    "match_input": raw_input,
                    "found": False,
                    "period": None,
                    "minutes_remaining": None,
                    "match_confidence": 0.0,
                    "polymarket_confirmed": False,
                    "polymarket_market_id": None,
                    "error": "Invalid link. Please enter a polymarket.com link",
                }
            )
            return

        dpg.configure_item(_TAG_TIME_CHECK_BTN, enabled=False, label="Checking...")
        dpg.configure_item(_TAG_TIME_CHECK_RESULT_BOX, show=False)
        if self._time_checker is None:
            self._on_time_check_result(
                {
                    "match_input": raw_input,
                    "found": False,
                    "period": None,
                    "minutes_remaining": None,
                    "match_confidence": 0.0,
                    "polymarket_confirmed": False,
                    "polymarket_market_id": None,
                    "error": "TimeChecker not available",
                }
            )
            return

        threading.Thread(
            target=self._run_time_check,
            args=(raw_input,),
            daemon=True,
            name="tp-time-check",
        ).start()

    def _run_time_check(self, match_input: str) -> None:
        try:
            checker = self._time_checker
            if checker is None:
                error_result = TimeCheckResult(
                    match_input=match_input,
                    found=False,
                    period=None,
                    minutes_remaining=None,
                    match_confidence=0.0,
                    polymarket_confirmed=False,
                    polymarket_market_id=None,
                    error="TimeChecker not available",
                )
                self._bus.publish("TP_TIME_CHECK_RESULT", asdict(error_result))
                return

            result = asyncio.run(checker.check(match_input))
            self._bus.publish("TP_TIME_CHECK_RESULT", asdict(result))
        except Exception as exc:
            error_result = TimeCheckResult(
                match_input=match_input,
                found=False,
                period=None,
                minutes_remaining=None,
                match_confidence=0.0,
                polymarket_confirmed=False,
                polymarket_market_id=None,
                error=f"Unexpected error: {exc}",
            )
            self._bus.publish("TP_TIME_CHECK_RESULT", asdict(error_result))

    def _on_time_check_result(self, payload: Any) -> None:
        if isinstance(payload, TimeCheckResult):
            data = payload
        else:
            raw = self._payload_dict(payload)
            elapsed_pct = self._to_float(raw.get("elapsed_pct"), default=None)
            data = TimeCheckResult(
                match_input=str(raw.get("match_input") or ""),
                found=bool(raw.get("found")),
                period=str(raw.get("period")).strip() if raw.get("period") else None,
                minutes_remaining=int(raw["minutes_remaining"]) if raw.get("minutes_remaining") is not None else None,
                match_confidence=float(raw.get("match_confidence") or 0.0),
                polymarket_confirmed=bool(raw.get("polymarket_confirmed")),
                polymarket_market_id=str(raw.get("polymarket_market_id")).strip()
                if raw.get("polymarket_market_id")
                else None,
                error=str(raw.get("error")).strip() if raw.get("error") else None,
                elapsed_pct=elapsed_pct,
                elapsed_pct_estimated=bool(raw.get("elapsed_pct_estimated")),
            )

        dpg.configure_item(_TAG_TIME_CHECK_BTN, enabled=True, label="Check Time Left")
        dpg.configure_item(_TAG_TIME_CHECK_RESULT_BOX, show=True)

        has_error = bool(data.error or not data.found)
        dpg.configure_item(_TAG_TIME_CHECK_PERIOD, show=not has_error)
        dpg.configure_item(_TAG_TIME_CHECK_MINUTES, show=not has_error)
        dpg.configure_item(_TAG_TIME_CHECK_CONFIDENCE, show=not has_error)

        if has_error:
            dpg.configure_item(_TAG_TIME_CHECK_ERROR, show=True)
            self._set_text_value(_TAG_TIME_CHECK_ERROR, f"WARNING: {data.error or 'No currently active match found'}")
            dpg.configure_item(_TAG_TIME_CHECK_ELAPSED, show=False)
            dpg.configure_item(_TAG_TIME_CHECK_WARN_EARLY, show=False)
            return

        dpg.configure_item(_TAG_TIME_CHECK_ERROR, show=False)
        self._set_text_value(_TAG_TIME_CHECK_PERIOD, f"Period: {data.period or 'N/A'}")
        minutes_text = "N/A" if data.minutes_remaining is None else f"{data.minutes_remaining} min"
        self._set_text_value(_TAG_TIME_CHECK_MINUTES, f"Minutes remaining: {minutes_text}")
        self._set_text_value(_TAG_TIME_CHECK_CONFIDENCE, f"Match confidence: {data.match_confidence:.0%}")

        if data.elapsed_pct is not None:
            elapsed_text = f"Elapsed: {data.elapsed_pct:.0%}"
            if data.elapsed_pct_estimated:
                elapsed_text += "  (est.)"
            self._set_text_value(_TAG_TIME_CHECK_ELAPSED, elapsed_text)
            dpg.configure_item(_TAG_TIME_CHECK_ELAPSED, show=True)

            if data.elapsed_pct < EARLY_MATCH_THRESHOLD:
                warning_text = "CAUTION: Match < 60% elapsed - not recommended to place orders"
                if data.elapsed_pct_estimated:
                    warning_text += " (estimated data)"
                self._set_text_value(_TAG_TIME_CHECK_WARN_EARLY, warning_text)
                dpg.configure_item(_TAG_TIME_CHECK_WARN_EARLY, show=True)
            else:
                dpg.configure_item(_TAG_TIME_CHECK_WARN_EARLY, show=False)
        else:
            dpg.configure_item(_TAG_TIME_CHECK_ELAPSED, show=False)
            dpg.configure_item(_TAG_TIME_CHECK_WARN_EARLY, show=False)

    def _on_control_status(self, _payload: Any) -> None:
        self._apply_mode_state()

    def _on_apply(self, *_args: object) -> None:
        config = self._proxy.apply_take_profit_positions_config(
            enabled=bool(dpg.get_value("tp_pos_enabled_input")),
            target_pct=float(dpg.get_value("tp_pos_target_pct_input")),
            slippage_pct=float(dpg.get_value("tp_pos_slippage_pct_input")),
            scan_interval_sec=int(dpg.get_value("tp_pos_interval_sec_input")),
            retry_max=int(dpg.get_value("tp_pos_retry_max_input")),
            retry_backoff_sec=float(dpg.get_value("tp_pos_retry_backoff_input")),
        )
        self._apply_config_to_controls(config)
        pushed = self._push_config_to_service(config)
        if pushed:
            self._append_log("Applied TP config and pushed to service.")
        else:
            self._append_log("Applied TP config locally.")

    def _on_start(self, *_args: object) -> None:
        if bool(settings.paper_mode):
            self._append_log("TP engine blocked: Paper Mode is ON.", level="warning")
            self._apply_mode_state()
            return
        self._on_apply()
        if self._set_service_enabled(True):
            self._append_log("TP engine start requested.")
            return
        self._append_log("TP engine unavailable: service is not ready.", level="warning")

    def _on_stop(self, *_args: object) -> None:
        if self._set_service_enabled(False):
            self._append_log("TP engine stop requested.")
            return
        self._append_log("TP engine unavailable: service is not ready.", level="warning")

    def _set_service_enabled(self, enabled: bool) -> bool:
        service = self._service
        if service is None:
            return False

        for name in ("set_enabled", "set_scan_enabled"):
            method = getattr(service, name, None)
            if callable(method):
                try:
                    method(bool(enabled))
                    return True
                except Exception as exc:
                    self._append_log(f"TP service {name} failed: {exc}", level="warning")
                    return False

        method_names = ("start", "start_engine") if enabled else ("stop", "stop_engine", "shutdown")
        for name in method_names:
            method = getattr(service, name, None)
            if callable(method):
                try:
                    method()
                    return True
                except Exception as exc:
                    self._append_log(f"TP service {name} failed: {exc}", level="warning")
                    return False
        return False

    def _push_config_to_service(self, config: dict[str, bool | float | int]) -> bool:
        service = self._service
        if service is None:
            return False

        payload: dict[str, Any] = {
            "enabled": bool(config["tp_pos_enabled"]),
            "target_pct": float(config["tp_pos_target_pct"]),
            "slippage_pct": float(config["tp_pos_slippage_pct"]),
            "scan_interval_sec": int(config["tp_pos_scan_interval_sec"]),
            "retry_max": int(config["tp_pos_retry_max"]),
            "retry_backoff_sec": float(config["tp_pos_retry_backoff_sec"]),
            "fast_scan_interval_ms": int(config.get("tp_pos_fast_scan_interval_ms", 250)),
            "degraded_alert_sec": float(config.get("tp_pos_degraded_alert_sec", 60.0)),
            "allow_stale_quote_close": bool(config.get("tp_pos_allow_stale_quote_close", True)),
        }
        for name in ("apply_config", "update_config", "set_config", "configure"):
            method = getattr(service, name, None)
            if not callable(method):
                continue
            try:
                method(payload)
                return True
            except TypeError:
                try:
                    method(**payload)
                    return True
                except Exception as exc:
                    self._append_log(f"TP service {name} failed: {exc}", level="warning")
                    return False
            except Exception as exc:
                self._append_log(f"TP service {name} failed: {exc}", level="warning")
                return False
        return False

    def _on_engine_status(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        if not data:
            return
        if isinstance(data.get("running"), bool):
            self._engine_state = "RUNNING" if data["running"] else "STOPPED"
        else:
            state = data.get("state", data.get("status", self._engine_state))
            self._engine_state = str(state).upper()
        reason = data.get("reason")
        if reason is not None:
            self._engine_reason = str(reason)
        pending_count = self._to_float(data.get("pending_count"), default=0.0)
        degraded_count = self._to_float(data.get("degraded_alert_count"), default=0.0)
        if pending_count and pending_count > 0:
            self._engine_reason = f"{self._engine_reason} | pending={int(pending_count)}"
        if degraded_count and degraded_count > 0:
            self._engine_reason = f"{self._engine_reason} | degraded={int(degraded_count)}"
        self._render_engine_status()
        self._apply_mode_state()

    def _on_positions_updated(self, payload: Any) -> None:
        rows: list[Any]
        if isinstance(payload, list):
            rows = cast(list[Any], payload)
        elif isinstance(payload, dict):
            payload_dict = cast(dict[str, Any], payload)
            candidate = payload_dict.get("positions", payload_dict.get("rows", []))
            if isinstance(candidate, list):
                rows = cast(list[Any], candidate)
            else:
                rows = []
        else:
            rows = []

        self._positions = [
            normalized
            for item in rows
            for normalized in [self._normalize_position_row(item)]
            if normalized is not None
        ]
        valid_row_ids = {str(row.get("_row_id", "")) for row in self._positions}
        self._expanded_rows.intersection_update(valid_row_ids)
        self._render_positions()

    def _on_toggle_detail(self, _sender: Any, _app_data: Any, user_data: Any) -> None:
        row_id = str(user_data or "").strip()
        if not row_id:
            return
        if row_id in self._expanded_rows:
            self._expanded_rows.remove(row_id)
        else:
            self._expanded_rows.add(row_id)
        self._render_positions()

    def _on_manual_close(self, _sender: Any, _app_data: Any, user_data: Any) -> None:
        row_id = str(user_data or "").strip()
        if not row_id:
            return
        service = self._service
        if service is None:
            self._append_log(f"Cannot close {row_id}: TP service unavailable.", level="warning")
            return
        trigger_method = getattr(service, "trigger_close", None)
        if not callable(trigger_method):
            self._append_log("Manual close not supported by current service.", level="warning")
            return
        token_id = next(
            (str(r.get("token_id") or "") for r in self._positions if str(r.get("_row_id", "")) == row_id),
            row_id,
        )
        if not token_id:
            self._append_log(f"Cannot close row {row_id}: no token_id available.", level="warning")
            return
        queued = trigger_method(token_id)
        if queued:
            self._append_log(f"Manual close queued for {token_id}.")
        else:
            self._append_log(f"Cannot close {token_id}: position not found in service.", level="warning")

    def _on_position_close_result(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        if not data:
            return
        success = bool(data.get("success"))
        market = str(data.get("market", data.get("market_id", "-")))
        action = str(data.get("action", data.get("last_action", "CLOSE")))
        error = str(data.get("error", data.get("last_error", ""))).strip()
        if success:
            self._append_log(f"{action} success for {market}.")
            return
        if error:
            self._append_log(f"{action} failed for {market}: {error}", level="warning")
            return
        self._append_log(f"{action} failed for {market}.", level="warning")

    def _on_position_triggered(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        if not data:
            return
        market = str(data.get("market", data.get("market_id", "-")))
        pnl_pct = self._to_float(data.get("pnl_pct"), default=None)
        threshold_pct = self._to_float(data.get("threshold_pct"), default=None)
        threshold_source = str(data.get("threshold_source") or "global").strip().lower()
        threshold_suffix = " OVERRIDE" if threshold_source == "override" else ""
        self._append_log(
            f"TRIGGER {market}: pnl={self._format_percent(pnl_pct)} threshold={self._format_percent(threshold_pct)}{threshold_suffix}"
        )

    def _on_log_line(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        if not data:
            return
        scope = str(data.get("scope") or "").strip().lower()
        if scope != "take_profit_position":
            return
        level = str(data.get("level") or "info").lower()
        message = str(data.get("message") or "").strip()
        if not message:
            return
        self._append_log(message, level=level, timestamp=data.get("timestamp"))

    def _sync_controls_from_settings(self) -> None:
        self._apply_config_to_controls(self._proxy.get_take_profit_positions_config())

    def _apply_config_to_controls(self, config: dict[str, bool | float | int]) -> None:
        if dpg.does_item_exist("tp_pos_enabled_input"):
            dpg.set_value("tp_pos_enabled_input", bool(config["tp_pos_enabled"]))
        if dpg.does_item_exist("tp_pos_target_pct_input"):
            dpg.set_value("tp_pos_target_pct_input", float(config["tp_pos_target_pct"]))
        if dpg.does_item_exist("tp_pos_slippage_pct_input"):
            dpg.set_value("tp_pos_slippage_pct_input", float(config["tp_pos_slippage_pct"]))
        if dpg.does_item_exist("tp_pos_interval_sec_input"):
            dpg.set_value("tp_pos_interval_sec_input", int(config["tp_pos_scan_interval_sec"]))
        if dpg.does_item_exist("tp_pos_retry_max_input"):
            dpg.set_value("tp_pos_retry_max_input", int(config["tp_pos_retry_max"]))
        if dpg.does_item_exist("tp_pos_retry_backoff_input"):
            dpg.set_value("tp_pos_retry_backoff_input", float(config["tp_pos_retry_backoff_sec"]))

    def _render_engine_status(self) -> None:
        self._set_text_value("tp_pos_engine_state", self._engine_state)
        self._set_text_color("tp_pos_engine_state", self._status_color(self._engine_state))
        self._set_text_value("tp_pos_engine_reason", self._engine_reason)

    def _apply_mode_state(self) -> None:
        if self._tp_locked:
            for tag in _TP_PANEL_INTERACTIVE_TAGS:
                if dpg.does_item_exist(tag):
                    dpg.configure_item(tag, enabled=False)
            self._set_text_value("tp_pos_mode_notice", "TP panel is locked by BTCA Auto TP ownership.")
            return

        service_ready = self._service is not None
        paper_mode = bool(settings.paper_mode)
        engine_running = str(self._engine_state).upper() == "RUNNING"

        # Fields that can be hot-reloaded while engine is running
        hotreload_enabled = not paper_mode
        # Fields that require stopping the engine to change (affect scan loop structure)
        restart_required_enabled = (not paper_mode) and (not engine_running)

        for tag in (
            "tp_pos_enabled_input",
            "tp_pos_target_pct_input",
            "tp_pos_slippage_pct_input",
            "tp_pos_apply_btn",
        ):
            if dpg.does_item_exist(tag):
                dpg.configure_item(tag, enabled=hotreload_enabled)

        for tag in (
            "tp_pos_interval_sec_input",
            "tp_pos_retry_max_input",
            "tp_pos_retry_backoff_input",
        ):
            if dpg.does_item_exist(tag):
                dpg.configure_item(tag, enabled=restart_required_enabled)

        if dpg.does_item_exist("tp_pos_start_btn"):
            dpg.configure_item("tp_pos_start_btn", enabled=restart_required_enabled and service_ready)
        if dpg.does_item_exist("tp_pos_stop_btn"):
            dpg.configure_item("tp_pos_stop_btn", enabled=(not paper_mode) and engine_running and service_ready)

        notice = ""
        if paper_mode:
            notice = "TP engine is disabled while Paper Mode is ON."
        elif engine_running:
            notice = "TP engine is RUNNING. Interval/Retry/Backoff locked - stop engine to change."
        elif not service_ready:
            notice = "TP engine service is unavailable. Waiting for backend hook."
        self._set_text_value("tp_pos_mode_notice", notice)

    def _render_positions(self) -> None:
        if not dpg.does_item_exist(_TABLE_TAG):
            return
        dpg.delete_item(_TABLE_TAG, children_only=True, slot=1)

        if not self._positions:
            with dpg.table_row(parent=_TABLE_TAG):
                dpg.add_text("No open positions")
                for _ in range(TABLE_COLUMNS - 1):
                    dpg.add_text("")
            return

        for row in self._positions:
            row_id = str(row.get("_row_id", ""))
            expanded = row_id in self._expanded_rows
            expand_icon = "v" if expanded else ">"
            trigger = str(row["will_trigger"])
            trigger_color = (220, 220, 220)
            if trigger == "YES":
                trigger_color = (123, 237, 159)
            elif trigger == "STALE":
                trigger_color = (255, 214, 10)
            elif trigger == "NO":
                trigger_color = (160, 160, 160)

            pnl_abs_color = self._pnl_color(self._to_float(row.get("_pnl_abs_value"), default=None))
            pnl_pct_color = self._pnl_color(self._to_float(row.get("_pnl_pct_value"), default=None))

            with dpg.table_row(parent=_TABLE_TAG):
                engine_running = str(self._engine_state).upper() == "RUNNING"
                close_tag = f"tp_pos_close_{row_id}"
                with dpg.group(horizontal=True):
                    dpg.add_button(
                        label=f"{expand_icon}##tp_pos_expand_{row_id}",
                        width=22,
                        callback=self._on_toggle_detail,
                        user_data=row_id,
                    )
                    dpg.add_button(
                        label=f"X##tp_pos_close_{row_id}",
                        tag=close_tag,
                        width=22,
                        callback=self._on_manual_close,
                        user_data=row_id,
                        enabled=engine_running,
                    )
                    dpg.bind_item_theme(close_tag, "tp_btn_theme_red")
                dpg.add_text(self._truncate_text(str(row["market"]), 56))
                dpg.add_text(row["outcome"])
                dpg.add_text(row["qty"])
                dpg.add_text(row["avg_entry"])
                dpg.add_text(row["cost"])
                dpg.add_text(row["current"])
                dpg.add_text(row["quote_age"])
                dpg.add_text(row["pnl_abs"], color=pnl_abs_color)
                dpg.add_text(row["pnl_pct"], color=pnl_pct_color)
                threshold_color = _OVERRIDE_THRESHOLD_COLOR if bool(row.get("has_override")) else (220, 220, 220)
                dpg.add_text(row["threshold"], color=threshold_color)
                dpg.add_text(trigger, color=trigger_color)
                dpg.add_text(row["last_action"])

            if expanded:
                detail_line_1, detail_line_2, detail_line_3 = self._build_detail_lines(row)
                token_id = str(row.get("token_id", "")).strip()
                input_tag = f"tp_override_input_{token_id}"
                dec_tag = f"tp_override_dec_btn_{token_id}"
                inc_tag = f"tp_override_inc_btn_{token_id}"
                set_tag = f"tp_override_set_btn_{token_id}"
                clear_tag = f"tp_override_clear_btn_{token_id}"
                with dpg.table_row(parent=_TABLE_TAG):
                    dpg.add_text("")
                    with dpg.group(horizontal=False):
                        dpg.add_text(detail_line_1, color=_MATRIX_TEXT_COLOR)
                        dpg.add_text(detail_line_2, color=_MATRIX_TEXT_COLOR)
                        dpg.add_text(detail_line_3, color=_MATRIX_TEXT_COLOR)
                        with dpg.group(horizontal=True):
                            dpg.add_text("TP Override %", color=(255, 214, 10))
                            default_target_pct = float(settings.tp_pos_target_pct)
                            override_default = float(row.get("override_input_default") or default_target_pct)
                            if dpg.does_item_exist(input_tag):
                                dpg.set_value(input_tag, override_default)
                            else:
                                _dpg_any.add_input_float(
                                    tag=input_tag,
                                    default_value=override_default,
                                    min_value=0.1,
                                    max_value=1000.0,
                                    min_clamped=True,
                                    max_clamped=True,
                                    width=88,
                                    step=0.0,
                                    format="%.1f",
                                )
                            dpg.bind_item_theme(input_tag, "tp_input_theme_dark")
                            dpg.add_spacer(width=2)
                            dpg.add_button(
                                label="+",
                                tag=inc_tag,
                                callback=self._on_adjust_row_tp_override,
                                user_data={"token_id": token_id, "input_tag": input_tag, "delta": 5.0},
                                width=28,
                            )
                            dpg.bind_item_theme(inc_tag, "tp_btn_theme_orange")
                            dpg.add_button(
                                label="-",
                                tag=dec_tag,
                                callback=self._on_adjust_row_tp_override,
                                user_data={"token_id": token_id, "input_tag": input_tag, "delta": -5.0},
                                width=28,
                            )
                            dpg.bind_item_theme(dec_tag, "tp_btn_theme_orange")
                            dpg.add_spacer(width=4)
                            dpg.add_button(
                                label="Set",
                                tag=set_tag,
                                callback=self._on_set_row_tp_override,
                                user_data={"token_id": token_id, "input_tag": input_tag},
                                width=56,
                            )
                            dpg.bind_item_theme(set_tag, "tp_btn_theme_orange")
                            dpg.add_button(
                                label="Clear",
                                tag=clear_tag,
                                callback=self._on_clear_row_tp_override,
                                user_data={"token_id": token_id, "input_tag": input_tag},
                                width=56,
                            )
                            dpg.bind_item_theme(clear_tag, "tp_btn_theme_orange")
                    for _ in range(TABLE_COLUMNS - 2):
                        dpg.add_text("")

    def _on_adjust_row_tp_override(self, _sender: Any, _app_data: Any, user_data: Any) -> None:
        data = self._payload_dict(user_data)
        token_id = str(data.get("token_id") or "").strip()
        input_tag = str(data.get("input_tag") or "").strip()
        delta = self._to_float(data.get("delta"), default=0.0) or 0.0
        if not token_id:
            self._append_log("Cannot adjust TP override: token_id missing.", level="warning")
            return
        if not input_tag or (not dpg.does_item_exist(input_tag)):
            self._append_log(f"Cannot adjust TP override for {token_id}: input field unavailable.", level="warning")
            return

        current_value = self._normalize_override_value(dpg.get_value(input_tag))
        if current_value is None:
            default_target_pct = float(settings.tp_pos_target_pct)
            global_default = self._to_float(
                self._proxy.get_take_profit_positions_config().get("tp_pos_target_pct"),
                default=default_target_pct,
            )
            current_value = float(global_default or default_target_pct)
        next_value = self._normalize_override_value(current_value + delta)
        if next_value is None:
            return
        dpg.set_value(input_tag, next_value)
        self._on_set_row_tp_override(_sender, _app_data, {"token_id": token_id, "input_tag": input_tag})

    def _on_set_row_tp_override(self, _sender: Any, _app_data: Any, user_data: Any) -> None:
        data = self._payload_dict(user_data)
        token_id = str(data.get("token_id") or "").strip()
        input_tag = str(data.get("input_tag") or "").strip()
        if not token_id:
            self._append_log("Cannot set TP override: token_id missing.", level="warning")
            return
        if not input_tag or (not dpg.does_item_exist(input_tag)):
            self._append_log(f"Cannot set TP override for {token_id}: input field unavailable.", level="warning")
            return

        raw_value = dpg.get_value(input_tag)
        normalized_value = self._normalize_override_value(raw_value)
        if normalized_value is None:
            self._append_log(
                f"Invalid TP override input for token={token_id}. Please enter a numeric value.",
                level="warning",
            )
            return
        dpg.set_value(input_tag, normalized_value)

        service = self._service
        if service is None:
            self._append_log(f"TP override service unavailable for token={token_id}.", level="warning")
            return

        set_method = getattr(service, "set_target_pct_override", None)
        if not callable(set_method):
            self._append_log("TP override is not supported by current service.", level="warning")
            return

        try:
            set_method(token_id, normalized_value)
        except Exception as exc:
            self._append_log(f"Failed to set TP override for token={token_id}: {exc}", level="warning")
            return

        self._append_log(f"Set TP override token={token_id} target={normalized_value:.2f}%")

    def _on_clear_row_tp_override(self, _sender: Any, _app_data: Any, user_data: Any) -> None:
        data = self._payload_dict(user_data)
        token_id = str(data.get("token_id") or "").strip()
        input_tag = str(data.get("input_tag") or "").strip()
        if not token_id:
            self._append_log("Cannot clear TP override: token_id missing.", level="warning")
            return

        service = self._service
        if service is None:
            self._append_log(f"TP override service unavailable for token={token_id}.", level="warning")
            return

        clear_method = getattr(service, "clear_target_pct_override", None)
        if not callable(clear_method):
            self._append_log("TP override is not supported by current service.", level="warning")
            return

        try:
            removed = bool(clear_method(token_id))
        except Exception as exc:
            self._append_log(f"Failed to clear TP override for token={token_id}: {exc}", level="warning")
            return

        if input_tag and dpg.does_item_exist(input_tag):
            default_target_pct = float(settings.tp_pos_target_pct)
            default_threshold = self._to_float(
                self._proxy.get_take_profit_positions_config().get("tp_pos_target_pct"),
                default=default_target_pct,
            )
            dpg.set_value(input_tag, float(default_threshold or default_target_pct))

        if removed:
            self._append_log(f"Cleared TP override for token={token_id}")
        else:
            self._append_log(f"No TP override found for token={token_id}", level="warning")

    def _render_logs(self) -> None:
        if not dpg.does_item_exist("tp_pos_log_container"):
            return
        dpg.delete_item("tp_pos_log_container", children_only=True)
        for text, color in self._logs:
            dpg.add_text(text, parent="tp_pos_log_container", color=color, wrap=0)
        _dpg_any.set_y_scroll("tp_pos_log_container", -1.0)

    def _append_log(self, message: str, *, level: str = "info", timestamp: Any = None) -> None:
        ts_value = timestamp if timestamp is not None else datetime.now(timezone.utc)
        ts_text = self._format_timestamp(ts_value)
        level_key = str(level or "info").lower()
        level_text = level_key.upper()
        color = _LOG_COLORS.get(level_key, _LOG_COLORS["info"])
        self._logs.append((f"{ts_text} [{level_text}] {message}", color))
        self._render_logs()

    def _normalize_position_row(self, payload: Any) -> dict[str, Any] | None:
        if hasattr(payload, "model_dump"):
            try:
                payload = payload.model_dump()  # type: ignore[call-arg]
            except Exception:
                return None
        if not isinstance(payload, dict):
            return None

        data = cast(dict[str, Any], payload)

        target = self._to_float(data.get("threshold_pct"), default=float(settings.tp_pos_target_pct))
        base_threshold_pct = self._to_float(data.get("base_threshold_pct"), default=float(settings.tp_pos_target_pct))
        override_threshold_pct = self._to_float(data.get("override_threshold_pct"), default=None)
        threshold_source = str(data.get("threshold_source") or "global").strip().lower()
        has_override = bool(data.get("has_override")) or (threshold_source == "override")
        quote_age = self._to_float(data.get("quote_age_sec", data.get("quote_age")), default=None)
        pnl_pct = self._to_float(data.get("pnl_pct"), default=None)
        will_trigger = data.get("will_trigger")
        stale = bool(data.get("is_stale")) or (quote_age is not None and quote_age > 10.0)
        trigger_text = self._normalize_trigger_text(will_trigger, pnl_pct=pnl_pct, target=target, stale=stale)
        pnl_abs = self._to_float(data.get("pnl_abs_usdc", data.get("pnl_usdc")), default=None)

        token_id = self._to_text(data.get("token_id"), "")
        threshold_text = self._format_percent(target)
        if has_override:
            threshold_text = f"{threshold_text} OVERRIDE"

        return {
            "_row_id": token_id
            or self._to_text(data.get("market", data.get("market_id")), "-")
            + ":"
            + self._to_text(data.get("outcome", data.get("side")), "-"),
            "token_id": token_id,
            "market": self._to_text(data.get("market", data.get("market_id", data.get("question"))), "-"),
            "outcome": self._to_text(data.get("outcome", data.get("side")), "-"),
            "qty": self._format_number(data.get("qty", data.get("net_qty", data.get("size"))), 4),
            "avg_entry": self._format_number(
                data.get("avg_entry", data.get("avg_entry_price", data.get("entry_price"))),
                4,
            ),
            "cost": self._format_number(data.get("cost_usdc", data.get("cost")), 2),
            "current": self._format_number(data.get("current_usdc", data.get("current")), 2),
            "quote_age": self._format_number(quote_age, 1),
            "pnl_abs": self._format_number(pnl_abs, 2),
            "pnl_pct": self._format_percent(pnl_pct),
            "_pnl_abs_value": pnl_abs,
            "_pnl_pct_value": pnl_pct,
            "threshold": threshold_text,
            "threshold_source": threshold_source,
            "has_override": has_override,
            "override_input_default": override_threshold_pct if override_threshold_pct is not None else base_threshold_pct,
            "will_trigger": trigger_text,
            "last_action": self._to_text(data.get("last_action", data.get("action")), "-"),
            "last_error": self._to_text(data.get("last_error", data.get("error")), ""),
            "updated_at": self._format_timestamp(data.get("updated_at", data.get("timestamp"))),
        }

    @staticmethod
    def _truncate_text(value: str, max_len: int) -> str:
        if len(value) <= max_len:
            return value
        return value[: max_len - 3] + "..."

    @staticmethod
    def _build_detail_lines(row: dict[str, Any]) -> tuple[str, str, str]:
        market_raw = str(row.get("market", "-")).strip() or "-"
        market_name, series_name = TakeProfitPositionsPanel._split_market_series(market_raw)
        last_error = str(row.get("last_error", "")).strip() or "-"
        updated_at = str(row.get("updated_at", "-")).strip() or "-"
        return (
            f"Market: {market_name}",
            f"Series: {series_name}",
            f"Last Error: {last_error} | Updated: {updated_at}",
        )

    @staticmethod
    def _split_market_series(market: str) -> tuple[str, str]:
        text = str(market or "").strip()
        if not text:
            return "-", "-"
        if " - " not in text:
            return text, "-"
        market_name, series_name = text.rsplit(" - ", 1)
        normalized_market = market_name.strip() or text
        normalized_series = series_name.strip() or "-"
        return normalized_market, normalized_series

    @staticmethod
    def _normalize_override_value(value: Any) -> float | None:
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            return None
        return max(0.1, min(parsed, 1000.0))

    @staticmethod
    def _normalize_trigger_text(value: Any, *, pnl_pct: float | None, target: float | None, stale: bool) -> str:
        if stale:
            return "STALE"
        if isinstance(value, bool):
            return "YES" if value else "NO"
        text = str(value or "").strip().upper()
        if text in {"YES", "NO", "STALE"}:
            return text
        if pnl_pct is None or target is None:
            return "NO"
        return "YES" if pnl_pct >= target else "NO"

    @staticmethod
    def _to_text(value: Any, default: str) -> str:
        text = str(value).strip() if value is not None else ""
        return text if text else default

    @staticmethod
    def _to_float(value: Any, *, default: float | None) -> float | None:
        if value is None:
            return default
        try:
            return float(value)
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _format_number(value: Any, precision: int) -> str:
        if value is None:
            return "-"
        try:
            return f"{float(value):.{precision}f}"
        except (TypeError, ValueError):
            return "-"

    @staticmethod
    def _format_percent(value: Any) -> str:
        if value is None:
            return "-"
        try:
            return f"{float(value):.2f}%"
        except (TypeError, ValueError):
            return "-"

    @staticmethod
    def _pnl_color(value: float | None) -> tuple[int, int, int]:
        if value is None:
            return (220, 220, 220)
        if value > 0:
            return (123, 237, 159)
        if value < 0:
            return (255, 107, 107)
        return (220, 220, 220)

