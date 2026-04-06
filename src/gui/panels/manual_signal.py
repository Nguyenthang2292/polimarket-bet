from __future__ import annotations

import asyncio
from dataclasses import asdict
import threading
from typing import Any, TYPE_CHECKING, cast

import structlog

import dearpygui.dearpygui as _dpg

from src.gui.event_bus import AppEventBus
from src.gui.panels.base import BasePanel
from src.manual_signal.models import TimeCheckResult
from src.manual_signal.polymarket_link import is_supported_polymarket_link
from src.manual_signal.time_checker import TimeChecker

if TYPE_CHECKING:
    from src.gui.models.control_proxy import ControlProxy


dpg: Any = _dpg
logger = structlog.get_logger()

_SOURCES: tuple[tuple[str, str, float], ...] = (
    ("grok", "Grok", 0.60),
    ("gemini", "Gemini Search", 0.20),
    ("serp", "SerpAPI + Gemini", 0.20),
)
_SOURCE_CARD_HEIGHT = 170
_SOURCE_STATUS_NEUTRAL = (170, 170, 170)
_SOURCE_STATUS_OK = (123, 237, 159)
_SOURCE_STATUS_ERROR = (247, 37, 133)
_SOURCE_CARD_THEME_NEUTRAL = "ms_source_card_theme_neutral"
_SOURCE_CARD_THEME_OK = "ms_source_card_theme_ok"
_SOURCE_CARD_THEME_ERROR = "ms_source_card_theme_error"
_RESULT_BOX_THEME = "ms_result_box_theme"
_SOURCE_CARD_BG = (34, 36, 43, 255)
_SOURCE_CARD_BORDER_NEUTRAL = (76, 82, 96, 255)
_SOURCE_CARD_BORDER_OK = (63, 196, 137, 255)
_SOURCE_CARD_BORDER_ERROR = (220, 72, 118, 255)
_RESULT_BOX_BG = (52, 52, 58, 255)
_RESULT_BOX_BORDER = (76, 82, 96, 255)
_ICHING_BOX_HEIGHT = 220
_RISK_BOX_HEIGHT = 84

_TAG_POLY_MARKET_LABEL = "ms_poly_market_label"
_TAG_POLY_ODDS_TEXT = "ms_poly_odds_text"
_TAG_POLY_WARNING_BOX = "ms_poly_warning_box"
_TAG_POLY_WARNING_TEXT = "ms_poly_warning_text"
_TAG_THREE_WAY_BANNER = "ms_poly_three_way_banner"

_TAG_LIVE_BETS_BTN = "ms_live_bets_btn"
_TAG_LIVE_BETS_SECTION = "ms_live_bets_section"
_TAG_LIVE_BETS_STATUS = "ms_live_bets_status"
_TAG_LIVE_BETS_LOG = "ms_live_bets_log"
_TAG_LIVE_BETS_LIST = "ms_live_bets_list"
_TAG_LIVE_BETS_MIN_ELAPSED_INPUT = "ms_live_bets_min_elapsed_pct_input"
_TAG_LIVE_BETS_MAX_ELAPSED_INPUT = "ms_live_bets_max_elapsed_pct_input"
_TAG_LIVE_BETS_MOMENTUM_ENABLED = "ms_live_bets_momentum_enabled"
_TAG_LIVE_BETS_MIN_MOMENTUM_INPUT = "ms_live_bets_min_momentum_pct_input"
_TAG_LIVE_BETS_MAX_MOMENTUM_INPUT = "ms_live_bets_max_momentum_pct_input"
_TAG_TIME_CHECK_BTN = "ms_time_check_btn"
_TAG_TIME_CHECK_RESULT_BOX = "ms_time_check_result_box"
_TAG_TIME_CHECK_PERIOD = "ms_time_check_period"
_TAG_TIME_CHECK_MINUTES = "ms_time_check_minutes"
_TAG_TIME_CHECK_CONFIDENCE = "ms_time_check_confidence"
_TAG_TIME_CHECK_ERROR = "ms_time_check_error"
_DEFAULT_LIVE_BETS_MIN_ELAPSED_PCT = 20.0
_DEFAULT_LIVE_BETS_MAX_ELAPSED_PCT = 60.0
_DEFAULT_LIVE_BETS_MIN_MOMENTUM_PCT = 30.0
_DEFAULT_LIVE_BETS_MAX_MOMENTUM_PCT = 60.0
_LIVE_VERIFIED_THEME_DEFAULT = "ms_live_verified_theme_default"
_LIVE_VERIFIED_THEME_GEMINI = "ms_live_verified_theme_gemini"
_LIVE_VERIFIED_THEME_SPORTRADAR = "ms_live_verified_theme_sportradar"


