from __future__ import annotations

import asyncio
from dataclasses import asdict
import threading
from typing import Any, Callable, cast

import dearpygui.dearpygui as dpg

from src.gui.panels.base import BasePanel
from src.hedge.decision import display_hybrid_label
from src.hedge.models import (
    HedgeCalculationSnapshot,
    HedgeMarket,
    HedgeResearchSnapshot,
)
from src.hedge.research import HedgeResearchError
from src.iching.weighted_agents.polymarket_link import is_supported_polymarket_link

_TAG_LINK_INPUT = "hg_link_input"
_TAG_LINK_STATUS = "hg_link_status"

_TAG_SCAN_BTN = "hg_scan_btn"
_TAG_SCAN_STATUS = "hg_scan_status"
_TAG_SCAN_ROWS = "hg_scan_table"

_TAG_TIME_BTN = "hg_time_check_btn"
_TAG_TIME_RESULT = "hg_time_result_box"

_TAG_ANALYZE_BTN = "hg_analyze_btn"
_TAG_HRS_SCORE = "hg_hrs_score"
_TAG_HRS_LABEL = "hg_hrs_label"
_TAG_WEIGHTS = "hg_weights"
_TAG_SOURCE_GROK = "hg_source_grok"
_TAG_SOURCE_GEMINI = "hg_source_gemini_search"
_TAG_SOURCE_SERP = "hg_source_serpapi"

_TAG_STAKE_INPUT = "hg_stake_input"
_TAG_SIZING_MODE = "hg_sizing_mode"
_TAG_CALCULATE_BTN = "hg_calculate_btn"
_TAG_CALC_RESULT = "hg_calc_result"

_TAG_EXECUTE_BTN = "hg_execute_btn"
_TAG_ALERT_BOX = "hg_alert_box"
_TAG_ALERT_TEXT = "hg_alert_text"

_TAG_QUICK_BTN = "hg_quick_btn"
_TAG_QUICK_POPUP = "hg_quick_popup"
_TAG_QUICK_SUMMARY = "hg_quick_summary"

# ── Calc result color palette ──────────────────────────────────────────────
_COLOR_MARKET_DATA = (100, 210, 255)  # sky blue  — price / size from CLOB
_COLOR_CAPITAL     = (200, 200, 200)  # light grey — total capital (neutral)
_COLOR_RESERVE     = (255, 170,  50)  # amber      — costs eating into profit
_COLOR_PROFIT      = (123, 237, 159)  # green      — positive net
_COLOR_LOSS        = (247,  37, 133)  # pink-red   — negative net
_COLOR_DIM         = (160, 160, 160)  # dim grey   — labels / separators

_TAG_RECOMMENDATION_TABLE = "hg_recommendation_table"

_MATRIX_TEXT_COLOR = (0, 255, 65)
_WARNING_TEXT_COLOR = (255, 214, 10)
_ERROR_TEXT_COLOR = (247, 37, 133)

RGBA = tuple[int, int, int, int]


def _format_exception_message(exc: BaseException) -> str:
    text = str(exc).strip()
    if isinstance(exc, HedgeResearchError):
        return text or "Hedge research failed"
    prefix = type(exc).__name__
    return f"{prefix}: {text}" if text else prefix


def _dpg_int(name: str, default: int = 0) -> int:
    value = getattr(dpg, name, default)
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