class ManualSignalPanel(BasePanel):
    def __init__(
        self,
        bus: AppEventBus,
        runner: Any,
        proxy: "ControlProxy | None" = None,
        scanner: Any | None = None,
        time_checker: TimeChecker | None = None,
    ) -> None:
        super().__init__(bus, tag="panel_manual_signal")
        self._runner = runner
        self._proxy = proxy
        self._scanner = scanner
        self._time_checker = time_checker
        self._subscriptions_bound = False
        self._live_session: dict[str, Any] | None = None
        self._bind_subscriptions()

    def build(self, visible: bool = True) -> None:
        self._ensure_source_card_themes()
        self._ensure_result_box_theme()
        self._ensure_button_theme()
        self._ensure_live_verification_themes()
        with dpg.child_window(tag=self._tag, show=visible, border=False):
            dpg.add_text("MANUAL SIGNAL", color=(123, 237, 159))
            dpg.add_separator()
            dpg.add_spacer(height=6)
            dpg.add_text("Enter Polymarket market link")
            with dpg.group(horizontal=True):
                dpg.add_input_text(
                    tag="ms_match_input",
                    width=560,
                    default_value="",
                    hint="https://polymarket.com/esports/dota-2/premier-series/dota2-l1ga-pi-2026-04-06",
                )
                dpg.add_button(label="Analyze", tag="ms_analyze_btn", callback=self._on_analyze, width=140)
                dpg.bind_item_theme("ms_analyze_btn", "ms_btn_theme_orange")
            dpg.add_text("", tag="ms_status_text", color=(160, 160, 160))

            with dpg.group():
                with dpg.table(
                    header_row=False,
                    policy=dpg.mvTable_SizingStretchProp,
                    borders_innerV=False,
                    borders_outerH=False,
                    borders_outerV=False,
                    borders_innerH=False,
                    row_background=False,
                    width=-1,
                ):
                    dpg.add_table_column(init_width_or_weight=0.42)
                    dpg.add_table_column(init_width_or_weight=0.34)
                    dpg.add_table_column(init_width_or_weight=0.26)
                    dpg.add_table_column(init_width_or_weight=0.34)
                    dpg.add_table_column(init_width_or_weight=0.26)

                    with dpg.table_row():
                        with dpg.table_cell():
                            dpg.add_button(
                                label="Find Live Bets",
                                tag=_TAG_LIVE_BETS_BTN,
                                callback=self._on_find_live_bets,
                                width=150,
                            )
                            dpg.bind_item_theme(_TAG_LIVE_BETS_BTN, "ms_btn_theme_orange")
                        with dpg.table_cell():
                            dpg.add_text("Min Elapsed %:")
                        with dpg.table_cell():
                            dpg.add_input_float(
                                tag=_TAG_LIVE_BETS_MIN_ELAPSED_INPUT,
                                default_value=_DEFAULT_LIVE_BETS_MIN_ELAPSED_PCT,
                                min_value=0.0,
                                max_value=100.0,
                                min_clamped=True,
                                max_clamped=True,
                                width=100,
                                step=0.0,
                                format="%.0f",
                            )
                        with dpg.table_cell():
                            dpg.add_text("Max Elapsed %:")
                        with dpg.table_cell():
                            dpg.add_input_float(
                                tag=_TAG_LIVE_BETS_MAX_ELAPSED_INPUT,
                                default_value=_DEFAULT_LIVE_BETS_MAX_ELAPSED_PCT,
                                min_value=0.0,
                                max_value=100.0,
                                min_clamped=True,
                                max_clamped=True,
                                width=100,
                                step=0.0,
                                format="%.0f",
                            )

                    with dpg.table_row():
                        with dpg.table_cell():
                            dpg.add_checkbox(
                                label="Using Momentum",
                                tag=_TAG_LIVE_BETS_MOMENTUM_ENABLED,
                                default_value=True,
                                callback=self._on_momentum_filter_toggle,
                            )
                        with dpg.table_cell():
                            dpg.add_text("Min Momentum %:")
                        with dpg.table_cell():
                            dpg.add_input_float(
                                tag=_TAG_LIVE_BETS_MIN_MOMENTUM_INPUT,
                                default_value=_DEFAULT_LIVE_BETS_MIN_MOMENTUM_PCT,
                                min_value=0.0,
                                max_value=100.0,
                                min_clamped=True,
                                max_clamped=True,
                                width=100,
                                step=0.0,
                                format="%.0f",
                            )
                        with dpg.table_cell():
                            dpg.add_text("Max Momentum %:")
                        with dpg.table_cell():
                            dpg.add_input_float(
                                tag=_TAG_LIVE_BETS_MAX_MOMENTUM_INPUT,
                                default_value=_DEFAULT_LIVE_BETS_MAX_MOMENTUM_PCT,
                                min_value=0.0,
                                max_value=100.0,
                                min_clamped=True,
                                max_clamped=True,
                                width=100,
                                step=0.0,
                                format="%.0f",
                            )
                self._set_momentum_inputs_enabled(self._is_momentum_filter_enabled())
                dpg.add_text("", tag=_TAG_LIVE_BETS_STATUS, color=(150, 150, 150))
                dpg.add_text("", tag=_TAG_LIVE_BETS_LOG, color=(120, 120, 120), wrap=640)
                with dpg.group(tag=_TAG_LIVE_BETS_SECTION, show=False):
                    dpg.add_text("Live bets (click to populate input):", color=(200, 200, 200))
                    with dpg.group(tag=_TAG_LIVE_BETS_LIST):
                        pass

            self._build_take_profit_section()
            self._build_time_check_section()

            dpg.add_spacer(height=10)
            dpg.add_separator()
            dpg.add_text("Weighted research sources", color=(255, 214, 10))
            with dpg.table(
                header_row=False,
                policy=dpg.mvTable_SizingStretchProp,
                borders_innerV=False,
                borders_outerH=False,
                borders_outerV=False,
                borders_innerH=False,
                row_background=False,
                width=-1,
            ):
                dpg.add_table_column(init_width_or_weight=1.0)
                dpg.add_table_column(init_width_or_weight=0.08)
                dpg.add_table_column(init_width_or_weight=1.0)
                dpg.add_table_column(init_width_or_weight=0.08)
                dpg.add_table_column(init_width_or_weight=1.0)
                with dpg.table_row():
                    for idx, (source, label, weight) in enumerate(_SOURCES):
                        with dpg.table_cell():
                            with dpg.child_window(
                                tag=f"ms_{source}_card",
                                border=True,
                                height=_SOURCE_CARD_HEIGHT,
                                no_scrollbar=True,
                            ):
                                dpg.add_text(f"{label} ({weight:.0%})", color=(76, 201, 240))
                                dpg.add_spacer(height=4)
                                dpg.add_separator()
                                dpg.add_spacer(height=8)
                                dpg.add_text("Winner: --", tag=f"ms_{source}_winner")
                                dpg.add_spacer(height=2)
                                dpg.add_text("Confidence: --", tag=f"ms_{source}_conf")
                                dpg.add_spacer(height=2)
                                dpg.add_text(
                                    "Status: --",
                                    tag=f"ms_{source}_status",
                                    color=_SOURCE_STATUS_NEUTRAL,
                                    wrap=260,
                                )
                            dpg.bind_item_theme(f"ms_{source}_card", _SOURCE_CARD_THEME_NEUTRAL)
                        if idx < len(_SOURCES) - 1:
                            with dpg.table_cell():
                                dpg.add_spacer(width=8)

            dpg.add_separator()
            dpg.add_text("Polymarket market", color=(255, 214, 10))
            dpg.add_text("Market: --", tag=_TAG_POLY_MARKET_LABEL)
            dpg.add_text("", tag=_TAG_POLY_ODDS_TEXT)
            with dpg.group(tag=_TAG_POLY_WARNING_BOX, show=False):
                dpg.add_text("", tag=_TAG_POLY_WARNING_TEXT, wrap=420)
            with dpg.group(tag=_TAG_THREE_WAY_BANNER, show=False):
                dpg.add_text(
                    "WARNING: 3-way market detected (includes Draw). Result quality may be lower.",
                    color=(255, 165, 0),
                    wrap=420,
                )

            dpg.add_separator()
            dpg.add_text("I-Ching confirmation", color=(255, 214, 10))
            dpg.add_text("Verdict: --", tag="ms_iching_verdict")
            with dpg.child_window(tag="ms_iching_interp_box", border=True, width=-1, height=_ICHING_BOX_HEIGHT):
                dpg.add_text("", tag="ms_iching_interp", wrap=400)
            dpg.bind_item_theme("ms_iching_interp_box", _RESULT_BOX_THEME)

            dpg.add_separator()
            dpg.add_text("Position sizing", color=(255, 214, 10))
            dpg.add_text("Balance: --", tag="ms_balance")
            dpg.add_text("Base stake: --", tag="ms_base_stake")
            dpg.add_text("Strategy: --", tag="ms_mg_strategy")
            dpg.add_text("Step: --", tag="ms_mg_step")
            dpg.add_text("Stake: --", tag="ms_mg_stake")
            with dpg.child_window(tag="ms_risk_warning_box", border=True, width=-1, height=_RISK_BOX_HEIGHT):
                dpg.add_text("", tag="ms_risk_warning", wrap=-1)
            dpg.bind_item_theme("ms_risk_warning_box", _RESULT_BOX_THEME)
            dpg.add_separator()
            dpg.add_text("CONCLUSION: --", tag="ms_conclusion", color=(123, 237, 159), wrap=-1)

        self._bind_subscriptions()
        self._reset_display()

    def _ensure_source_card_themes(self) -> None:
        if not dpg.does_item_exist(_SOURCE_CARD_THEME_NEUTRAL):
            with dpg.theme(tag=_SOURCE_CARD_THEME_NEUTRAL):
                with dpg.theme_component(dpg.mvChildWindow):
                    dpg.add_theme_color(dpg.mvThemeCol_ChildBg, _SOURCE_CARD_BG)
                    dpg.add_theme_color(dpg.mvThemeCol_Border, _SOURCE_CARD_BORDER_NEUTRAL)
        if not dpg.does_item_exist(_SOURCE_CARD_THEME_OK):
            with dpg.theme(tag=_SOURCE_CARD_THEME_OK):
                with dpg.theme_component(dpg.mvChildWindow):
                    dpg.add_theme_color(dpg.mvThemeCol_ChildBg, _SOURCE_CARD_BG)
                    dpg.add_theme_color(dpg.mvThemeCol_Border, _SOURCE_CARD_BORDER_OK)
        if not dpg.does_item_exist(_SOURCE_CARD_THEME_ERROR):
            with dpg.theme(tag=_SOURCE_CARD_THEME_ERROR):
                with dpg.theme_component(dpg.mvChildWindow):
                    dpg.add_theme_color(dpg.mvThemeCol_ChildBg, _SOURCE_CARD_BG)
                    dpg.add_theme_color(dpg.mvThemeCol_Border, _SOURCE_CARD_BORDER_ERROR)

    def _ensure_result_box_theme(self) -> None:
        if dpg.does_item_exist(_RESULT_BOX_THEME):
            return
        with dpg.theme(tag=_RESULT_BOX_THEME):
            with dpg.theme_component(dpg.mvChildWindow):
                dpg.add_theme_color(dpg.mvThemeCol_ChildBg, _RESULT_BOX_BG)
                dpg.add_theme_color(dpg.mvThemeCol_Border, _RESULT_BOX_BORDER)
                dpg.add_theme_style(dpg.mvStyleVar_WindowPadding, 10, 8)
                dpg.add_theme_style(dpg.mvStyleVar_ItemSpacing, 8, 4)

    def _ensure_button_theme(self) -> None:
        if dpg.does_item_exist("ms_btn_theme_orange"):
            return
        with dpg.theme(tag="ms_btn_theme_orange"):
            with dpg.theme_component(dpg.mvButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (255, 140, 0, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (255, 165, 0, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (200, 100, 0, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Text, (18, 18, 18, 255))
                dpg.add_theme_color(dpg.mvThemeCol_TextDisabled, (70, 70, 70, 255))

    def _ensure_live_verification_themes(self) -> None:
        def _create_theme(tag: str, text_color: tuple[int, int, int, int]) -> None:
            if dpg.does_item_exist(tag):
                return
            with dpg.theme(tag=tag):
                with dpg.theme_component(dpg.mvButton):
                    dpg.add_theme_color(dpg.mvThemeCol_Button, (56, 58, 66, 255))
                    dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (72, 74, 84, 255))
                    dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (88, 90, 100, 255))
                    dpg.add_theme_color(dpg.mvThemeCol_Text, text_color)

        _create_theme(_LIVE_VERIFIED_THEME_DEFAULT, (220, 220, 220, 255))
        _create_theme(_LIVE_VERIFIED_THEME_GEMINI, (76, 201, 240, 255))
        _create_theme(_LIVE_VERIFIED_THEME_SPORTRADAR, (123, 237, 159, 255))

    def _build_take_profit_section(self) -> None:
        dpg.add_separator()
        dpg.add_text("Take Profit", color=(123, 237, 159))

        with dpg.group(horizontal=True):
            dpg.add_checkbox(
                label="Enable",
                tag="ms_tp_enabled_toggle",
                default_value=False,
                callback=self._on_tp_enabled_toggle,
            )
            dpg.add_spacer(width=16)
            dpg.add_text("Target %:")
            dpg.add_input_float(
                tag="ms_tp_target_pct_input",
                default_value=10.0,
                min_value=0.1,
                max_value=1000.0,
                min_clamped=True,
                max_clamped=True,
                width=130,
                step=0.0,
                format="%.1f",
                callback=self._on_tp_target_pct_changed,
            )

        dpg.add_spacer(height=4)
        with dpg.group(horizontal=True):
            dpg.add_text("Baseline (USDC):")
            dpg.add_spacer(width=6)
            dpg.add_text("-", tag="ms_tp_baseline_display")
            dpg.add_spacer(width=20)
            dpg.add_text("Session PnL%:")
            dpg.add_spacer(width=6)
            dpg.add_text("-", tag="ms_tp_pnl_display")

    def _build_time_check_section(self) -> None:
        dpg.add_separator()
        dpg.add_button(
            label="Check Time Left",
            tag=_TAG_TIME_CHECK_BTN,
            callback=self._on_check_time,
            width=160,
        )
        dpg.bind_item_theme(_TAG_TIME_CHECK_BTN, "ms_btn_theme_orange")
        with dpg.group(tag=_TAG_TIME_CHECK_RESULT_BOX, show=False):
            dpg.add_spacer(height=6)
            with dpg.child_window(border=True, width=-1, height=90):
                dpg.add_text("Period: --", tag=_TAG_TIME_CHECK_PERIOD)
                dpg.add_text("Minutes remaining: --", tag=_TAG_TIME_CHECK_MINUTES)
                dpg.add_text("Match confidence: --", tag=_TAG_TIME_CHECK_CONFIDENCE)
                dpg.add_text(
                    "",
                    tag=_TAG_TIME_CHECK_ERROR,
                    color=(247, 37, 133),
                    show=False,
                    wrap=420,
                )

    @staticmethod
    def _source_card_theme_by_error(error: Any) -> str:
        if error:
            return _SOURCE_CARD_THEME_ERROR
        return _SOURCE_CARD_THEME_OK

    def _bind_subscriptions(self) -> None:
        if self._subscriptions_bound:
            return
        self._bus.subscribe("MANUAL_SIGNAL_STARTED", self._on_started)
        self._bus.subscribe("MANUAL_SIGNAL_SOURCE_DONE", self._on_source_done)
        self._bus.subscribe("MANUAL_SIGNAL_PREDICTION", self._on_prediction)
        self._bus.subscribe("MANUAL_SIGNAL_ICHING", self._on_iching)
        self._bus.subscribe("MANUAL_SIGNAL_SIZING", self._on_sizing)
        self._bus.subscribe("MANUAL_SIGNAL_MARKET_LOOKUP", self._on_market_lookup)
        self._bus.subscribe("MANUAL_SIGNAL_LIVE_SCAN_RESULT", self._on_live_scan_result)
        self._bus.subscribe("MANUAL_SIGNAL_TIME_CHECK_RESULT", self._on_time_check_result)
        self._bus.subscribe("MANUAL_SIGNAL_COMPLETE", self._on_complete)
        self._bus.subscribe("MANUAL_SIGNAL_ERROR", self._on_error)
        self._bus.subscribe("DATA_UPDATED", self._on_data_updated)
        self._subscriptions_bound = True

    def _on_analyze(self, _sender: Any, _app_data: Any) -> None:
        raw_input = str(dpg.get_value("ms_match_input") or "").strip()
        if not raw_input:
            self._set_text_value("ms_status_text", "Please enter a Polymarket link")
            return
        if not is_supported_polymarket_link(raw_input):
            self._set_text_value(
                "ms_status_text",
                "Please enter a valid polymarket.com market link",
            )
            return
        is_running = getattr(self._runner, "is_running", None)
        if callable(is_running) and bool(is_running()):
            self._set_text_value("ms_status_text", "Analysis already running...")
            return
        self._reset_display(reset_live_bets=False)
        self._set_text_value("ms_status_text", "Analyzing...")
        dpg.configure_item("ms_analyze_btn", enabled=False)
        try:
            started = self._runner.run_in_thread(raw_input)
            if started is False:
                self._set_text_value("ms_status_text", "Analysis already running...")
                dpg.configure_item("ms_analyze_btn", enabled=True)
        except Exception as exc:
            self._set_text_value("ms_status_text", f"Error: {exc}")
            dpg.configure_item("ms_analyze_btn", enabled=True)

    def _on_check_time(self, _sender: Any, _app_data: Any) -> None:
        raw_input = str(dpg.get_value("ms_match_input") or "").strip()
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
                    "error": "Vui long nhap link Polymarket de kiem tra thoi gian",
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
                    "error": "Link khong hop le. Vui long nhap link polymarket.com",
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
            name="manual-signal-time-check",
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
                self._bus.publish("MANUAL_SIGNAL_TIME_CHECK_RESULT", asdict(error_result))
                return

            loop: asyncio.AbstractEventLoop | None = None
            if hasattr(self._runner, "ensure_event_loop"):
                try:
                    loop = self._runner.ensure_event_loop()
                except Exception:
                    loop = None

            if loop is not None and not loop.is_closed():
                future = asyncio.run_coroutine_threadsafe(checker.check(match_input), loop)
                result = future.result(timeout=75.0)
            else:
                result = asyncio.run(checker.check(match_input))
            self._bus.publish("MANUAL_SIGNAL_TIME_CHECK_RESULT", asdict(result))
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
            self._bus.publish("MANUAL_SIGNAL_TIME_CHECK_RESULT", asdict(error_result))

    def _on_time_check_result(self, payload: Any) -> None:
        if isinstance(payload, TimeCheckResult):
            data = payload
        else:
            raw = self._payload_dict(payload)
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
            )

        dpg.configure_item(_TAG_TIME_CHECK_BTN, enabled=True, label="Check Time Left")
        dpg.configure_item(_TAG_TIME_CHECK_RESULT_BOX, show=True)

        has_error = bool(data.error or not data.found)
        dpg.configure_item(_TAG_TIME_CHECK_PERIOD, show=not has_error)
        dpg.configure_item(_TAG_TIME_CHECK_MINUTES, show=not has_error)
        dpg.configure_item(_TAG_TIME_CHECK_CONFIDENCE, show=not has_error)

        if has_error:
            dpg.configure_item(_TAG_TIME_CHECK_ERROR, show=True)
            self._set_text_value(_TAG_TIME_CHECK_ERROR, f"WARNING: {data.error or 'Khong tim thay tran dau dang dien ra'}")
            return

        dpg.configure_item(_TAG_TIME_CHECK_ERROR, show=False)
        self._set_text_value(_TAG_TIME_CHECK_PERIOD, f"Period: {data.period or 'N/A'}")
        minutes_text = "N/A" if data.minutes_remaining is None else f"{data.minutes_remaining} min"
        self._set_text_value(_TAG_TIME_CHECK_MINUTES, f"Minutes remaining: {minutes_text}")
        self._set_text_value(_TAG_TIME_CHECK_CONFIDENCE, f"Match confidence: {data.match_confidence:.0%}")

    def _on_momentum_filter_toggle(self, _sender: Any, app_data: Any) -> None:
        enabled = bool(app_data) if isinstance(app_data, bool) else self._is_momentum_filter_enabled()
        self._set_momentum_inputs_enabled(enabled)

    def _is_momentum_filter_enabled(self) -> bool:
        raw = dpg.get_value(_TAG_LIVE_BETS_MOMENTUM_ENABLED)
        if isinstance(raw, bool):
            return raw
        if raw is None:
            return True
        if isinstance(raw, (int, float)):
            return bool(raw)
        return str(raw).strip().lower() not in {"0", "false", "off", "no"}

    def _set_momentum_inputs_enabled(self, enabled: bool) -> None:
        dpg.configure_item(_TAG_LIVE_BETS_MIN_MOMENTUM_INPUT, enabled=enabled)
        dpg.configure_item(_TAG_LIVE_BETS_MAX_MOMENTUM_INPUT, enabled=enabled)

    def _on_find_live_bets(self, _sender: Any = None, _app_data: Any = None, _user_data: Any = None) -> None:
        min_elapsed_pct, max_elapsed_pct, min_momentum, max_momentum, momentum_enabled = self._read_live_scan_thresholds()
        dpg.configure_item(_TAG_LIVE_BETS_BTN, enabled=False)
        self._set_text_value(_TAG_LIVE_BETS_STATUS, "Scanning live markets...")
        if momentum_enabled:
            filter_text = (
                f"Filters: binary market, elapsed in [{min_elapsed_pct:.0%}, {max_elapsed_pct:.0%}], "
                f"momentum in [{min_momentum:.0%}, {max_momentum:.0%}]"
            )
        else:
            filter_text = (
                f"Filters: binary market, elapsed in [{min_elapsed_pct:.0%}, {max_elapsed_pct:.0%}], "
                "momentum disabled"
            )
        self._set_text_value(
            _TAG_LIVE_BETS_LOG,
            filter_text,
        )
        dpg.configure_item(_TAG_LIVE_BETS_SECTION, show=False)
        self._bus.publish("MANUAL_SIGNAL_LIVE_SCAN_STARTED", None)
        logger.info(
            "manual_signal.live_scan_started",
            has_scanner=self._scanner is not None,
            min_elapsed_pct=min_elapsed_pct,
            max_elapsed_pct=max_elapsed_pct,
            min_momentum=min_momentum,
            max_momentum=max_momentum,
            momentum_enabled=momentum_enabled,
        )

        thread = threading.Thread(
            target=self._run_live_scan,
            kwargs={
                "min_elapsed_pct": min_elapsed_pct,
                "max_elapsed_pct": max_elapsed_pct,
                "min_momentum": min_momentum,
                "max_momentum": max_momentum,
            },
            daemon=True,
            name="manual-signal-live-scan",
        )
        thread.start()

    @staticmethod
    def _normalize_live_scan_threshold(raw: Any, default_pct: float) -> float:
        try:
            pct_value = float(raw)
        except (TypeError, ValueError):
            pct_value = default_pct
        pct_value = max(0.0, min(100.0, pct_value))
        return pct_value / 100.0

    def _read_live_scan_thresholds(self) -> tuple[float, float, float, float, bool]:
        min_elapsed_raw = dpg.get_value(_TAG_LIVE_BETS_MIN_ELAPSED_INPUT)
        max_elapsed_raw = dpg.get_value(_TAG_LIVE_BETS_MAX_ELAPSED_INPUT)
        min_momentum_raw = dpg.get_value(_TAG_LIVE_BETS_MIN_MOMENTUM_INPUT)
        max_momentum_raw = dpg.get_value(_TAG_LIVE_BETS_MAX_MOMENTUM_INPUT)
        momentum_enabled = self._is_momentum_filter_enabled()
        min_elapsed_pct = self._normalize_live_scan_threshold(min_elapsed_raw, _DEFAULT_LIVE_BETS_MIN_ELAPSED_PCT)
        max_elapsed_pct = self._normalize_live_scan_threshold(max_elapsed_raw, _DEFAULT_LIVE_BETS_MAX_ELAPSED_PCT)
        min_momentum_pct = self._normalize_live_scan_threshold(
            min_momentum_raw,
            _DEFAULT_LIVE_BETS_MIN_MOMENTUM_PCT,
        )
        max_momentum_pct = self._normalize_live_scan_threshold(
            max_momentum_raw,
            _DEFAULT_LIVE_BETS_MAX_MOMENTUM_PCT,
        )
        if min_elapsed_pct > max_elapsed_pct:
            min_elapsed_pct, max_elapsed_pct = max_elapsed_pct, min_elapsed_pct
        if min_momentum_pct > max_momentum_pct:
            min_momentum_pct, max_momentum_pct = max_momentum_pct, min_momentum_pct
        dpg.set_value(_TAG_LIVE_BETS_MIN_ELAPSED_INPUT, min_elapsed_pct * 100.0)
        dpg.set_value(_TAG_LIVE_BETS_MAX_ELAPSED_INPUT, max_elapsed_pct * 100.0)
        dpg.set_value(_TAG_LIVE_BETS_MIN_MOMENTUM_INPUT, min_momentum_pct * 100.0)
        dpg.set_value(_TAG_LIVE_BETS_MAX_MOMENTUM_INPUT, max_momentum_pct * 100.0)
        self._set_momentum_inputs_enabled(momentum_enabled)
        if not momentum_enabled:
            min_momentum_pct = 0.0
            max_momentum_pct = 1.0
        return min_elapsed_pct, max_elapsed_pct, min_momentum_pct, max_momentum_pct, momentum_enabled

    def _run_live_scan(
        self,
        min_elapsed_pct: float = 0.20,
        max_elapsed_pct: float = 0.60,
        min_momentum: float = 0.30,
        max_momentum: float = 0.60,
    ) -> None:
        try:
            if self._scanner is None:
                payload: dict[str, Any] = {
                    "candidates": [],
                    "diagnostics": {
                        "fetch_error": "Live scanner is not configured",
                    },
                }
                self._bus.publish("MANUAL_SIGNAL_LIVE_SCAN_RESULT", payload)
                return

            results: list[Any]
            diagnostics: dict[str, Any]
            if hasattr(self._scanner, "scan_with_diagnostics"):
                scan_result = asyncio.run(
                    self._scanner.scan_with_diagnostics(
                        min_elapsed_pct=min_elapsed_pct,
                        max_elapsed_pct=max_elapsed_pct,
                        min_momentum=min_momentum,
                        max_momentum=max_momentum,
                    )
                )
                scan_tuple: tuple[Any, ...] = cast(tuple[Any, ...], scan_result) if isinstance(scan_result, tuple) else ()
                if len(scan_tuple) == 2:
                    raw_results = scan_tuple[0]
                    raw_diagnostics = scan_tuple[1]
                    results = cast(list[Any], raw_results) if isinstance(raw_results, list) else []
                    diagnostics = cast(dict[str, Any], raw_diagnostics) if isinstance(raw_diagnostics, dict) else {}
                else:
                    results = []
                    diagnostics = {"fetch_error": "Live scanner returned invalid diagnostics payload"}
            else:
                scan_results = asyncio.run(
                    self._scanner.scan(
                        min_elapsed_pct=min_elapsed_pct,
                        max_elapsed_pct=max_elapsed_pct,
                        min_momentum=min_momentum,
                        max_momentum=max_momentum,
                    )
                )
                results = cast(list[Any], scan_results) if isinstance(scan_results, list) else []
                diagnostics = {
                    "fetched": None,
                    "binary": None,
                    "elapsed_pass": None,
                    "momentum_pass": None,
                    "returned": len(results),
                    "min_elapsed_pct": min_elapsed_pct,
                    "max_elapsed_pct": max_elapsed_pct,
                    "min_momentum": min_momentum,
                    "max_momentum": max_momentum,
                    "fetch_error": None,
                }

            logger.info(
                "manual_signal.live_scan_finished",
                returned=len(results),
                diagnostics=diagnostics,
            )
            self._bus.publish(
                "MANUAL_SIGNAL_LIVE_SCAN_RESULT",
                {
                    "candidates": results,
                    "diagnostics": diagnostics,
                },
            )
        except Exception as exc:
            logger.warning("manual_signal.live_scan_failed", error=f"{type(exc).__name__}: {exc}")
            self._bus.publish(
                "MANUAL_SIGNAL_LIVE_SCAN_RESULT",
                {
                    "candidates": [],
                    "diagnostics": {
                        "fetch_error": f"{type(exc).__name__}: {exc}",
                    },
                },
            )

    def _on_started(self, payload: dict[str, Any] | None) -> None:
        data = self._payload_dict(payload)
        match_raw = str(data.get("match_raw") or "")
        self._set_text_value("ms_status_text", f"Analyzing: {match_raw}")
        dpg.configure_item("ms_analyze_btn", enabled=False)

    def _on_source_done(self, payload: dict[str, Any] | None) -> None:
        data = self._payload_dict(payload)
        source = str(data.get("source") or "").lower()
        winner = data.get("winner") or "--"
        confidence = data.get("confidence")
        error = data.get("error")
        if source not in {"grok", "gemini", "serp"}:
            return
        self._set_text_value(f"ms_{source}_winner", f"Winner: {winner}")
        if isinstance(confidence, float):
            conf_text = f"{confidence:.0%}"
        else:
            conf_text = "--"
        self._set_text_value(f"ms_{source}_conf", f"Confidence: {conf_text}")
        status_text = f"ERROR: {error}" if error else "OK"
        self._set_text_value(f"ms_{source}_status", status_text)
        self._set_text_color(
            f"ms_{source}_status",
            _SOURCE_STATUS_ERROR if error else _SOURCE_STATUS_OK,
        )
        card_tag = f"ms_{source}_card"
        if dpg.does_item_exist(card_tag):
            dpg.bind_item_theme(card_tag, self._source_card_theme_by_error(error))

    def _on_prediction(self, payload: dict[str, Any] | None) -> None:
        data = self._payload_dict(payload)
        team = data.get("recommended_team", "--")
        score = data.get("weighted_score", 0.0)
        agreement = data.get("sources_agreement", "--")
        if isinstance(score, float):
            score_text = f"{score:.0%}"
        else:
            score_text = "--"
        self._set_text_value("ms_conclusion", f"Prediction: {team} ({score_text}) | {agreement}")

    def _on_market_lookup(self, payload: dict[str, Any] | None) -> None:
        data = self._payload_dict(payload)
        market_id = data.get("market_id")
        market_question = data.get("market_question")
        market_type = data.get("market_type")
        home_odds = data.get("home_odds")
        odds_filter = str(data.get("odds_filter") or "")
        warning = data.get("warning")

        if not market_id:
            self._set_text_value(_TAG_POLY_MARKET_LABEL, "Market: not found")
            self._set_text_value(_TAG_POLY_ODDS_TEXT, "")
            dpg.configure_item(_TAG_POLY_WARNING_BOX, show=False)
            dpg.configure_item(_TAG_THREE_WAY_BANNER, show=False)
            return

        self._set_text_value(_TAG_POLY_MARKET_LABEL, f"Market: {market_question or market_id}")

        filter_colors = {
            "PASS": (0, 200, 0),
            "CAUTION": (255, 200, 0),
            "BLOCK": (220, 50, 50),
        }
        color = filter_colors.get(odds_filter, (200, 200, 200))
        odds_pct = "N/A"
        if isinstance(home_odds, (float, int)):
            odds_pct = f"{float(home_odds):.0%}"
        self._set_text_value(_TAG_POLY_ODDS_TEXT, f"Odds: {odds_pct} -> {odds_filter or 'N/A'}")
        self._set_text_color(_TAG_POLY_ODDS_TEXT, color)

        if warning:
            self._set_text_value(_TAG_POLY_WARNING_TEXT, str(warning))
            dpg.configure_item(_TAG_POLY_WARNING_BOX, show=True)
        else:
            self._set_text_value(_TAG_POLY_WARNING_TEXT, "")
            dpg.configure_item(_TAG_POLY_WARNING_BOX, show=False)

        dpg.configure_item(_TAG_THREE_WAY_BANNER, show=(market_type == "three_way"))

    @staticmethod
    def _candidate_to_dict(candidate: Any) -> dict[str, Any]:
        if isinstance(candidate, dict):
            return cast(dict[str, Any], candidate)
        fields = (
            "market_id",
            "question",
            "home_team",
            "away_team",
            "sport",
            "home_odds",
            "away_odds",
            "leading_team",
            "leading_odds",
            "elapsed_pct",
            "liquidity",
        )
        return {field: getattr(candidate, field, None) for field in fields}

    @staticmethod
    def _extract_live_scan_payload(payload: Any) -> tuple[list[Any], dict[str, Any]]:
        if isinstance(payload, list):
            return cast(list[Any], payload), {}
        if isinstance(payload, dict):
            payload_dict = cast(dict[str, Any], payload)
            candidates_raw = payload_dict.get("candidates")
            diagnostics_raw = payload_dict.get("diagnostics")
            candidates = cast(list[Any], candidates_raw) if isinstance(candidates_raw, list) else []
            diagnostics = cast(dict[str, Any], diagnostics_raw) if isinstance(diagnostics_raw, dict) else {}
            return candidates, diagnostics
        return [], {}

    @staticmethod
    def _format_live_scan_diagnostics(diagnostics: dict[str, Any]) -> str:
        if not diagnostics:
            return ""

        fetch_error = diagnostics.get("fetch_error")
        if fetch_error:
            return f"error={fetch_error}"

        external_error = diagnostics.get("external_error")
        if external_error:
            return f"external_error={external_error}"

        parts: list[str] = []
        for key, label in (
            ("fetched", "fetched"),
            ("binary", "binary"),
            ("elapsed_pass", "in_window"),
            ("too_late", "too_late"),
            ("too_certain", "too_certain"),
            ("too_high_momentum", "too_high_momentum"),
            ("momentum_pass", "momentum_pass"),
            ("no_matchup", "no_matchup"),
            ("non_match_winner", "non_match_winner"),
            ("external_checked", "external_checked"),
            ("external_live", "external_live"),
            ("external_not_live", "external_not_live"),
            ("external_unverified", "external_unverified"),
            ("returned", "returned"),
        ):
            value = diagnostics.get(key)
            if isinstance(value, int):
                parts.append(f"{label}={value}")

        external_provider = diagnostics.get("external_provider")
        if isinstance(external_provider, str) and external_provider:
            parts.append(f"external_provider={external_provider}")

        source_map = diagnostics.get("external_source_by_market")
        if isinstance(source_map, dict) and source_map:
            source_map_typed = cast(dict[str, Any], source_map)
            counts: dict[str, int] = {}
            for source in source_map_typed.values():
                source_name = str(source or "").strip()
                if not source_name:
                    continue
                counts[source_name] = counts.get(source_name, 0) + 1
            if counts:
                summary = ",".join(f"{name}:{counts[name]}" for name in sorted(counts))
                parts.append(f"source_breakdown={summary}")

        min_elapsed = diagnostics.get("min_elapsed_pct")
        if isinstance(min_elapsed, (float, int)):
            parts.append(f"min_elapsed={float(min_elapsed):.0%}")

        max_elapsed = diagnostics.get("max_elapsed_pct")
        if isinstance(max_elapsed, (float, int)):
            parts.append(f"max_elapsed={float(max_elapsed):.0%}")

        min_momentum = diagnostics.get("min_momentum")
        if isinstance(min_momentum, (float, int)):
            parts.append(f"min_momentum={float(min_momentum):.0%}")

        max_momentum = diagnostics.get("max_momentum")
        if isinstance(max_momentum, (float, int)):
            parts.append(f"max_momentum={float(max_momentum):.0%}")

        return " | ".join(parts)

    @staticmethod
    def _resolve_live_verification_source(candidate_data: dict[str, Any], diagnostics: dict[str, Any]) -> str | None:
        market_id = str(candidate_data.get("market_id") or "").strip()
        source_map = diagnostics.get("external_source_by_market")
        if market_id and isinstance(source_map, dict):
            source_map_typed = cast(dict[str, Any], source_map)
            source = source_map_typed.get(market_id)
            if source:
                source_text = str(source).strip()
                if source_text:
                    return source_text

        provider = diagnostics.get("external_provider")
        if isinstance(provider, str):
            provider_text = provider.strip()
            if provider_text and "->" not in provider_text:
                return provider_text
        return None

    @staticmethod
    def _build_live_bet_label(
        *,
        sport: str,
        market_id: str,
        teams_label: str,
        momentum_label: str,
        elapsed_pct: float,
        verification_source: str | None,
    ) -> str:
        label = (
            f"[{sport} #{market_id}] {teams_label} | "
            f"{momentum_label} ({elapsed_pct:.0%} elapsed)"
        )
        if verification_source:
            label += f" | verified: {verification_source}"
        return label

    @staticmethod
    def _format_live_verification_details(candidates_raw: list[Any], diagnostics: dict[str, Any]) -> str:
        source_map = diagnostics.get("external_source_by_market")
        if not isinstance(source_map, dict) or not source_map:
            return ""
        source_map_typed = cast(dict[str, Any], source_map)

        by_source: dict[str, list[str]] = {}
        for candidate in candidates_raw:
            data = ManualSignalPanel._candidate_to_dict(candidate)
            market_id = str(data.get("market_id") or "").strip()
            if not market_id:
                continue
            source = str(source_map_typed.get(market_id) or "unknown").strip() or "unknown"
            question = str(data.get("question") or "").strip()
            entry = f"{market_id}: {question}" if question else market_id
            by_source.setdefault(source, []).append(entry)

        if not by_source:
            return ""

        chunks: list[str] = []
        for source in sorted(by_source):
            chunks.append(f"{source} -> {' ; '.join(by_source[source])}")
        return "verified_markets: " + " | ".join(chunks)

    @staticmethod
    def _verification_source_theme(verification_source: str | None) -> str:
        if not verification_source:
            return _LIVE_VERIFIED_THEME_DEFAULT
        source = verification_source.strip().lower()
        if source == "gemini_search":
            return _LIVE_VERIFIED_THEME_GEMINI
        if source == "sportradar":
            return _LIVE_VERIFIED_THEME_SPORTRADAR
        return _LIVE_VERIFIED_THEME_DEFAULT

    def _on_live_scan_result(self, payload: Any) -> None:
        dpg.configure_item(_TAG_LIVE_BETS_BTN, enabled=True)

        if hasattr(dpg, "delete_item") and dpg.does_item_exist(_TAG_LIVE_BETS_LIST):
            dpg.delete_item(_TAG_LIVE_BETS_LIST, children_only=True)

        candidates_raw, diagnostics = self._extract_live_scan_payload(payload)
        diagnostics_text = self._format_live_scan_diagnostics(diagnostics)

        if not candidates_raw:
            if diagnostics.get("fetch_error") or diagnostics.get("external_error"):
                self._set_text_value(_TAG_LIVE_BETS_STATUS, "Live scan failed")
            else:
                self._set_text_value(_TAG_LIVE_BETS_STATUS, "No suitable live bets found")
            self._set_text_value(_TAG_LIVE_BETS_LOG, diagnostics_text)
            logger.info("manual_signal.live_scan_no_results", diagnostics=diagnostics)
            dpg.configure_item(_TAG_LIVE_BETS_SECTION, show=False)
            return

        self._set_text_value(_TAG_LIVE_BETS_STATUS, f"Found {len(candidates_raw)} live bets")
        verification_details = self._format_live_verification_details(candidates_raw, diagnostics)
        if diagnostics_text and verification_details:
            log_text = f"{diagnostics_text}\n{verification_details}"
        else:
            log_text = diagnostics_text or verification_details
        self._set_text_value(_TAG_LIVE_BETS_LOG, log_text)
        logger.info("manual_signal.live_scan_results", count=len(candidates_raw), diagnostics=diagnostics)
        dpg.configure_item(_TAG_LIVE_BETS_SECTION, show=True)

        for idx, candidate in enumerate(candidates_raw):
            data = self._candidate_to_dict(candidate)
            market_id = str(data.get("market_id") or "").strip() or "unknown"
            sport = str(data.get("sport") or "-").upper()
            home = str(data.get("home_team") or "Home")
            away = str(data.get("away_team") or "Away")
            leading_team = str(data.get("leading_team") or "-")
            leading_odds = float(data.get("leading_odds") or 0.0)
            elapsed_pct = float(data.get("elapsed_pct") or 0.0)

            # Use question text as fallback when team parsing returned generic placeholders
            question_text = str(data.get("question") or "").strip()
            has_real_teams = (
                home not in ("YES", "NO", "Home") and away not in ("YES", "NO", "Away")
            )
            match_input_text = f"https://polymarket.com/?market_id={market_id}"

            if has_real_teams:
                teams_label = f"{home} vs {away}"
                momentum_label = f"{leading_team} {leading_odds:.0%}"
            elif question_text:
                short_q = question_text[:55] + ("…" if len(question_text) > 55 else "")
                teams_label = short_q
                momentum_label = f"{leading_odds:.0%}"
            else:
                teams_label = "YES vs NO"
                momentum_label = f"{leading_odds:.0%}"

            verification_source = self._resolve_live_verification_source(data, diagnostics)
            label = self._build_live_bet_label(
                sport=sport,
                market_id=market_id,
                teams_label=teams_label,
                momentum_label=momentum_label,
                elapsed_pct=elapsed_pct,
                verification_source=verification_source,
            )
            button_tag = f"ms_live_bet_row_{idx}"
            popup_tag  = f"ms_live_bet_ctx_{idx}"
            if hasattr(dpg, "add_button"):
                # DPG always calls callbacks as cb(sender, app_data, user_data).
                # Pass the payload via user_data= so the 3rd positional arg carries
                # the real value instead of overriding a captured default with None.
                dpg.add_button(
                    label=label,
                    tag=button_tag,
                    parent=_TAG_LIVE_BETS_LIST,
                    callback=self._on_populate_input_callback,
                    user_data=match_input_text,
                    width=-1,
                )
                dpg.bind_item_theme(button_tag, self._verification_source_theme(verification_source))
                # Right-click context menu: copy options
                with dpg.popup(
                    parent=button_tag,
                    mousebutton=dpg.mvMouseButton_Right,
                    tag=popup_tag,
                ):
                    if has_real_teams:
                        dpg.add_menu_item(
                            label=f"Copy teams: {home} vs {away} / {sport}",
                            callback=self._on_copy_user_data,
                            user_data=f"{home} vs {away} / {sport}",
                        )
                    if question_text:
                        dpg.add_menu_item(
                            label="Copy full question",
                            callback=self._on_copy_user_data,
                            user_data=question_text,
                        )
                    dpg.add_menu_item(
                        label=f"Copy market_id: {market_id}",
                        callback=self._on_copy_user_data,
                        user_data=market_id,
                    )
                    dpg.add_menu_item(
                        label="Copy Gamma API URL",
                        callback=self._on_copy_user_data,
                        user_data=f"https://gamma-api.polymarket.com/markets/{market_id}",
                    )
                    dpg.add_separator()
                    dpg.add_menu_item(
                        label="Populate input box",
                        callback=self._on_populate_input_callback,
                        user_data=match_input_text,
                    )

    @staticmethod
    def _on_copy_user_data(_sender: Any, _app_data: Any, user_data: Any) -> None:
        dpg.set_clipboard_text(str(user_data or ""))

    def _on_populate_input_callback(self, _sender: Any, _app_data: Any, user_data: Any) -> None:
        self._populate_input(str(user_data or ""))

    def _populate_input(self, match_text: str) -> None:
        self._set_text_value("ms_match_input", match_text)

    def _refresh_iching_interp_wrap(self) -> None:
        if not dpg.does_item_exist("ms_iching_interp"):
            return

        wrap_width = 400
        if dpg.does_item_exist("ms_iching_interp_box"):
            try:
                rect_size = dpg.get_item_rect_size("ms_iching_interp_box")
                if isinstance(rect_size, (list, tuple)) and rect_size:
                    first = cast(Any, rect_size[0])
                    if isinstance(first, (int, float)):
                        width = int(first)
                        if width > 40:
                            wrap_width = max(180, width - 24)
            except Exception:
                pass

        dpg.configure_item("ms_iching_interp", wrap=wrap_width)

    def _on_iching(self, payload: dict[str, Any] | None) -> None:
        data = self._payload_dict(payload)
        verdict = str(data.get("verdict") or "--").upper()
        interpretation = str(data.get("interpretation") or "")
        color = (123, 237, 159) if verdict == "YES" else (247, 37, 133)
        self._set_text_value("ms_iching_verdict", f"Verdict: {verdict}")
        self._set_text_color("ms_iching_verdict", color)
        self._refresh_iching_interp_wrap()
        self._set_text_value("ms_iching_interp", interpretation)

    def _on_sizing(self, payload: dict[str, Any] | None) -> None:
        data = self._payload_dict(payload)
        balance = float(data.get("balance_usdc") or 0.0)
        base = float(data.get("base_stake") or 0.0)
        strategy = str(data.get("martingale_strategy") or "--")
        step = int(data.get("martingale_step") or 0)
        martingale = float(data.get("martingale_stake") or 0.0)
        warning = str(data.get("risk_warning") or "")
        if warning.upper() == "NONE":
            warning = ""

        self._set_text_value("ms_balance", f"Balance: {balance:.2f} USDC")
        self._set_text_value("ms_base_stake", f"Base stake: {base:.2f} USDC")
        self._set_text_value("ms_mg_strategy", f"Strategy: {strategy}")
        self._set_text_value("ms_mg_step", f"Step: {step}")
        self._set_text_value("ms_mg_stake", f"Stake: {martingale:.2f} USDC")
        self._set_text_value("ms_risk_warning", warning)

    def _on_data_updated(self, payload: dict[str, Any] | None) -> None:
        data = self._payload_dict(payload)
        if not data:
            return

        session = self._extract_session_payload(data)
        if session is not None:
            self._live_session = self._merge_session_payload(session)

        account_balance = data.get("account_balance")
        if isinstance(account_balance, dict):
            account_balance_dict = cast(dict[str, Any], account_balance)
            merged = dict(self._live_session) if isinstance(self._live_session, dict) else {}
            merged.update(account_balance_dict)
            self._live_session = merged

        self._refresh_take_profit_state()

    def _on_tp_enabled_toggle(self, _sender: Any, app_data: Any) -> None:
        if self._proxy is None:
            return
        self._proxy.set_take_profit_enabled(bool(app_data))
        self._refresh_take_profit_state()

    def _on_tp_target_pct_changed(self, _sender: Any, app_data: Any) -> None:
        if self._proxy is None:
            return
        self._proxy.set_take_profit_pct(float(app_data))
        self._refresh_take_profit_state()

    def _refresh_take_profit_state(self) -> None:
        if self._proxy is None:
            state: dict[str, float | bool | None] = {"enabled": False, "target_pct": 10.0, "baseline": None}
        else:
            state = self._proxy.get_take_profit_state()

        enabled = bool(state.get("enabled", False))

        target_pct_raw = state.get("target_pct", 10.0)
        try:
            target_pct = float(target_pct_raw) if target_pct_raw is not None else 10.0
        except (TypeError, ValueError):
            target_pct = 10.0

        baseline_raw = state.get("baseline")
        try:
            baseline = float(baseline_raw) if baseline_raw is not None else None
        except (TypeError, ValueError):
            baseline = None

        if dpg.does_item_exist("ms_tp_enabled_toggle"):
            dpg.set_value("ms_tp_enabled_toggle", enabled)
            dpg.configure_item("ms_tp_enabled_toggle", enabled=self._proxy is not None)
        if dpg.does_item_exist("ms_tp_target_pct_input"):
            dpg.set_value("ms_tp_target_pct_input", target_pct)
            dpg.configure_item("ms_tp_target_pct_input", enabled=self._proxy is not None)

        baseline_text = f"{baseline:.2f}" if baseline is not None else "-"
        if dpg.does_item_exist("ms_tp_baseline_display"):
            dpg.set_value("ms_tp_baseline_display", baseline_text)

        current_balance = None
        if isinstance(self._live_session, dict):
            current_balance = self._first_float(
                self._live_session,
                "account_balance",
                "clob_balance",
                "current_bankroll",
                "bankroll",
            )
        pnl_text = "-"
        if baseline is not None and baseline > 0 and current_balance is not None:
            pnl_pct = ((current_balance - baseline) / baseline) * 100.0
            pnl_text = f"{pnl_pct:+.2f}%"
        if dpg.does_item_exist("ms_tp_pnl_display"):
            dpg.set_value("ms_tp_pnl_display", pnl_text)

    def _merge_session_payload(self, incoming: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(self._live_session, dict):
            return dict(incoming)
        merged = dict(self._live_session)
        for key, value in incoming.items():
            if value is not None:
                merged[key] = value
        return merged

    @staticmethod
    def _extract_session_payload(data: dict[str, Any]) -> dict[str, Any] | None:
        for key in ("session", "session_info", "active_session", "live_session", "martingale_session"):
            value = data.get(key)
            if isinstance(value, dict):
                return cast(dict[str, Any], value)
        if any(key in data for key in ("starting_bankroll", "current_bankroll", "bankroll", "total_trades", "wins", "losses", "total_pnl")):
            return data
        return None

    @staticmethod
    def _first_float(data: dict[str, Any], *keys: str) -> float | None:
        for key in keys:
            if key in data and data[key] is not None:
                try:
                    return float(data[key])
                except Exception:
                    continue
        return None

    def _on_complete(self, payload: dict[str, Any] | None) -> None:
        data = self._payload_dict(payload)
        team = data.get("recommended_team", "--")
        score = data.get("weighted_score", 0.0)
        verdict = data.get("iching_verdict", "--")
        base = float(data.get("base_stake") or 0.0)
        martingale = float(data.get("martingale_stake") or 0.0)
        if isinstance(score, float):
            score_text = f"{score:.0%}"
        else:
            score_text = "--"
        self._set_text_value(
            "ms_conclusion",
            f"CONCLUSION: {team} ({score_text}) | I-Ching: {verdict} | Base: {base:.2f} USDC | Martingale: {martingale:.2f} USDC",
        )
        self._set_text_value("ms_status_text", "Analysis complete")
        dpg.configure_item("ms_analyze_btn", enabled=True)

    def _on_error(self, payload: dict[str, Any] | None) -> None:
        data = self._payload_dict(payload)
        stage = str(data.get("stage") or "?")
        error = str(data.get("error") or "Unknown error")
        self._set_text_value("ms_status_text", f"ERROR [{stage}]: {error}")
        dpg.configure_item("ms_analyze_btn", enabled=True)
        if dpg.does_item_exist(_TAG_LIVE_BETS_BTN):
            dpg.configure_item(_TAG_LIVE_BETS_BTN, enabled=True)

    def _reset_display(self, *, reset_live_bets: bool = True) -> None:
        for source, _, _ in _SOURCES:
            self._set_text_value(f"ms_{source}_winner", "Winner: --")
            self._set_text_value(f"ms_{source}_conf", "Confidence: --")
            self._set_text_value(f"ms_{source}_status", "Status: --")
            self._set_text_color(f"ms_{source}_status", _SOURCE_STATUS_NEUTRAL)
            card_tag = f"ms_{source}_card"
            if dpg.does_item_exist(card_tag):
                dpg.bind_item_theme(card_tag, _SOURCE_CARD_THEME_NEUTRAL)
        self._set_text_value("ms_iching_verdict", "Verdict: --")
        self._set_text_color("ms_iching_verdict", (220, 220, 220))
        self._set_text_value("ms_iching_interp", "")
        self._set_text_value("ms_balance", "Balance: --")
        self._set_text_value("ms_base_stake", "Base stake: --")
        self._set_text_value("ms_mg_strategy", "Strategy: --")
        self._set_text_value("ms_mg_step", "Step: --")
        self._set_text_value("ms_mg_stake", "Stake: --")
        self._set_text_value("ms_risk_warning", "")
        self._set_text_value("ms_conclusion", "CONCLUSION: --")

        self._set_text_value(_TAG_POLY_MARKET_LABEL, "Market: --")
        self._set_text_value(_TAG_POLY_ODDS_TEXT, "")
        self._set_text_value(_TAG_POLY_WARNING_TEXT, "")
        if dpg.does_item_exist(_TAG_POLY_WARNING_BOX):
            dpg.configure_item(_TAG_POLY_WARNING_BOX, show=False)
        if dpg.does_item_exist(_TAG_THREE_WAY_BANNER):
            dpg.configure_item(_TAG_THREE_WAY_BANNER, show=False)

        if dpg.does_item_exist(_TAG_TIME_CHECK_RESULT_BOX):
            dpg.configure_item(_TAG_TIME_CHECK_RESULT_BOX, show=False)
        if dpg.does_item_exist(_TAG_TIME_CHECK_BTN):
            dpg.configure_item(_TAG_TIME_CHECK_BTN, enabled=True, label="Check Time Left")
        self._set_text_value(_TAG_TIME_CHECK_PERIOD, "Period: --")
        self._set_text_value(_TAG_TIME_CHECK_MINUTES, "Minutes remaining: --")
        self._set_text_value(_TAG_TIME_CHECK_CONFIDENCE, "Match confidence: --")
        self._set_text_value(_TAG_TIME_CHECK_ERROR, "")
        if dpg.does_item_exist(_TAG_TIME_CHECK_ERROR):
            dpg.configure_item(_TAG_TIME_CHECK_ERROR, show=False)
        if dpg.does_item_exist(_TAG_TIME_CHECK_PERIOD):
            dpg.configure_item(_TAG_TIME_CHECK_PERIOD, show=True)
        if dpg.does_item_exist(_TAG_TIME_CHECK_MINUTES):
            dpg.configure_item(_TAG_TIME_CHECK_MINUTES, show=True)
        if dpg.does_item_exist(_TAG_TIME_CHECK_CONFIDENCE):
            dpg.configure_item(_TAG_TIME_CHECK_CONFIDENCE, show=True)

        if reset_live_bets:
            self._set_text_value(_TAG_LIVE_BETS_STATUS, "")
            self._set_text_value(_TAG_LIVE_BETS_LOG, "")
            if dpg.does_item_exist(_TAG_LIVE_BETS_SECTION):
                dpg.configure_item(_TAG_LIVE_BETS_SECTION, show=False)
            if hasattr(dpg, "delete_item") and dpg.does_item_exist(_TAG_LIVE_BETS_LIST):
                dpg.delete_item(_TAG_LIVE_BETS_LIST, children_only=True)
            if dpg.does_item_exist(_TAG_LIVE_BETS_BTN):
                dpg.configure_item(_TAG_LIVE_BETS_BTN, enabled=True)

        self._refresh_take_profit_state()