class HedgePanel(BasePanel):
    def __init__(
        self,
        *,
        bus: Any,
        resolver: Any | None = None,
        research_orchestrator: Any | None = None,
        calculator: Any | None = None,
        execution_service: Any | None = None,
        quick_orchestrator: Any | None = None,
        scanner: Any | None = None,
        time_checker: Any | None = None,
    ) -> None:
        super().__init__(bus=bus, tag="panel_hedge")
        self._resolver = resolver
        self._research_orchestrator = research_orchestrator
        self._calculator = calculator
        self._execution_service = execution_service
        self._quick_orchestrator = quick_orchestrator
        self._scanner = scanner
        self._time_checker = time_checker

        self._subscriptions_bound = False
        self._resolved_market: HedgeMarket | None = None
        self._research_snapshot: HedgeResearchSnapshot | None = None
        self._calc_snapshot: HedgeCalculationSnapshot | None = None
        self._time_check_context: dict[str, Any] | None = None
        self._quick_preview: dict[str, Any] | None = None
        self._latest_scan_rows: list[dict[str, Any]] = []
        self._bind_subscriptions()

    def build(self, visible: bool = True) -> None:
        self._ensure_button_themes()
        with dpg.child_window(tag=self._tag, show=visible, border=False):
            dpg.add_text("HEDGE", color=(123, 237, 159))
            dpg.add_spacer(height=6)
            dpg.add_separator()

            self._build_market_link_block()
            self._build_scanner_block()
            self._build_time_block()
            self._build_research_block()
            self._build_calculation_block()
            self._build_execute_block()
            self._build_quick_block()
            self._build_quick_popup()
            self._refresh_quick_button_state()
            self._bind_action_button_themes()

    def _ensure_button_themes(self) -> None:
        """Create colored button themes for both enabled AND disabled states.

        DearPyGui separates enabled vs disabled rendering — bind_item_theme only
        covers the enabled state. We add a second theme_component with
        enabled_state=False so disabled buttons also render with their color
        (slightly muted at 160/255 alpha to signal they are not yet clickable).
        """
        required = ("theme", "theme_component", "add_theme_color", "does_item_exist")
        if not all(hasattr(dpg, name) for name in required):
            return

        mv_button = _dpg_int("mvButton")
        mv_theme_col_text = _dpg_int("mvThemeCol_Text")

        def _make(tag: str, base: RGBA, hov: RGBA, act: RGBA, txt: RGBA) -> None:
            if dpg.does_item_exist(tag):
                return
            r, g, b, _ = base
            txt_r, txt_g, txt_b, _ = txt
            with dpg.theme(tag=tag):
                # ── Enabled state (full color) ────────────────────────────
                with dpg.theme_component(mv_button, enabled_state=True):
                    dpg.add_theme_color(dpg.mvThemeCol_Button,        base)
                    dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered,  hov)
                    dpg.add_theme_color(dpg.mvThemeCol_ButtonActive,   act)
                    dpg.add_theme_color(mv_theme_col_text,              txt)
                # ── Disabled state (muted, 160 alpha) ─────────────────────
                with dpg.theme_component(mv_button, enabled_state=False):
                    dpg.add_theme_color(dpg.mvThemeCol_Button,        (r, g, b, 160))
                    dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered,  (r, g, b, 160))
                    dpg.add_theme_color(dpg.mvThemeCol_ButtonActive,   (r, g, b, 160))
                    dpg.add_theme_color(mv_theme_col_text,              (txt_r, txt_g, txt_b, 160))

        _make("tp_btn_theme_orange", (255, 140,  0, 255), (255, 165,  0, 255), (200, 100,  0, 255), (  0,   0,   0, 255))
        _make("tp_btn_theme_green",  ( 39, 174, 96, 255), ( 46, 204, 113, 255), ( 30, 150, 80, 255), (  0,   0,   0, 255))
        _make("tp_btn_theme_red",    (200,  40, 90, 255), (230,  55, 110, 255), (165,  28, 72, 255), (255, 255, 255, 255))
        _make("tp_btn_theme_cyan",   (  0, 172, 193, 255), (  0, 200, 220, 255), (  0, 138, 155, 255), (  0,   0,   0, 255))

    def _bind_action_button_themes(self) -> None:
        if not hasattr(dpg, "bind_item_theme"):
            return
        button_themes = (
            (_TAG_ANALYZE_BTN,   "tp_btn_theme_orange"),
            (_TAG_TIME_BTN,      "tp_btn_theme_orange"),
            (_TAG_SCAN_BTN,      "tp_btn_theme_green"),   # Scan → Green
            (_TAG_CALCULATE_BTN, "tp_btn_theme_green"),   # Hedge Calculation → Green
            (_TAG_EXECUTE_BTN,   "tp_btn_theme_cyan"),    # Execute Hedge → Cyan
            (_TAG_QUICK_BTN,     "tp_btn_theme_red"),     # Quick Hedge → Red
        )
        for tag, theme in button_themes:
            if dpg.does_item_exist(tag):
                dpg.bind_item_theme(tag, theme)

    def _build_market_link_block(self) -> None:
        dpg.add_text("Market link")
        with dpg.group(horizontal=True):
            dpg.add_input_text(
                tag=_TAG_LINK_INPUT,
                width=680,
                hint="https://polymarket.com/...",
                callback=self._on_input_changed,
            )
            dpg.add_button(label="Analyze", tag=_TAG_ANALYZE_BTN, width=130, callback=self._on_analyze)
        dpg.add_text("Enter a valid polymarket.com link.", tag=_TAG_LINK_STATUS, color=(160, 160, 160))

    def _build_scanner_block(self) -> None:
        add_input_float = cast(Callable[..., Any] | None, getattr(dpg, "add_input_float", None))
        add_group = cast(Callable[..., Any] | None, getattr(dpg, "add_group", None))

        dpg.add_separator()
        dpg.add_text("Find Live Bets", color=(255, 214, 10))
        with dpg.group(horizontal=True):
            if add_input_float is not None:
                add_input_float(tag="hg_elapsed_input", default_value=20.0, width=120, step=0, format="%.1f")
                add_input_float(tag="hg_momentum_input", default_value=60.0, width=120, step=0, format="%.1f")
            dpg.add_button(label="Scan", tag=_TAG_SCAN_BTN, width=90, callback=self._on_scan)
        dpg.add_text("Elapsed% / Momentum% thresholds", color=(160, 160, 160))
        dpg.add_text("", tag=_TAG_SCAN_STATUS, color=(160, 160, 160))
        with dpg.child_window(border=True, height=140):
            if add_group is not None:
                add_group(tag=_TAG_SCAN_ROWS)

    def _build_time_block(self) -> None:
        dpg.add_separator()
        dpg.add_text("Check Time Left", color=_WARNING_TEXT_COLOR)
        with dpg.group(horizontal=True):
            dpg.add_button(label="Check Time Left", tag=_TAG_TIME_BTN, width=160, callback=self._on_check_time)
            dpg.add_text("", tag=_TAG_TIME_RESULT, wrap=900)

    def _build_research_block(self) -> None:
        dpg.add_separator()
        dpg.add_text("Analyze (Step 1)", color=_WARNING_TEXT_COLOR)

        # ── Recommendation Legend — compact, ngay dưới tiêu đề ──────────
        with dpg.table(
            tag=_TAG_RECOMMENDATION_TABLE,
            header_row=True,
            row_background=True,
            borders_innerH=True,
            borders_outerH=True,
            borders_innerV=True,
            borders_outerV=True,
            width=640,
        ):
            dpg.add_table_column(label="HRS",     width_fixed=True,  init_width_or_weight=130)
            dpg.add_table_column(label="Label",   width_fixed=True,  init_width_or_weight=150)
            dpg.add_table_column(label="Meaning", width_stretch=True)
            with dpg.table_row():
                dpg.add_text(">= 0.60")
                dpg.add_text("Strong Hedge",   color=_COLOR_PROFIT)
                dpg.add_text("High uncertainty + mispricing", color=_COLOR_DIM)
            with dpg.table_row():
                dpg.add_text("0.35 - 0.59")
                dpg.add_text("Marginal Hedge", color=(255, 214, 10))
                dpg.add_text("Moderate signal", color=_COLOR_DIM)
            with dpg.table_row():
                dpg.add_text("< 0.35")
                dpg.add_text("Hedge Exists",   color=(255, 140, 0))
                dpg.add_text("Weak signal", color=_COLOR_DIM)
            with dpg.table_row():
                dpg.add_text("worst_case <= 0")
                dpg.add_text("No Hedge",       color=_COLOR_LOSS)
                dpg.add_text("Not profitable", color=_COLOR_DIM)

        dpg.add_spacer(height=4)

        # ── Source results ────────────────────────────────────────────────
        dpg.add_text("Grok: --",          tag=_TAG_SOURCE_GROK,   color=_MATRIX_TEXT_COLOR)
        dpg.add_text("Gemini Search: --", tag=_TAG_SOURCE_GEMINI, color=_MATRIX_TEXT_COLOR)
        dpg.add_text("SerpAPI: --",       tag=_TAG_SOURCE_SERP,   color=_MATRIX_TEXT_COLOR)
        dpg.add_text("HRS: --",           tag=_TAG_HRS_SCORE,     color=_MATRIX_TEXT_COLOR)
        dpg.add_text("Recommendation: --", tag=_TAG_HRS_LABEL)
        dpg.add_text("Weights: --",       tag=_TAG_WEIGHTS,       color=_MATRIX_TEXT_COLOR)

    def _build_calculation_block(self) -> None:
        add_input_float = cast(Callable[..., Any] | None, getattr(dpg, "add_input_float", None))
        add_group = cast(Callable[..., Any] | None, getattr(dpg, "add_group", None))

        dpg.add_separator()
        dpg.add_text("Hedge Calculation (Step 2)", color=_WARNING_TEXT_COLOR)
        with dpg.group(horizontal=True):
            if add_input_float is not None:
                add_input_float(
                    tag=_TAG_STAKE_INPUT,
                    default_value=1.0,
                    width=140,
                    step=0,
                    min_value=0.0,
                    min_clamped=True,
                    callback=self._on_input_changed,
                    format="%.2f",
                )
            dpg.add_button(label="1",   tag="hg_stake_1",   width=42, callback=self._on_quick_stake, user_data=1.0)
            dpg.add_button(label="5",   tag="hg_stake_5",   width=42, callback=self._on_quick_stake, user_data=5.0)
            dpg.add_button(label="10",  tag="hg_stake_10",  width=42, callback=self._on_quick_stake, user_data=10.0)
            dpg.add_button(label="100", tag="hg_stake_100", width=52, callback=self._on_quick_stake, user_data=100.0)
            dpg.add_combo(
                items=["balanced", "aggressive", "safestest"],
                tag=_TAG_SIZING_MODE,
                default_value="balanced",
                width=140,
                callback=self._on_input_changed,
            )
            dpg.add_button(
                label="Hedge Calculation",
                tag=_TAG_CALCULATE_BTN,
                width=180,
                enabled=False,
                callback=self._on_calculate,
            )
        if add_group is not None:
            add_group(tag=_TAG_CALC_RESULT)  # populated dynamically with colored rows

    def _build_execute_block(self) -> None:
        dpg.add_separator()
        dpg.add_text("Execute Hedge (Step 3)", color=_WARNING_TEXT_COLOR)
        dpg.add_button(
            label="Execute Hedge (recalc before place)",
            tag=_TAG_EXECUTE_BTN,
            width=280,
            enabled=False,
            callback=self._on_execute,
        )
        with dpg.child_window(tag=_TAG_ALERT_BOX, border=True, height=70):
            dpg.add_text("", tag=_TAG_ALERT_TEXT, wrap=880)

    def _build_quick_block(self) -> None:
        dpg.add_separator()
        dpg.add_text("Quick Hedge", color=_WARNING_TEXT_COLOR)
        dpg.add_button(
            label="Quick Hedge",
            tag=_TAG_QUICK_BTN,
            width=160,
            enabled=False,
            callback=self._on_quick_hedge,
        )

    def _build_quick_popup(self) -> None:
        if dpg.does_item_exist(_TAG_QUICK_POPUP):
            return
        with dpg.window(
            label="Quick Hedge Confirmation",
            tag=_TAG_QUICK_POPUP,
            modal=True,
            show=False,
            width=540,
            height=220,
            no_resize=True,
            no_move=True,
        ):
            dpg.add_text("Confirm quick hedge summary:", color=_WARNING_TEXT_COLOR)
            dpg.add_text("", tag=_TAG_QUICK_SUMMARY, wrap=500)
            with dpg.group(horizontal=True):
                dpg.add_button(label="Confirm", width=110, callback=self._on_quick_confirm_click)
                dpg.add_button(label="Cancel", width=110, callback=self._on_quick_cancel_click)

    def _bind_subscriptions(self) -> None:
        if self._subscriptions_bound:
            return
        self._bus.subscribe("HEDGE_SCAN_RESULT", self._on_scan_result)
        self._bus.subscribe("HEDGE_SCAN_ERROR", self._on_scan_error)
        self._bus.subscribe("HEDGE_TIME_CHECK_RESULT", self._on_time_check_result)
        self._bus.subscribe("HEDGE_RESEARCH_STARTED", self._on_research_started)
        self._bus.subscribe("HEDGE_RESEARCH_SOURCE_DONE", self._on_research_source_done)
        self._bus.subscribe("HEDGE_RESEARCH_RESULT", self._on_research_result)
        self._bus.subscribe("HEDGE_RESEARCH_ERROR", self._on_research_error)
        self._bus.subscribe("HEDGE_CALC_RESULT", self._on_calc_result)
        self._bus.subscribe("HEDGE_CALC_ERROR", self._on_calc_error)
        self._bus.subscribe("HEDGE_EXEC_RESULT", self._on_exec_result)
        self._bus.subscribe("HEDGE_EXEC_ERROR", self._on_exec_error)
        self._bus.subscribe("HEDGE_PARTIAL_FILL_ALERT", self._on_partial_fill_alert)
        self._bus.subscribe("HEDGE_QUICK_PREVIEW", self._on_quick_preview)
        self._bus.subscribe("HEDGE_QUICK_CANCELLED", self._on_quick_cancelled)
        self._subscriptions_bound = True

    def reset_research(self) -> None:
        self._research_snapshot = None
        self._set_text_value(_TAG_SOURCE_GROK, "Grok: --")
        self._set_text_color(_TAG_SOURCE_GROK, _MATRIX_TEXT_COLOR)
        self._set_text_value(_TAG_SOURCE_GEMINI, "Gemini Search: --")
        self._set_text_color(_TAG_SOURCE_GEMINI, _MATRIX_TEXT_COLOR)
        self._set_text_value(_TAG_SOURCE_SERP, "SerpAPI: --")
        self._set_text_color(_TAG_SOURCE_SERP, _MATRIX_TEXT_COLOR)
        self._set_text_value(_TAG_HRS_SCORE, "HRS: --")
        self._set_text_color(_TAG_HRS_SCORE, _MATRIX_TEXT_COLOR)
        self._set_text_value(_TAG_HRS_LABEL, "Recommendation: --")
        self._set_text_color(_TAG_HRS_LABEL, (220, 220, 220))
        self._set_text_value(_TAG_WEIGHTS, "Weights: --")
        self._set_text_color(_TAG_WEIGHTS, _MATRIX_TEXT_COLOR)
        if dpg.does_item_exist(_TAG_CALCULATE_BTN):
            dpg.configure_item(_TAG_CALCULATE_BTN, enabled=False)

    def reset_calc(self) -> None:
        self._calc_snapshot = None
        self._calc_clear()
        if dpg.does_item_exist(_TAG_EXECUTE_BTN):
            dpg.configure_item(_TAG_EXECUTE_BTN, enabled=False)

    def reset_execute(self) -> None:
        self._set_text_value(_TAG_ALERT_TEXT, "")

    def reset_quick(self) -> None:
        self._quick_preview = None
        if dpg.does_item_exist(_TAG_QUICK_POPUP):
            dpg.configure_item(_TAG_QUICK_POPUP, show=False)

    def _on_input_changed(self, _sender: Any, _app_data: Any) -> None:
        self._refresh_quick_button_state()

    def _refresh_quick_button_state(self) -> None:
        link = str(dpg.get_value(_TAG_LINK_INPUT) or "").strip() if dpg.does_item_exist(_TAG_LINK_INPUT) else ""
        stake_raw = dpg.get_value(_TAG_STAKE_INPUT) if dpg.does_item_exist(_TAG_STAKE_INPUT) else 0.0
        try:
            stake = float(stake_raw)
        except (TypeError, ValueError):
            stake = 0.0
        enabled = bool(is_supported_polymarket_link(link) and stake > 0.0)
        if dpg.does_item_exist(_TAG_QUICK_BTN):
            dpg.configure_item(_TAG_QUICK_BTN, enabled=enabled)

    def _on_quick_stake(self, _sender: Any, _app_data: Any, user_data: Any = None) -> None:
        try:
            value = float(user_data)
        except (TypeError, ValueError):
            return
        if dpg.does_item_exist(_TAG_STAKE_INPUT):
            dpg.set_value(_TAG_STAKE_INPUT, value)
        self._refresh_quick_button_state()

    def _on_scan(self, _sender: Any = None, _app_data: Any = None) -> None:
        if dpg.does_item_exist(_TAG_SCAN_BTN):
            dpg.configure_item(_TAG_SCAN_BTN, enabled=False)
        self._set_text_value(_TAG_SCAN_STATUS, "Scanning live markets...")
        self._bus.publish("HEDGE_SCAN_STARTED", None)
        thread = threading.Thread(target=self._run_scan, daemon=True, name="hedge-live-scan")
        thread.start()

    def _run_scan(self) -> None:
        try:
            if self._scanner is None:
                raise RuntimeError("Live scanner is not configured")

            min_elapsed = self._read_pct("hg_elapsed_input", default=60.0)
            min_momentum = self._read_pct("hg_momentum_input", default=60.0)

            if hasattr(self._scanner, "scan_with_diagnostics"):
                raw_obj: Any = asyncio.run(
                    self._scanner.scan_with_diagnostics(
                        min_elapsed_pct=min_elapsed,
                        max_elapsed_pct=0.80,
                        min_momentum=min_momentum,
                        max_momentum=0.80,
                    )
                )
                if isinstance(raw_obj, tuple):
                    raw_pair = cast(tuple[Any, Any], raw_obj)
                    try:
                        left, right = raw_pair
                    except ValueError:
                        candidates_raw, diagnostics = [], {}
                    else:
                        candidates_raw = cast(list[Any], left)
                        diagnostics = cast(dict[str, Any], right)
                else:
                    candidates_raw, diagnostics = [], {}
            else:
                candidates_raw = asyncio.run(
                    self._scanner.scan(
                        min_elapsed_pct=min_elapsed,
                        max_elapsed_pct=0.80,
                        min_momentum=min_momentum,
                        max_momentum=0.80,
                    )
                )
                diagnostics = {}

            candidates = [self._candidate_to_dict(item) for item in cast(list[Any], candidates_raw or [])]
            for row in candidates:
                home_odds = float(row.get("home_odds") or 0.0)
                away_odds = float(row.get("away_odds") or 0.0)
                row["hedge_gap"] = 1.0 - (home_odds + away_odds)
            candidates.sort(key=lambda item: float(item.get("hedge_gap") or 0.0), reverse=True)

            self._bus.publish(
                "HEDGE_SCAN_RESULT",
                {"candidates": candidates, "diagnostics": diagnostics},
            )
        except Exception as exc:
            self._bus.publish("HEDGE_SCAN_ERROR", {"error": f"{type(exc).__name__}: {exc}"})

    def _on_scan_result(self, payload: Any) -> None:
        if dpg.does_item_exist(_TAG_SCAN_BTN):
            dpg.configure_item(_TAG_SCAN_BTN, enabled=True)
        data = self._payload_dict(payload)
        rows = cast(list[dict[str, Any]], data.get("candidates") or [])
        self._latest_scan_rows = rows
        if not rows:
            self._set_text_value(_TAG_SCAN_STATUS, "No suitable live bets found")
        else:
            self._set_text_value(_TAG_SCAN_STATUS, f"Found {len(rows)} live bets (sorted by Hedge Gap desc)")
        self._render_scan_rows(rows)

    def _on_scan_error(self, payload: Any) -> None:
        if dpg.does_item_exist(_TAG_SCAN_BTN):
            dpg.configure_item(_TAG_SCAN_BTN, enabled=True)
        data = self._payload_dict(payload)
        self._set_text_value(_TAG_SCAN_STATUS, f"Scan failed: {data.get('error') or 'unknown'}")
        self._render_scan_rows([])

    def _render_scan_rows(self, rows: list[dict[str, Any]]) -> None:
        if not dpg.does_item_exist(_TAG_SCAN_ROWS):
            return
        if hasattr(dpg, "delete_item"):
            dpg.delete_item(_TAG_SCAN_ROWS, children_only=True)
        for index, row in enumerate(rows):
            market_id = str(row.get("market_id") or "").strip()
            if not market_id:
                continue
            hedge_gap = float(row.get("hedge_gap") or 0.0)
            label = (
                f"[{index + 1}] {row.get('question') or market_id} | "
                f"Gap={hedge_gap:.4f} | elapsed={float(row.get('elapsed_pct') or 0.0):.1%}"
            )
            dpg.add_button(
                parent=_TAG_SCAN_ROWS,
                label=label,
                width=-1,
                callback=self._on_pick_scan_row,
                user_data=market_id,
            )

    def _on_pick_scan_row(self, _sender: Any, _app_data: Any, user_data: Any = None) -> None:
        market_id = str(user_data or "").strip()
        if not market_id:
            return
        link = f"https://polymarket.com/?market_id={market_id}"
        if dpg.does_item_exist(_TAG_LINK_INPUT):
            dpg.set_value(_TAG_LINK_INPUT, link)
        self._set_text_value(_TAG_LINK_STATUS, "Link filled from scanner row.")
        self._refresh_quick_button_state()

    def _on_check_time(self, _sender: Any = None, _app_data: Any = None) -> None:
        raw_link = str(dpg.get_value(_TAG_LINK_INPUT) or "").strip()
        if not raw_link:
            self._set_text_value(_TAG_TIME_RESULT, "Please enter a Polymarket link.")
            return
        if not is_supported_polymarket_link(raw_link):
            self._set_text_value(_TAG_TIME_RESULT, "Invalid link. Please enter a polymarket.com link.")
            return
        if dpg.does_item_exist(_TAG_TIME_BTN):
            dpg.configure_item(_TAG_TIME_BTN, enabled=False, label="Checking...")
        thread = threading.Thread(target=self._run_time_check, args=(raw_link,), daemon=True, name="hedge-time-check")
        thread.start()

    def _run_time_check(self, market_link: str) -> None:
        if self._time_checker is None:
            self._bus.publish(
                "HEDGE_TIME_CHECK_RESULT",
                {"found": False, "error": "TimeChecker not available"},
            )
            return
        try:
            result = asyncio.run(self._time_checker.check(market_link))
            payload: dict[str, Any] = asdict(result)
        except Exception as exc:
            payload = {"found": False, "error": f"{type(exc).__name__}: {exc}"}
        self._bus.publish("HEDGE_TIME_CHECK_RESULT", payload)

    def _on_time_check_result(self, payload: Any) -> None:
        if dpg.does_item_exist(_TAG_TIME_BTN):
            dpg.configure_item(_TAG_TIME_BTN, enabled=True, label="Check Time Left")
        data = self._payload_dict(payload)
        self._time_check_context = data
        if data.get("error"):
            self._set_text_value(_TAG_TIME_RESULT, f"Time check error: {data['error']}")
            return
        period = data.get("period") or "--"
        minutes = data.get("minutes_remaining")
        elapsed_pct = data.get("elapsed_pct")
        confidence = float(data.get("match_confidence") or 0.0)
        elapsed_text = f"{float(elapsed_pct):.1%}" if isinstance(elapsed_pct, (int, float)) else "--"
        self._set_text_value(
            _TAG_TIME_RESULT,
            f"Period={period} | minutes_left={minutes} | elapsed={elapsed_text} | confidence={confidence:.0%}",
        )

    def _on_analyze(self, _sender: Any = None, _app_data: Any = None) -> None:
        raw_link = str(dpg.get_value(_TAG_LINK_INPUT) or "").strip()
        if not raw_link:
            self._set_text_value(_TAG_LINK_STATUS, "Please enter a Polymarket link")
            return
        if not is_supported_polymarket_link(raw_link):
            self._set_text_value(_TAG_LINK_STATUS, "Please enter a valid polymarket.com market link")
            return
        if self._resolver is None or self._research_orchestrator is None:
            self._set_text_value(_TAG_LINK_STATUS, "Hedge dependencies are not configured")
            return

        self.reset_research()
        self.reset_calc()
        self.reset_execute()
        if dpg.does_item_exist(_TAG_ANALYZE_BTN):
            dpg.configure_item(_TAG_ANALYZE_BTN, enabled=False)
        self._set_text_value(_TAG_LINK_STATUS, "Analyzing...")

        thread = threading.Thread(target=self._run_analyze, args=(raw_link,), daemon=True, name="hedge-analyze")
        thread.start()

    def _run_analyze(self, market_link: str) -> None:
        resolver = self._resolver
        orchestrator = self._research_orchestrator
        if resolver is None or orchestrator is None:
            self._bus.publish("HEDGE_RESEARCH_ERROR", {"error": "Hedge dependencies are not configured"})
            return
        try:
            market = asyncio.run(resolver.resolve(market_link))
            self._resolved_market = market
            asyncio.run(
                orchestrator.run(
                    market=market,
                    time_check_context=self._time_check_context,
                )
            )
        except Exception as exc:
            self._bus.publish(
                "HEDGE_RESEARCH_ERROR",
                {"error": _format_exception_message(exc)},
            )

    def _on_research_started(self, _payload: Any) -> None:
        self._set_text_value(_TAG_LINK_STATUS, "Research started...")

    def _on_research_source_done(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        source = str(data.get("source") or "").strip().lower()
        success = bool(data.get("success"))
        source_map = {
            "grok": (_TAG_SOURCE_GROK, "Grok"),
            "gemini_search": (_TAG_SOURCE_GEMINI, "Gemini Search"),
            "serpapi": (_TAG_SOURCE_SERP, "SerpAPI"),
        }
        source_meta = source_map.get(source)
        if source_meta is None:
            return
        target, display_name = source_meta
        serp_results_suffix = ""
        if source == "serpapi":
            results_count = self._extract_serp_results_count(data)
            if results_count is not None:
                serp_results_suffix = f" ({results_count} results)"
        if success:
            self._set_text_value(target, f"{display_name}: done{serp_results_suffix}")
            self._set_text_color(target, _MATRIX_TEXT_COLOR)
        else:
            self._set_text_value(target, f"{display_name}: error ({data.get('error')})")
            self._set_text_color(target, _ERROR_TEXT_COLOR)

    def _on_research_result(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        source_weights = cast(dict[str, Any], data.get("source_weights") or {})
        hrs = float(data.get("hrs") or 0.0)
        uncertainty = float(data.get("uncertainty_score") or 0.0)
        symmetry = float(data.get("mispricing_symmetry") or 0.0)
        hrs_label = str(data.get("hrs_label") or "Hedge Exists")
        source_outputs = cast(dict[str, str], data.get("source_outputs") or {})
        source_details = cast(dict[str, Any], data.get("source_details") or {})
        source_details_clean: dict[str, dict[str, Any]] = {
            str(k): dict(cast(dict[str, Any], v))
            for k, v in source_details.items()
            if isinstance(v, dict)
        }

        self._research_snapshot = HedgeResearchSnapshot(
            source_weights={key: float(value) for key, value in source_weights.items()},
            uncertainty_score=uncertainty,
            mispricing_symmetry=symmetry,
            hrs=hrs,
            hrs_label=hrs_label,
            source_outputs=source_outputs,
            source_details=source_details_clean,
            meta_judge_raw=cast(str | None, data.get("meta_judge_raw")),
            market_prob_a=float(data.get("market_prob_a") or 0.5),
            market_prob_b=float(data.get("market_prob_b") or 0.5),
            gemini_prob_a=float(data.get("gemini_prob_a") or 0.5),
            gemini_prob_b=float(data.get("gemini_prob_b") or 0.5),
            gemini_confidence=float(data.get("gemini_confidence") or 0.0),
            model_prob_a=float(data.get("model_prob_a") or 0.5),
            model_prob_b=float(data.get("model_prob_b") or 0.5),
            probability_note=cast(str | None, data.get("probability_note")),
        )

        # Update each source card: status / weight / winner / confidence.
        _source_card_tags = {
            "grok": (_TAG_SOURCE_GROK, "Grok"),
            "gemini_search": (_TAG_SOURCE_GEMINI, "Gemini Search"),
            "serpapi": (_TAG_SOURCE_SERP, "SerpAPI"),
        }
        for src_key, (tag, display_name) in _source_card_tags.items():
            weight = float(self._research_snapshot.source_weights.get(src_key) or 0.0)
            detail = self._research_snapshot.source_details.get(src_key) or {}
            winner = str(detail.get("winner") or "").strip()
            confidence = float(detail.get("confidence") or 0.0)
            winner_text = f" winner={winner}" if winner else ""
            source_prefix = f"{display_name}: done"
            if src_key == "serpapi":
                serp_results = self._estimate_serp_results_count(self._research_snapshot.source_outputs.get("serpapi", ""))
                source_prefix = f"{display_name}: done ({serp_results} results)"
            self._set_text_value(
                tag,
                f"{source_prefix} | weight={weight:.2f}{winner_text} | conf={confidence:.0%}",
            )
            self._set_text_color(tag, _MATRIX_TEXT_COLOR)

        self._set_text_value(_TAG_HRS_SCORE, f"HRS: {hrs:.3f}  (uncertainty={uncertainty:.2f}, mispricing_sym={symmetry:.2f})")
        self._set_text_color(_TAG_HRS_SCORE, _MATRIX_TEXT_COLOR)
        self._set_text_value(_TAG_HRS_LABEL, f"Recommendation: {hrs_label}")
        self._set_text_color(_TAG_HRS_LABEL, self._recommendation_color(hrs_label))
        self._set_text_value(_TAG_WEIGHTS, "")  # detail now shown per-card above
        self._set_text_color(_TAG_WEIGHTS, _MATRIX_TEXT_COLOR)
        self._set_text_value(_TAG_LINK_STATUS, "Analyze complete")
        if dpg.does_item_exist(_TAG_ANALYZE_BTN):
            dpg.configure_item(_TAG_ANALYZE_BTN, enabled=True)
        if dpg.does_item_exist(_TAG_CALCULATE_BTN):
            dpg.configure_item(_TAG_CALCULATE_BTN, enabled=True)
        self._refresh_quick_button_state()

    def _on_research_error(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        self._set_text_value(_TAG_LINK_STATUS, f"Analyze error: {data.get('error') or 'unknown'}")
        self._set_text_color(_TAG_HRS_LABEL, (220, 220, 220))
        if dpg.does_item_exist(_TAG_ANALYZE_BTN):
            dpg.configure_item(_TAG_ANALYZE_BTN, enabled=True)
        if dpg.does_item_exist(_TAG_CALCULATE_BTN):
            dpg.configure_item(_TAG_CALCULATE_BTN, enabled=False)

    def _on_calculate(self, _sender: Any = None, _app_data: Any = None) -> None:
        if self._resolved_market is None:
            self._calc_show_message("No resolved market — run Analyze first.", _COLOR_LOSS)
            return
        if self._research_snapshot is None:
            self._calc_show_message("Run Analyze first.", _COLOR_LOSS)
            return
        if self._calculator is None:
            self._calc_show_message("Calculator is not configured.", _COLOR_LOSS)
            return

        try:
            stake = float(dpg.get_value(_TAG_STAKE_INPUT))
        except (TypeError, ValueError):
            stake = 0.0
        if stake <= 0.0:
            self._calc_show_message("Stake must be > 0.", _COLOR_RESERVE)
            return

        sizing_mode = "balanced"
        if dpg.does_item_exist(_TAG_SIZING_MODE):
            sizing_mode = str(dpg.get_value(_TAG_SIZING_MODE) or "balanced").strip().lower()

        if dpg.does_item_exist(_TAG_CALCULATE_BTN):
            dpg.configure_item(_TAG_CALCULATE_BTN, enabled=False)
        thread = threading.Thread(
            target=self._run_calculate,
            args=(stake, sizing_mode),
            daemon=True,
            name="hedge-calc",
        )
        thread.start()

    def _run_calculate(self, stake_per_outcome: float, sizing_mode: str) -> None:
        calculator = self._calculator
        if calculator is None:
            self._bus.publish("HEDGE_CALC_ERROR", {"error": "Calculator is not configured"})
            return
        try:
            asyncio.run(
                calculator.calculate(
                    market=cast(HedgeMarket, self._resolved_market),
                    stake_per_outcome=stake_per_outcome,
                    research_snapshot=self._research_snapshot,
                    sizing_mode=sizing_mode,
                )
            )
        except Exception as exc:
            self._bus.publish("HEDGE_CALC_ERROR", {"error": f"{type(exc).__name__}: {exc}"})

    def _on_calc_result(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        self._calc_snapshot = HedgeCalculationSnapshot(
            market_id=str(data.get("market_id") or ""),
            stake_per_outcome=float(data.get("stake_per_outcome") or 0.0),
            outcome_a_label=str(data.get("outcome_a_label") or "A"),
            outcome_b_label=str(data.get("outcome_b_label") or "B"),
            entry_price_a=float(data.get("entry_price_a") or 0.0),
            entry_price_b=float(data.get("entry_price_b") or 0.0),
            size_a=float(data.get("size_a") or 0.0),
            size_b=float(data.get("size_b") or 0.0),
            total_capital=float(data.get("total_capital") or 0.0),
            gross_payout_a=float(data.get("gross_payout_a") or 0.0),
            gross_payout_b=float(data.get("gross_payout_b") or 0.0),
            fee_reserve_total=float(data.get("fee_reserve_total") or 0.0),
            slippage_reserve_total=float(data.get("slippage_reserve_total") or 0.0),
            net_if_a_wins=float(data.get("net_if_a_wins") or 0.0),
            net_if_b_wins=float(data.get("net_if_b_wins") or 0.0),
            worst_case_net=float(data.get("worst_case_net") or 0.0),
            best_case_net=float(data.get("best_case_net") or 0.0),
            executable=bool(data.get("executable")),
            quote_age_seconds=cast(float | None, data.get("quote_age_seconds")),
            sizing_mode=str(data.get("sizing_mode") or "balanced"),
            stake_a=float(data.get("stake_a") or 0.0),
            stake_b=float(data.get("stake_b") or 0.0),
            sizing_weight_a=float(data.get("sizing_weight_a") or 0.5),
            sizing_weight_b=float(data.get("sizing_weight_b") or 0.5),
            market_prob_a=float(data.get("market_prob_a") or 0.5),
            market_prob_b=float(data.get("market_prob_b") or 0.5),
            ev_net=float(data.get("ev_net") or 0.0),
            ev_roi=float(data.get("ev_roi") or 0.0),
            ev_score=float(data.get("ev_score") or 0.5),
            base_hybrid_score=float(data.get("base_hybrid_score") or 0.0),
            mc_risk_score=cast(float | None, data.get("mc_risk_score")),
            final_hybrid_score=float(data.get("final_hybrid_score") or 0.0),
            hybrid_label=str(data.get("hybrid_label") or "No Hedge"),
            execute_allowed=bool(data.get("execute_allowed")),
            mc_status=str(data.get("mc_status") or "not_run"),
            mc_expected_pnl=cast(float | None, data.get("mc_expected_pnl")),
            mc_expected_roi=cast(float | None, data.get("mc_expected_roi")),
            mc_prob_profit=cast(float | None, data.get("mc_prob_profit")),
            mc_prob_breakeven_or_better=cast(float | None, data.get("mc_prob_breakeven_or_better")),
            mc_p5_pnl=cast(float | None, data.get("mc_p5_pnl")),
            mc_p50_pnl=cast(float | None, data.get("mc_p50_pnl")),
            mc_p95_pnl=cast(float | None, data.get("mc_p95_pnl")),
            mc_cvar_95=cast(float | None, data.get("mc_cvar_95")),
            mc_max_draw_proxy=cast(float | None, data.get("mc_max_draw_proxy")),
            sizing_note=cast(str | None, data.get("sizing_note")),
        )

        label = display_hybrid_label(self._calc_snapshot.hybrid_label)
        self._calc_render_result(self._calc_snapshot, label)

        if dpg.does_item_exist(_TAG_CALCULATE_BTN):
            dpg.configure_item(_TAG_CALCULATE_BTN, enabled=True)
        if dpg.does_item_exist(_TAG_EXECUTE_BTN):
            dpg.configure_item(_TAG_EXECUTE_BTN, enabled=bool(self._calc_snapshot.execute_allowed))

    def _on_calc_error(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        self._calc_show_message(
            f"Calculation error: {data.get('error') or 'unknown'}",
            _COLOR_LOSS,
        )
        if dpg.does_item_exist(_TAG_CALCULATE_BTN):
            dpg.configure_item(_TAG_CALCULATE_BTN, enabled=True)
        if dpg.does_item_exist(_TAG_EXECUTE_BTN):
            dpg.configure_item(_TAG_EXECUTE_BTN, enabled=False)

    def _on_execute(self, _sender: Any = None, _app_data: Any = None) -> None:
        if self._execution_service is None or self._resolved_market is None or self._calc_snapshot is None:
            self._set_text_value(_TAG_ALERT_TEXT, "Cannot execute: missing snapshot or dependency.")
            return
        if dpg.does_item_exist(_TAG_EXECUTE_BTN):
            dpg.configure_item(_TAG_EXECUTE_BTN, enabled=False)
        thread = threading.Thread(target=self._run_execute, daemon=True, name="hedge-execute")
        thread.start()

    def _run_execute(self) -> None:
        execution_service = self._execution_service
        if execution_service is None:
            self._bus.publish("HEDGE_EXEC_ERROR", {"error": "Execution service is not configured"})
            return
        calc_snapshot = cast(HedgeCalculationSnapshot, self._calc_snapshot)
        try:
            asyncio.run(
                execution_service.execute(
                    market=cast(HedgeMarket, self._resolved_market),
                    stake_per_outcome=float(calc_snapshot.stake_per_outcome),
                    research_snapshot=self._research_snapshot,
                    sizing_mode=calc_snapshot.sizing_mode,
                )
            )
        except Exception as exc:
            self._bus.publish("HEDGE_EXEC_ERROR", {"error": f"{type(exc).__name__}: {exc}"})

    def _on_exec_result(self, _payload: Any) -> None:
        self._set_text_value(_TAG_ALERT_TEXT, "Execute success: both legs filled.")
        if dpg.does_item_exist(_TAG_EXECUTE_BTN):
            dpg.configure_item(_TAG_EXECUTE_BTN, enabled=True)
        self._refresh_quick_button_state()

    def _on_exec_error(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        message = str(data.get("error") or "Execution error")
        self._set_text_value(_TAG_ALERT_TEXT, message)
        if dpg.does_item_exist(_TAG_EXECUTE_BTN):
            dpg.configure_item(_TAG_EXECUTE_BTN, enabled=True)

    def _on_partial_fill_alert(self, _payload: Any) -> None:
        self._set_text_value(
            _TAG_ALERT_TEXT,
            "HEDGE_PARTIAL_FILL_ALERT: leg 1 filled but leg 2 failed. No auto-unwind was executed.",
        )
        if dpg.does_item_exist(_TAG_EXECUTE_BTN):
            dpg.configure_item(_TAG_EXECUTE_BTN, enabled=True)

    def _on_quick_hedge(self, _sender: Any = None, _app_data: Any = None) -> None:
        if self._quick_orchestrator is None:
            self._set_text_value(_TAG_ALERT_TEXT, "Quick Hedge orchestrator is not configured.")
            return
        raw_link = str(dpg.get_value(_TAG_LINK_INPUT) or "").strip()
        try:
            stake = float(dpg.get_value(_TAG_STAKE_INPUT))
        except (TypeError, ValueError):
            stake = 0.0
        if not is_supported_polymarket_link(raw_link) or stake <= 0.0:
            self._set_text_value(_TAG_ALERT_TEXT, "Quick Hedge requires valid link and stake > 0.")
            return
        sizing_mode = "balanced"
        if dpg.does_item_exist(_TAG_SIZING_MODE):
            sizing_mode = str(dpg.get_value(_TAG_SIZING_MODE) or "balanced").strip().lower()
        if dpg.does_item_exist(_TAG_QUICK_BTN):
            dpg.configure_item(_TAG_QUICK_BTN, enabled=False)
        started = bool(
            self._quick_orchestrator.run_preview_in_thread(
                market_link=raw_link,
                stake_per_outcome=stake,
                time_check_context=self._time_check_context,
                sizing_mode=sizing_mode,
            )
        )
        if not started:
            self._set_text_value(_TAG_ALERT_TEXT, "Quick Hedge is already running.")
            if dpg.does_item_exist(_TAG_QUICK_BTN):
                dpg.configure_item(_TAG_QUICK_BTN, enabled=True)

    def _on_quick_preview(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        self._quick_preview = data
        weight_a = float(data.get("sizing_weight_a") or 0.0)
        weight_b = float(data.get("sizing_weight_b") or 0.0)
        outcomes_raw = data.get("outcomes")
        outcomes: list[Any] = cast(list[Any], outcomes_raw) if isinstance(outcomes_raw, list) else []
        outcome_a = str(outcomes[0] or "A") if len(outcomes) > 0 else "A"
        outcome_b = str(outcomes[1] or "B") if len(outcomes) > 1 else "B"
        label = display_hybrid_label(str(data.get("hybrid_label") or "--"))
        summary = (
            f"Sizing mode: {data.get('sizing_mode') or 'balanced'}\n"
            f"Leg A ({outcome_a}): {float(data.get('stake_a') or 0.0):.4f} USDC ({weight_a:.1%})\n"
            f"Leg B ({outcome_b}): {float(data.get('stake_b') or 0.0):.4f} USDC ({weight_b:.1%})\n"
            f"Base Hybrid: {float(data.get('base_hybrid_score') or 0.0):.3f}\n"
            f"MC Risk: {float(data.get('mc_risk_score') or 0.0):.3f} ({data.get('mc_status') or 'not_run'})\n"
            f"Final Hybrid: {float(data.get('final_hybrid_score') or 0.0):.3f}\n"
            f"Recommendation: {label}\n"
            f"Execute allowed: {'Yes' if bool(data.get('execute_allowed')) else 'No'}\n"
            f"Worst-case net: {float(data.get('worst_case_net') or 0.0):.4f} USDC\n"
            f"Best-case net: {float(data.get('best_case_net') or 0.0):.4f} USDC\n"
            f"HRS: {float(data.get('hrs') or 0.0):.3f} ({data.get('hrs_label') or '--'})\n"
            f"Fee reserve: {float(data.get('fee_reserve_total') or 0.0):.4f} USDC\n"
            f"Slippage reserve: {float(data.get('slippage_reserve_total') or 0.0):.4f} USDC"
        )
        self._set_text_value(_TAG_QUICK_SUMMARY, summary)
        if dpg.does_item_exist(_TAG_QUICK_POPUP):
            dpg.configure_item(_TAG_QUICK_POPUP, show=True)
        if dpg.does_item_exist(_TAG_QUICK_BTN):
            dpg.configure_item(_TAG_QUICK_BTN, enabled=True)

    def _on_quick_confirm_click(self, _sender: Any = None, _app_data: Any = None) -> None:
        if dpg.does_item_exist(_TAG_QUICK_POPUP):
            dpg.configure_item(_TAG_QUICK_POPUP, show=False)
        self._bus.publish("HEDGE_QUICK_CONFIRMED", self._quick_preview or {})
        self._set_text_value(_TAG_ALERT_TEXT, "Quick Hedge confirmed. Executing...")
        self._quick_preview = None

    def _on_quick_cancel_click(self, _sender: Any = None, _app_data: Any = None) -> None:
        if dpg.does_item_exist(_TAG_QUICK_POPUP):
            dpg.configure_item(_TAG_QUICK_POPUP, show=False)
        self._bus.publish("HEDGE_QUICK_CANCELLED", self._quick_preview or {})
        self._set_text_value(_TAG_ALERT_TEXT, "Quick Hedge cancelled.")
        self._quick_preview = None
        self._refresh_quick_button_state()

    def _on_quick_cancelled(self, _payload: Any) -> None:
        self._refresh_quick_button_state()

    @staticmethod
    def _estimate_serp_results_count(raw_text: str) -> int:
        text = str(raw_text or "").strip()
        if not text:
            return 0
        line_hits = [line for line in text.splitlines() if str(line).strip().startswith("-")]
        if line_hits:
            return len(line_hits)
        return 1

    @staticmethod
    def _extract_serp_results_count(payload: dict[str, Any]) -> int | None:
        raw_count = payload.get("results_count")
        try:
            if raw_count is not None:
                return max(0, int(raw_count))
        except (TypeError, ValueError):
            pass
        raw_text = str(payload.get("raw") or "")
        if raw_text:
            return HedgePanel._estimate_serp_results_count(raw_text)
        return None

    @staticmethod
    def _candidate_to_dict(candidate: Any) -> dict[str, Any]:
        if isinstance(candidate, dict):
            return {str(k): v for k, v in cast(dict[Any, Any], candidate).items()}
        payload: dict[str, Any] = {}
        for key in (
            "market_id",
            "question",
            "home_team",
            "away_team",
            "home_odds",
            "away_odds",
            "elapsed_pct",
            "leading_odds",
            "sport",
        ):
            payload[key] = getattr(candidate, key, None)
        return payload

    @staticmethod
    def _read_pct(tag: str, *, default: float) -> float:
        try:
            value = float(dpg.get_value(tag))
        except Exception:
            value = default
        value = max(0.0, min(value, 100.0))
        if dpg.does_item_exist(tag):
            dpg.set_value(tag, value)
        return value / 100.0

    @staticmethod
    def _net_color(value: float) -> tuple[int, int, int]:
        """Green for profit, pink-red for loss."""
        return _COLOR_PROFIT if float(value) > 0.0 else _COLOR_LOSS

    def _calc_clear(self) -> None:
        """Clear all children of the calc result group."""
        if dpg.does_item_exist(_TAG_CALC_RESULT):
            dpg.delete_item(_TAG_CALC_RESULT, children_only=True)

    def _calc_show_message(self, text: str, color: tuple[int, int, int] = _COLOR_DIM) -> None:
        """Clear calc group and show a single-line message (validation/error)."""
        self._calc_clear()
        if dpg.does_item_exist(_TAG_CALC_RESULT):
            dpg.add_text(text, parent=_TAG_CALC_RESULT, color=color, wrap=880)

    def _calc_render_result(self, snap: "HedgeCalculationSnapshot", label: str) -> None:
        """Clear calc group and render Hybrid V2 summary plus P&L breakdown."""
        self._calc_clear()
        tag = _TAG_CALC_RESULT
        if not dpg.does_item_exist(tag):
            return

        def row(text: str, color: tuple[int, int, int]) -> None:
            dpg.add_text(text, parent=tag, color=color)

        research = self._research_snapshot
        row(f"Sizing mode: {snap.sizing_mode}", _MATRIX_TEXT_COLOR)
        row(
            f"Market baseline probs: A={snap.market_prob_a:.3f}, B={snap.market_prob_b:.3f}",
            _COLOR_MARKET_DATA,
        )
        if research is not None:
            row(
                f"Gemini probs: A={research.gemini_prob_a:.3f}, B={research.gemini_prob_b:.3f} (conf={research.gemini_confidence:.2f})",
                _MATRIX_TEXT_COLOR,
            )
            row(
                f"Model probs (anchored): A={research.model_prob_a:.3f}, B={research.model_prob_b:.3f}",
                _MATRIX_TEXT_COLOR,
            )

        row(
            f"Leg A ({snap.outcome_a_label}): {snap.stake_a:.4f} USDC ({snap.sizing_weight_a:.1%}) | price={snap.entry_price_a:.4f} size={snap.size_a:.4f}",
            _COLOR_MARKET_DATA,
        )
        row(
            f"Leg B ({snap.outcome_b_label}): {snap.stake_b:.4f} USDC ({snap.sizing_weight_b:.1%}) | price={snap.entry_price_b:.4f} size={snap.size_b:.4f}",
            _COLOR_MARKET_DATA,
        )
        dpg.add_spacer(height=2, parent=tag)

        row(f"total_capital    = {snap.total_capital:.4f} USDC", _COLOR_CAPITAL)
        row(f"fee_reserve      = {snap.fee_reserve_total:.4f} USDC", _COLOR_RESERVE)
        row(f"slippage_reserve = {snap.slippage_reserve_total:.4f} USDC", _COLOR_RESERVE)
        row(f"EV ROI           = {snap.ev_roi:.4%}", _MATRIX_TEXT_COLOR)
        row(f"EV Score         = {snap.ev_score:.4f}", _MATRIX_TEXT_COLOR)
        row(f"Base Hybrid      = {snap.base_hybrid_score:.4f}", _MATRIX_TEXT_COLOR)
        row(
            f"MC Risk          = {0.0 if snap.mc_risk_score is None else snap.mc_risk_score:.4f} ({snap.mc_status})",
            _MATRIX_TEXT_COLOR,
        )
        row(f"Final Hybrid     = {snap.final_hybrid_score:.4f}", _MATRIX_TEXT_COLOR)
        row(
            f"Execute Allowed  = {'Yes' if snap.execute_allowed else 'No'}",
            _COLOR_PROFIT if snap.execute_allowed else _COLOR_LOSS,
        )
        dpg.add_spacer(height=2, parent=tag)

        lbl_a = snap.outcome_a_label[:8]
        lbl_b = snap.outcome_b_label[:8]
        with dpg.group(parent=tag, horizontal=True):
            dpg.add_text(f"if {lbl_a} wins:", color=_COLOR_DIM)
            dpg.add_text(f"  {snap.net_if_a_wins:+.4f}", color=self._net_color(snap.net_if_a_wins))
            dpg.add_text("      ", color=_COLOR_DIM)
            dpg.add_text(f"if {lbl_b} wins:", color=_COLOR_DIM)
            dpg.add_text(f"  {snap.net_if_b_wins:+.4f}", color=self._net_color(snap.net_if_b_wins))

        if snap.mc_prob_profit is not None:
            row(f"MC Prob Profit   = {snap.mc_prob_profit:.2%}", _MATRIX_TEXT_COLOR)
        if snap.mc_p5_pnl is not None and snap.mc_p50_pnl is not None and snap.mc_p95_pnl is not None:
            row(
                f"MC P5/P50/P95    = {snap.mc_p5_pnl:+.4f} / {snap.mc_p50_pnl:+.4f} / {snap.mc_p95_pnl:+.4f} USDC",
                _MATRIX_TEXT_COLOR,
            )
        if snap.mc_cvar_95 is not None:
            row(f"MC CVaR95        = {snap.mc_cvar_95:+.4f} USDC", _MATRIX_TEXT_COLOR)

        with dpg.group(parent=tag, horizontal=True):
            dpg.add_text("worst-case (reference):", color=_COLOR_DIM)
            dpg.add_text(f"  {snap.worst_case_net:+.4f}", color=self._net_color(snap.worst_case_net))
            dpg.add_text("      best-case:", color=_COLOR_DIM)
            dpg.add_text(f"  {snap.best_case_net:+.4f}", color=self._net_color(snap.best_case_net))

        dpg.add_spacer(height=2, parent=tag)
        with dpg.group(parent=tag, horizontal=True):
            dpg.add_text("recommendation:", color=_COLOR_DIM)
            dpg.add_text(f"  {label}", color=self._recommendation_color(label))
        if snap.sizing_note:
            row(f"Sizing note      = {snap.sizing_note}", _COLOR_DIM)

    @staticmethod
    def _recommendation_color(label: str) -> tuple[int, int, int]:
        value = str(label or "").strip().lower()
        if value == "strong hedge":
            return (123, 237, 159)   # green
        if value == "marginal hedge":
            return (255, 214, 10)    # yellow
        if value == "below threshold":
            return (255, 140, 0)     # orange
        if value == "hedge exists - score too low":
            return (255, 140, 0)     # orange
        if value == "hedge exists":
            return (255, 140, 0)     # orange
        if value == "no hedge":
            return (247, 37, 133)    # pink
        return (220, 220, 220)

