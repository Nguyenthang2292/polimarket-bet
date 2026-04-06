from __future__ import annotations

from collections import deque
from datetime import datetime, timezone
from typing import Any, Callable, TypedDict

import dearpygui.dearpygui as dpg

from src.config import settings
from src.gui.event_bus import AppEventBus
from src.gui.models.control_proxy import ControlProxy
from src.gui.panels.base import BasePanel
from src.paper_trading.replay import MartingaleReplayEngine
from src.paper_trading.repository import PaperRepository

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
LOG_LEVELS = ("debug", "info", "warning", "error")
MAX_LOG_LINES = 500
VISIBLE_LOG_LINES = 200
LIVE_SIGNAL_LIMIT = 20
CLOSED_POSITION_LIMIT = 200
_ALLOWED_LIVE_SIGNAL_SOURCES = {"execution.worker", "live_trading.runtime"}
# AWS section constants (moved from aws.py)
QUEUE_NAMES = [
    "market_candidates",
    "enriched_signals",
    "trade_decisions",
    "execution_results",
]
METRIC_NAMES = ["DecisionCount", "GrokError", "OrderFill", "DailyPnL"]
LOG_FILTER_ACTIVE_COLORS: dict[str, dict[str, tuple[int, int, int, int]]] = {
    "debug": {
        "button": (124, 154, 195, 255),
        "hovered": (145, 174, 215, 255),
        "active": (106, 136, 176, 255),
        "text": (12, 18, 26, 255),
    },
    "info": {
        "button": (76, 201, 240, 255),
        "hovered": (104, 218, 250, 255),
        "active": (56, 181, 214, 255),
        "text": (0, 0, 0, 255),
    },
    "warning": {
        "button": (255, 214, 10, 255),
        "hovered": (255, 226, 76, 255),
        "active": (255, 190, 0, 255),
        "text": (0, 0, 0, 255),
    },
    "error": {
        "button": (255, 99, 132, 255),
        "hovered": (255, 122, 150, 255),
        "active": (233, 77, 112, 255),
        "text": (22, 0, 6, 255),
    },
}

_dpg_any: Any = dpg
TABLE_POLICY_STRETCH = getattr(_dpg_any, "mvTable_SizingStretchProp", 0)


class CircuitBreakerState(TypedDict):
    state: str
    failures: int
    threshold: int


class LiveStatusState(TypedDict):
    engine_state: str
    scan_state: str
    grok_status: str
    gemini_status: str


class ControlPanel(BasePanel):
    def __init__(
        self,
        bus: AppEventBus,
        proxy: ControlProxy,
        log_capture: Any | None = None,
        live_scan_controller: Any | None = None,
        open_orders_fetcher: Any | None = None,
        scan_controller: Any | None = None,
    ) -> None:
        super().__init__(bus, tag="panel_control")
        self._proxy = proxy
        self._log_capture = log_capture
        self._live_scan_controller = live_scan_controller if live_scan_controller is not None else scan_controller
        self._open_orders_fetcher = open_orders_fetcher
        self._open_orders_popup: Any | None = None
        self._signal_detail_popup: Any | None = None
        self._kill_switch_active = False
        self._subscriptions_bound = False
        self._active_risk_theme: Any | None = None
        self._inactive_risk_theme: Any | None = None
        self._log_active_level_themes: dict[str, Any] = {}
        self._log_inactive_theme: Any | None = None
        self._log_lines: deque[dict[str, Any]] = deque(maxlen=MAX_LOG_LINES)
        self._active_log_levels: set[str] = set(LOG_LEVELS)
        self._log_filter_text = ""
        self._live_status: LiveStatusState = {
            "engine_state": "STOPPED",
            "scan_state": "IDLE",
            "grok_status": "IDLE",
            "gemini_status": "IDLE",
        }
        self._current_live_signal: dict[str, Any] | None = None
        self._latest_live_signals: list[dict[str, Any]] = []
        self._pending_iching_results: dict[str, dict] = {}
        self._live_session: dict[str, Any] | None = None
        self._live_open_positions: list[dict[str, Any]] = []
        self._live_closed_positions: list[dict[str, Any]] = []
        self._replay_results: list[dict[str, Any]] = []
        self._paper_repository: PaperRepository | None = None
        self._replay_engine: MartingaleReplayEngine | None = None

    def build(self, visible: bool = True) -> None:
        self._ensure_themes()

        with dpg.child_window(tag=self._tag, show=visible, border=False):
            with dpg.group(horizontal=True):
                dpg.add_text("CONTROL PANEL", color=(247, 37, 133))
                dpg.add_spacer(width=8)
                dpg.add_button(label="?", width=28, callback=self._on_help, tag="control_help_button")

            dpg.add_separator()
            dpg.add_spacer(height=10)

            with dpg.group(horizontal=True):
                self._build_left_column()
                dpg.add_spacer(width=10)
                self._build_summary_box()

            dpg.add_spacer(height=10)
            self._build_live_monitoring_section()
            dpg.add_spacer(height=12)
            self._build_logs_section()
            dpg.add_spacer(height=12)
            self._build_aws_section()
            dpg.add_spacer(height=12)
            self._build_iching_section()

        self._bind_subscriptions()
        self._refresh_kill_switch(None)
        self._refresh_circuit_breaker(None)
        self._refresh_summary(None)
        self._apply_live_mode_state()
        self._update_risk_highlight(self._current_risk_profile())
        self._refresh_log_filter_button_state()
        self._render_live_status(None)
        self._render_current_live_signal()
        self._render_latest_signals()
        self._render_session_info(self._live_session)
        self._refresh_take_profit_state()
        self._render_open_positions(self._live_open_positions)
        self._render_closed_positions(self._live_closed_positions)
        self._render_replay_results(self._replay_results)
        self._redraw_logs()
        self._refresh_program_scan_controls()
        self._refresh_from_repository()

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
        # Keep the config summary compact so the live/log sections start higher.
        with dpg.child_window(width=360, height=390, border=True, no_scrollbar=True):
            dpg.add_text("CURRENT CONFIG", color=(76, 201, 240))
            dpg.add_separator()
            dpg.add_spacer(height=4)

            self._summary_row("Kill Switch", "sum_ks_status")
            self._summary_row("Circuit Breaker", "sum_cb_state")
            dpg.add_separator()
            self._summary_row("Risk Profile", "sum_risk_profile")
            self._summary_row("Dry Run", "sum_dry_run")
            self._summary_row("Martingale", "sum_martingale")
            self._summary_row("Paper Mode", "sum_paper")
            self._summary_row("I-Ching Filter", "sum_iching_filter")
            dpg.add_separator()
            self._summary_row("Strategy", "sum_strategy")
            self._summary_row("Sports Horizon", "sum_live_horizon")
            self._summary_row("Orders Refresh", "sum_live_refresh")
            self._summary_row("Repost Timeout", "sum_live_repost")
            self._summary_row("Reprice Ticks", "sum_live_ticks")
            dpg.add_separator()
            dpg.add_text("Live Positions", color=(181, 228, 140))
            self._summary_row("Open Positions", "pos_count")
            self._summary_row("Daily PnL", "pos_pnl")
            self._summary_row("Martingale Step", "pos_mart_step")
            with dpg.group(horizontal=True):
                dpg.add_text("Bankroll (USDC):")
                dpg.add_spacer(width=8)
                dpg.add_input_float(tag="pos_bankroll", default_value=0.0, width=100, step=0)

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
        dpg.add_button(
            label="Reset Circuit Breaker",
            callback=self._on_cb_reset,
            tag="cb_btn_reset",
        )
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
        with dpg.group(horizontal=True):
            with dpg.group():
                dpg.add_checkbox(
                    label="Martingale Enabled",
                    tag="martingale_toggle",
                    default_value=bool(settings.martingale_enabled),
                    callback=self._on_martingale_toggle,
                )
                dpg.add_checkbox(
                    label="I-Ching Filter",
                    tag="iching_filter_toggle",
                    default_value=bool(settings.iching_filter_enabled),
                    callback=self._on_iching_filter_toggle,
                )

            dpg.add_spacer(width=28)

            with dpg.group():
                dpg.add_checkbox(
                    label="Dry Run",
                    tag="dry_run_toggle",
                    default_value=bool(settings.dry_run),
                    callback=self._on_dry_run_toggle,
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
        self._attach_tooltip(
            "iching_filter_toggle",
            [
                "Enable final I-Ching gate before order execution.",
                "This toggle is in-memory only and resets from .env on restart.",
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

    def _build_live_monitoring_section(self) -> None:
        dpg.add_separator()
        dpg.add_spacer(height=8)
        dpg.add_text("LIVE TRADING", color=(76, 201, 240))
        dpg.add_separator()
        dpg.add_text("", tag="live_mode_notice", color=(255, 159, 67))
        dpg.add_spacer(height=4)

        with dpg.group(horizontal=True):
            dpg.add_text("Program Scan:", color=(255, 214, 10))
            dpg.add_button(label="START", tag="live_btn_start_scan", width=90, callback=self._on_start_scan)
            dpg.add_button(label="STOP", tag="live_btn_stop_scan", width=90, callback=self._on_stop_scan)
            dpg.add_spacer(width=10)
            dpg.add_text("Status:", color=(76, 201, 240))
            dpg.add_text("STOPPED", tag="live_program_scan_status")

        dpg.add_spacer(height=8)
        with dpg.group(horizontal=True):
            dpg.add_text("Engine:", color=(76, 201, 240))
            dpg.add_text("STOPPED", tag="live_engine_status")
            dpg.add_spacer(width=10)
            dpg.add_text("Scan:", color=(76, 201, 240))
            dpg.add_text("IDLE", tag="live_scan_state")
            dpg.add_spacer(width=10)
            dpg.add_text("Grok:", color=(76, 201, 240))
            dpg.add_text("IDLE", tag="live_api_grok_status")
            dpg.add_spacer(width=10)
            dpg.add_text("Gemini:", color=(76, 201, 240))
            dpg.add_text("IDLE", tag="live_api_gemini_status")

        dpg.add_spacer(height=8)
        dpg.add_text("Live Policy", color=(181, 228, 140))
        with dpg.group(horizontal=True):
            dpg.add_text("Horizon (h)")
            dpg.add_input_int(
                tag="live_cfg_horizon_hours",
                width=80,
                step=1,
                min_value=1,
                min_clamped=True,
                default_value=int(settings.sports_max_horizon_hours),
                callback=self._on_live_horizon_changed,
            )
            dpg.add_spacer(width=8)
            dpg.add_text("Refresh (s)")
            dpg.add_input_int(
                tag="live_cfg_refresh_sec",
                width=80,
                step=1,
                min_value=1,
                min_clamped=True,
                default_value=int(settings.live_orders_refresh_sec),
                callback=self._on_live_refresh_changed,
            )
            dpg.add_spacer(width=8)
            dpg.add_text("Repost (s)")
            dpg.add_input_int(
                tag="live_cfg_repost_timeout_sec",
                width=80,
                step=1,
                min_value=5,
                min_clamped=True,
                default_value=int(settings.maker_repost_timeout_sec),
                callback=self._on_live_repost_timeout_changed,
            )
            dpg.add_spacer(width=8)
            dpg.add_text("Ticks")
            dpg.add_input_int(
                tag="live_cfg_reprice_ticks",
                width=70,
                step=1,
                min_value=0,
                min_clamped=True,
                default_value=int(settings.maker_reprice_ticks),
                callback=self._on_live_reprice_ticks_changed,
            )

        self._build_take_profit_section()

        dpg.add_spacer(height=8)
        dpg.add_text("Current Signal", color=(255, 214, 10))
        with dpg.child_window(tag="live_signal_card", border=True, width=-1, height=180):
            with dpg.group(horizontal=True):
                signal_fields = [
                    ("Market", "live_signal_market"),
                    ("Action", "live_signal_action"),
                    ("Phase", "live_signal_phase"),
                    ("Confidence", "live_signal_confidence"),
                    ("Profile", "live_signal_profile"),
                    ("Agreement", "live_signal_agreement"),
                    ("Source Q", "live_signal_source_quality"),
                ]
                for idx, (label, tag) in enumerate(signal_fields):
                    with dpg.group():
                        dpg.add_text(label)
                        dpg.add_text("-", tag=tag)
                    if idx < len(signal_fields) - 1:
                        dpg.add_spacer(width=14)
            dpg.add_spacer(height=6)
            dpg.add_text("Summary")
            dpg.add_text("-", tag="live_signal_summary", wrap=-1)
            dpg.add_text("Reasons")
            dpg.add_input_text(
                tag="live_signal_reasons",
                default_value="-",
                multiline=True,
                readonly=True,
                width=-1,
                height=72,
            )

        dpg.add_spacer(height=8)
        with dpg.group(horizontal=True):
            dpg.add_text("Latest Signals", color=(255, 214, 10))
            dpg.add_text(f"(last {LIVE_SIGNAL_LIMIT})", color=(160, 160, 160))
        with dpg.child_window(tag="live_latest_signals_scroll", border=False, width=-1, height=220):
            with dpg.table(
                tag="live_latest_signals_table",
                header_row=True,
                borders_innerH=True,
                borders_outerH=True,
                borders_innerV=True,
                borders_outerV=True,
                row_background=True,
                resizable=True,
                scrollY=True,
                width=-1,
                policy=TABLE_POLICY_STRETCH,
            ):
                for label, weight in [
                    ("Time", 0.75),
                    ("Market", 0.75),
                    ("Phase", 0.70),
                    ("Action", 0.70),
                    ("Confidence", 0.70),
                    ("Agreement", 0.70),
                    ("Source Q", 0.70),
                    ("Profile", 0.75),
                    ("Reason Summary", 4.20),
                ]:
                    dpg.add_table_column(label=label, init_width_or_weight=weight)

        dpg.add_spacer(height=8)
        with dpg.group(horizontal=True):
            dpg.add_text("Session Info", color=(255, 214, 10))
            dpg.add_spacer(width=12)
            dpg.add_button(
                label="Open Orders",
                tag="live_btn_open_orders",
                callback=self._on_open_orders_clicked,
                width=120,
            )
        dpg.add_text("-", tag="live_session_info", wrap=-1)
        dpg.add_text("-", tag="live_exposure_status", wrap=-1)

        dpg.add_spacer(height=8)
        dpg.add_text("Open Exposure (Orders + Positions)", color=(123, 237, 159))
        with dpg.table(
            tag="live_open_table",
            header_row=True,
            borders_innerH=True,
            borders_outerH=True,
            borders_innerV=True,
            borders_outerV=True,
            row_background=True,
            resizable=True,
            width=-1,
        ):
            for label in ["Type", "State", "Market", "Side", "Entry", "Stake", "Current", "Unreal PnL", "Age", "Expires"]:
                dpg.add_table_column(label=label)

        dpg.add_spacer(height=8)
        dpg.add_text("Closed Positions", color=(76, 201, 240))
        with dpg.table(
            tag="live_closed_table",
            header_row=True,
            borders_innerH=True,
            borders_outerH=True,
            borders_innerV=True,
            borders_outerV=True,
            row_background=True,
            resizable=True,
            width=-1,
        ):
            for label in ["Market", "Side", "Entry", "Exit", "PnL", "Outcome", "Duration"]:
                dpg.add_table_column(label=label)

        dpg.add_spacer(height=8)
        dpg.add_text("Martingale Strategy Replay", color=(255, 214, 10))
        with dpg.group(horizontal=True):
            dpg.add_input_text(tag="live_replay_from", default_value=self._default_replay_start(), width=140)
            dpg.add_input_text(tag="live_replay_to", default_value=self._default_replay_end(), width=140)
            dpg.add_button(label="Run Replay", callback=self._on_run_replay, width=120, tag="live_btn_run_replay")

        with dpg.table(
            tag="live_replay_table",
            header_row=True,
            borders_innerH=True,
            borders_outerH=True,
            borders_innerV=True,
            borders_outerV=True,
            row_background=True,
            resizable=True,
            width=-1,
        ):
            for label in ["Strategy", "Total PnL", "Max DD", "Win Rate", "Max Consec Loss"]:
                dpg.add_table_column(label=label)

    def _build_take_profit_section(self) -> None:
        dpg.add_spacer(height=8)
        dpg.add_separator()
        dpg.add_spacer(height=4)
        dpg.add_text("Take Profit", color=(123, 237, 159))

        with dpg.group(horizontal=True):
            dpg.add_checkbox(
                label="Enable",
                tag="tp_enabled_toggle",
                default_value=False,
                callback=self._on_tp_enabled_toggle,
            )
            dpg.add_spacer(width=16)
            dpg.add_text("Target %:")
            dpg.add_input_float(
                tag="tp_target_pct_input",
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
            dpg.add_text("-", tag="tp_baseline_display")
            dpg.add_spacer(width=20)
            dpg.add_text("Session PnL%:")
            dpg.add_spacer(width=6)
            dpg.add_text("-", tag="tp_pnl_display")

    def _build_logs_section(self) -> None:
        dpg.add_separator()
        dpg.add_spacer(height=8)
        dpg.add_text("LOGS", color=(255, 214, 10))
        dpg.add_spacer(height=6)

        with dpg.group(horizontal=True):
            for level in LOG_LEVELS:
                dpg.add_button(
                    label=level.upper(),
                    tag=f"ctrl_log_filter_{level}",
                    callback=lambda _s, _a, value=level: self._toggle_log_level(value),
                    width=70,
                )
            dpg.add_input_text(
                tag="ctrl_log_filter_text",
                hint="filter...",
                width=220,
                callback=self._on_log_filter_text,
            )
            dpg.add_button(label="Clear", callback=self._clear_logs)

        dpg.add_spacer(height=4)
        dpg.add_input_text(
            tag="ctrl_log_output",
            default_value="",
            multiline=True,
            readonly=True,
            width=-1,
            height=300,
        )

    def _build_aws_section(self) -> None:
        dpg.add_separator()
        dpg.add_spacer(height=8)
        dpg.add_text("AWS STATUS", color=(76, 201, 240))
        dpg.add_separator()
        dpg.add_spacer(height=6)
        with dpg.table(
            header_row=False,
            resizable=True,
            policy=dpg.mvTable_SizingStretchProp,
            borders_innerV=True,
            borders_outerV=False,
            borders_innerH=False,
            borders_outerH=False,
            row_background=False,
            width=-1,
        ):
            dpg.add_table_column()
            dpg.add_table_column()
            dpg.add_table_column()

            with dpg.table_row():
                with dpg.child_window(border=True, height=170):
                    dpg.add_text("SQS Queue Depths", color=(76, 201, 240))
                    dpg.add_spacer(height=6)
                    for name in QUEUE_NAMES:
                        with dpg.group(horizontal=True):
                            dpg.add_text(f"{name}:")
                            dpg.add_text("-", tag=f"sqs_{name}")

                with dpg.child_window(border=True, height=170):
                    dpg.add_text("ECS Tasks", color=(76, 201, 240))
                    dpg.add_spacer(height=6)
                    dpg.add_text("-", tag="ecs_tasks_text", wrap=260)

                with dpg.child_window(border=True, height=170):
                    dpg.add_text("CloudWatch Metrics (last 1h)", color=(76, 201, 240))
                    dpg.add_spacer(height=6)
                    for metric in METRIC_NAMES:
                        with dpg.group(horizontal=True):
                            dpg.add_text(f"{metric}:")
                            dpg.add_text("-", tag=f"cw_{metric}")

    def _build_iching_section(self) -> None:
        dpg.add_separator()
        dpg.add_spacer(height=8)
        dpg.add_text("I-CHING FILTER", color=(181, 228, 140))
        dpg.add_separator()
        dpg.add_spacer(height=6)
        dpg.add_text("-", tag="iching_verdict_text")
        dpg.add_spacer(height=4)
        dpg.add_text("-", tag="iching_market_id")
        dpg.add_text("-", tag="iching_nhat_nguyet")
        dpg.add_text("-", tag="iching_the_ung")
        dpg.add_text("-", tag="iching_dong_haos")

    def _bind_subscriptions(self) -> None:
        if self._subscriptions_bound:
            return
        self._bus.subscribe("CONTROL_STATUS", self._refresh_kill_switch)
        self._bus.subscribe("CONTROL_STATUS", self._refresh_circuit_breaker)
        self._bus.subscribe("CONTROL_STATUS", self._refresh_summary)
        self._bus.subscribe("LOG_LINE", self._on_ctrl_log_line)
        self._bus.subscribe("DATA_UPDATED", self._on_data_updated)
        self._bus.subscribe("DATA_UPDATED", self._sync_ctrl_logs)
        self._bus.subscribe("AWS_STATUS", self._sync_ctrl_logs)
        self._bus.subscribe("AWS_STATUS", self._on_aws_status_full)
        self._bus.subscribe("LIVE_SIGNAL_EVENT", self._on_live_signal_event)
        self._bus.subscribe("LIVE_STATUS", self._on_live_status)
        self._bus.subscribe("LIVE_PROGRAM_SCAN_STATUS", self._on_program_scan_status)
        self._bus.subscribe("ICHING_RESULT", self._on_iching_result)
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
        if (
            self._active_risk_theme is not None
            and self._inactive_risk_theme is not None
            and self._log_inactive_theme is not None
            and len(self._log_active_level_themes) == len(LOG_LEVELS)
        ):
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

        with dpg.theme() as self._log_inactive_theme:
            with dpg.theme_component(dpg.mvButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (50, 50, 60, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (70, 70, 80, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (90, 90, 100, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Text, (150, 150, 150, 255))

        self._log_active_level_themes.clear()
        for level in LOG_LEVELS:
            palette = LOG_FILTER_ACTIVE_COLORS.get(level, LOG_FILTER_ACTIVE_COLORS["info"])
            with dpg.theme() as theme:
                with dpg.theme_component(dpg.mvButton):
                    dpg.add_theme_color(dpg.mvThemeCol_Button, palette["button"])
                    dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, palette["hovered"])
                    dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, palette["active"])
                    dpg.add_theme_color(dpg.mvThemeCol_Text, palette["text"])
            self._log_active_level_themes[level] = theme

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
        self._apply_live_mode_state()
        self._refresh_program_scan_controls()

    def _on_iching_filter_toggle(self, _sender: Any, app_data: Any) -> None:
        self._proxy.set_iching_filter_enabled(bool(app_data))
        self._refresh_summary(None)

    def _on_open_orders_clicked(self, *_args: Any) -> None:
        popup = self._ensure_open_orders_popup()
        if popup is None:
            self._append_log_record(
                {
                    "level": "warning",
                    "message": "Open orders popup unavailable: missing Polymarket credentials.",
                    "scope": "control",
                }
            )
            return
        popup.show()

    def _on_signal_row_clicked(self, _sender: Any, _app_data: Any, user_data: Any = None) -> None:
        if not isinstance(user_data, dict):
            return
        popup = self._ensure_signal_detail_popup()
        popup.show(dict(user_data))

    def _on_strategy_changed(self, _sender: Any, app_data: Any) -> None:
        self._proxy.set_martingale_strategy(str(app_data))
        self._refresh_summary(None)

    def _on_live_horizon_changed(self, _sender: Any, app_data: Any) -> None:
        self._proxy.set_sports_max_horizon_hours(int(app_data))
        if dpg.does_item_exist("live_cfg_horizon_hours"):
            dpg.set_value("live_cfg_horizon_hours", int(settings.sports_max_horizon_hours))
        self._refresh_summary(None)

    def _on_live_refresh_changed(self, _sender: Any, app_data: Any) -> None:
        self._proxy.set_live_orders_refresh_sec(int(app_data))
        if dpg.does_item_exist("live_cfg_refresh_sec"):
            dpg.set_value("live_cfg_refresh_sec", int(settings.live_orders_refresh_sec))
        self._refresh_summary(None)

    def _on_live_repost_timeout_changed(self, _sender: Any, app_data: Any) -> None:
        self._proxy.set_maker_repost_timeout_sec(int(app_data))
        if dpg.does_item_exist("live_cfg_repost_timeout_sec"):
            dpg.set_value("live_cfg_repost_timeout_sec", int(settings.maker_repost_timeout_sec))
        self._refresh_summary(None)

    def _on_live_reprice_ticks_changed(self, _sender: Any, app_data: Any) -> None:
        self._proxy.set_maker_reprice_ticks(int(app_data))
        if dpg.does_item_exist("live_cfg_reprice_ticks"):
            dpg.set_value("live_cfg_reprice_ticks", int(settings.maker_reprice_ticks))
        self._refresh_summary(None)

    def _on_tp_enabled_toggle(self, _sender: Any, app_data: Any) -> None:
        self._proxy.set_take_profit_enabled(bool(app_data))
        self._refresh_take_profit_state()

    def _on_tp_target_pct_changed(self, _sender: Any, app_data: Any) -> None:
        self._proxy.set_take_profit_pct(float(app_data))
        self._refresh_take_profit_state()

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
        else:
            active = bool(self._proxy.kill_switch_active())
            self._kill_switch_active = active

        text = "Status: ACTIVE" if active else "Status: INACTIVE"
        color = (247, 37, 133) if active else (123, 237, 159)
        self._set_text_value("ks_status_text", text)
        self._set_text_color("ks_status_text", color)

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
        self._set_text_value("cb_state_text", f"State: {state['state']} ({state['failures']}/{state['threshold']} failures)")
        self._set_text_color("cb_state_text", color)

        threshold = state["threshold"] or 1
        progress = state["failures"] / threshold
        if dpg.does_item_exist("cb_progress"):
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

        self._set_text_value("sum_ks_status", "ACTIVE" if kill_switch_active else "INACTIVE")
        self._set_text_value("sum_cb_state", f"{cb_state['state']} ({cb_state['failures']}/{cb_state['threshold']})")
        self._set_text_value("sum_risk_profile", self._current_risk_profile())
        self._set_text_value("sum_dry_run", "ON" if bool(settings.dry_run) else "OFF")
        self._set_text_value("sum_martingale", "ON" if bool(settings.martingale_enabled) else "OFF")
        self._set_text_value("sum_paper", "ON" if bool(settings.paper_mode) else "OFF")
        self._set_text_value("sum_iching_filter", "ON" if bool(settings.iching_filter_enabled) else "OFF")
        self._set_text_value("sum_strategy", self._current_strategy())
        self._set_text_value("sum_live_horizon", f"{int(settings.sports_max_horizon_hours)}h")
        self._set_text_value("sum_live_refresh", f"{int(settings.live_orders_refresh_sec)}s")
        self._set_text_value("sum_live_repost", f"{int(settings.maker_repost_timeout_sec)}s")
        self._set_text_value("sum_live_ticks", str(int(settings.maker_reprice_ticks)))
        self._refresh_take_profit_state()
        self._apply_live_mode_state()

    def _refresh_take_profit_state(self) -> None:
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

        if dpg.does_item_exist("tp_enabled_toggle"):
            dpg.set_value("tp_enabled_toggle", enabled)
        if dpg.does_item_exist("tp_target_pct_input"):
            dpg.set_value("tp_target_pct_input", target_pct)

        baseline_text = f"{baseline:.2f}" if baseline is not None else "-"
        if dpg.does_item_exist("tp_baseline_display"):
            dpg.set_value("tp_baseline_display", baseline_text)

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
        if dpg.does_item_exist("tp_pnl_display"):
            dpg.set_value("tp_pnl_display", pnl_text)

    def _on_ctrl_log_line(self, payload: dict[str, Any] | None) -> None:
        self._append_log_payload(payload)

    def _sync_ctrl_logs(self, payload: dict[str, Any] | None) -> None:
        self._drain_log_capture()
        self._append_log_payload(payload)

    def _on_aws_status_full(self, payload: dict[str, Any] | None) -> None:
        data = self._payload_dict(payload)
        if not data:
            return

        # SQS depths
        depths = data.get("depths", {})
        for name in QUEUE_NAMES:
            value = depths.get(name, -1)
            text = str(value) if value >= 0 else "ERR"
            color = (247, 37, 133) if value < 0 else (255, 214, 10) if value > 10 else (123, 237, 159)
            self._set_text_value(f"sqs_{name}", text)
            self._set_text_color(f"sqs_{name}", color)

        # ECS tasks
        tasks = data.get("tasks", [])
        if isinstance(tasks, list) and tasks:
            lines = "\n".join(f"  {task.get('name', '-')}: {task.get('status', '-')}" for task in tasks if isinstance(task, dict))
            self._set_text_value("ecs_tasks_text", lines or "  No tasks found")
        else:
            self._set_text_value("ecs_tasks_text", "  No tasks found")

        # CloudWatch metrics
        metrics = data.get("metrics", {})
        for metric in METRIC_NAMES:
            value = metrics.get(metric)
            self._set_text_value(f"cw_{metric}", f"{value:.2f}" if value is not None else "-")

        # pos_pnl (Daily PnL from CloudWatch — previously in PositionsPanel._on_aws_status)
        pnl = metrics.get("DailyPnL")
        if pnl is not None:
            color = (123, 237, 159) if pnl >= 0 else (247, 37, 133)
            self._set_text_value("pos_pnl", f"{pnl:+.2f} USDC")
            self._set_text_color("pos_pnl", color)

    def _on_log_filter_text(self, _sender: Any, app_data: Any) -> None:
        self._log_filter_text = str(app_data or "").strip().lower()
        self._redraw_logs()

    def _toggle_log_level(self, level: str) -> None:
        normalized = self._normalize_log_level(level)
        if normalized in self._active_log_levels:
            self._active_log_levels.discard(normalized)
        else:
            self._active_log_levels.add(normalized)
        self._refresh_log_filter_button_state()
        self._redraw_logs()

    def _clear_logs(self, *_args: object) -> None:
        self._log_lines.clear()
        self._redraw_logs()

    def _refresh_log_filter_button_state(self) -> None:
        for level in LOG_LEVELS:
            tag = f"ctrl_log_filter_{level}"
            if dpg.does_item_exist(tag):
                if level in self._active_log_levels:
                    theme = self._log_active_level_themes.get(level)
                else:
                    theme = self._log_inactive_theme
                if theme is not None:
                    dpg.bind_item_theme(tag, theme)

    def _append_log_payload(self, payload: Any) -> None:
        entries = self._extract_log_entries(payload)
        if not entries:
            return
        for entry in entries:
            self._log_lines.append(entry)
        self._redraw_logs()

    def _extract_log_entries(self, payload: Any) -> list[dict[str, Any]]:
        if payload is None:
            return []
        if isinstance(payload, list):
            entries: list[dict[str, Any]] = []
            for item in payload:
                entries.extend(self._extract_log_entries(item))
            return entries

        if hasattr(payload, "model_dump"):
            try:
                payload = payload.model_dump()  # type: ignore[call-arg]
            except Exception:
                payload = {}

        if not isinstance(payload, dict):
            payload = {"message": str(payload)}

        entries: list[dict[str, Any]] = []
        if any(key in payload for key in ("message", "summary", "event", "level", "timestamp", "created_at", "updated_at")):
            entry = self._normalize_log_record(payload)
            if entry is not None:
                entries.append(entry)

        for nested_key in ("logs", "log_lines", "records", "events"):
            nested = payload.get(nested_key)
            if isinstance(nested, list):
                for item in nested:
                    entries.extend(self._extract_log_entries(item))

        return entries

    def _redraw_logs(self) -> None:
        visible = [
            line
            for line in self._log_lines
            if line["level"] in self._active_log_levels
            and (not self._log_filter_text or self._log_filter_text in self._format_log_record(line).lower())
        ]
        text = "\n".join(self._format_log_record(line) for line in visible[-VISIBLE_LOG_LINES:])
        self._set_text_value("ctrl_log_output", text)

    def _on_live_status(self, payload: dict[str, Any] | None) -> None:
        data = self._payload_dict(payload)
        if not data:
            return

        state = dict(self._live_status)
        if any(key in data for key in ("engine_state", "state", "status", "running", "active")):
            state["engine_state"] = self._normalize_engine_state(data, fallback=state["engine_state"])
        if any(key in data for key in ("scan_state", "phase")):
            state["scan_state"] = self._normalize_scan_state(data, fallback=state["scan_state"])
        if "grok_status" in data or "grok" in data:
            state["grok_status"] = self._normalize_api_status(data.get("grok_status", data.get("grok")))
        if "gemini_status" in data or "gemini" in data:
            state["gemini_status"] = self._normalize_api_status(data.get("gemini_status", data.get("gemini")))

        api_statuses = data.get("api_statuses")
        if isinstance(api_statuses, dict):
            if "grok" in api_statuses:
                state["grok_status"] = self._normalize_api_status(api_statuses.get("grok"))
            if "gemini" in api_statuses:
                state["gemini_status"] = self._normalize_api_status(api_statuses.get("gemini"))

        self._live_status = state
        self._render_live_status(data)

    def _on_program_scan_status(self, payload: dict[str, Any] | None) -> None:
        self._refresh_program_scan_controls(payload)

    def _on_live_signal_event(self, payload: dict[str, Any] | None) -> None:
        data = self._payload_dict(payload)
        if not data:
            return
        source = str(data.get("source") or "").strip().lower()
        if source not in _ALLOWED_LIVE_SIGNAL_SOURCES:
            return

        signal = self._normalize_signal_record(data)
        market_key = str(signal.get("market_id") or "")
        if market_key in self._pending_iching_results:
            signal.update(self._pending_iching_results[market_key])
        self._current_live_signal = signal
        self._latest_live_signals.append(signal)
        self._latest_live_signals = self._latest_live_signals[-LIVE_SIGNAL_LIMIT:]
        self._render_current_live_signal()
        self._render_latest_signals()

    def _on_iching_result(self, payload: dict[str, Any] | None) -> None:
        data = self._payload_dict(payload)
        if not data:
            return

        verdict = str(data.get("verdict", "?")).upper()
        market_id = data.get("market_id", "-")
        nhat_than = data.get("nhat_than", "-")
        nguyet_lenh = data.get("nguyet_lenh", "-")
        the_vi_tri = data.get("the_vi_tri")
        ung_vi_tri = data.get("ung_vi_tri")
        dong_haos_raw = data.get("dong_haos", [])
        dong_haos = [str(item) for item in dong_haos_raw] if isinstance(dong_haos_raw, list) else []

        if verdict == "YES":
            verdict_text = "YES - NEN VAO LENH"
            verdict_color = (123, 237, 159)
        elif verdict == "NO":
            verdict_text = "NO - KHONG VAO LENH"
            verdict_color = (247, 37, 133)
        else:
            verdict_text = "?"
            verdict_color = (255, 214, 10)

        self._set_text_value("iching_verdict_text", verdict_text)
        self._set_text_color("iching_verdict_text", verdict_color)
        self._set_text_value("iching_market_id", f"Market: {market_id}")
        self._set_text_value("iching_nhat_nguyet", f"Nhat Than: {nhat_than}   Nguyet Lenh: {nguyet_lenh}")
        the_text = f"Hao {the_vi_tri}" if the_vi_tri else "-"
        ung_text = f"Hao {ung_vi_tri}" if ung_vi_tri else "-"
        self._set_text_value("iching_the_ung", f"The: {the_text}   Ung: {ung_text}")
        dong_text = ", ".join(dong_haos) if dong_haos else "khong co"
        self._set_text_value("iching_dong_haos", f"Hao dong: {dong_text}")

        market_key = str(market_id)
        iching_fields = {
            "iching_verdict": verdict,
            "iching_nhat_than": nhat_than,
            "iching_nguyet_lenh": nguyet_lenh,
            "iching_the_vi_tri": the_vi_tri,
            "iching_ung_vi_tri": ung_vi_tri,
            "iching_dong_haos": list(dong_haos),
        }

        # Cache for signals that arrive after the I-Ching result (common case).
        self._pending_iching_results[market_key] = iching_fields
        if len(self._pending_iching_results) > LIVE_SIGNAL_LIMIT:
            oldest_key = next(iter(self._pending_iching_results))
            del self._pending_iching_results[oldest_key]

        for signal in self._latest_live_signals:
            if str(signal.get("market_id") or "") == market_key:
                signal.update(iching_fields)

        if self._current_live_signal is not None and str(self._current_live_signal.get("market_id") or "") == market_key:
            self._current_live_signal.update(iching_fields)

    def _on_data_updated(self, payload: dict[str, Any] | None) -> None:
        data = self._payload_dict(payload)
        if not data:
            return

        session = self._extract_session_payload(data)
        if session is not None:
            self._live_session = self._merge_session_payload(session)
            self._render_session_info(self._live_session)

        account_balance = data.get("account_balance")
        if isinstance(account_balance, dict):
            merged = dict(self._live_session) if isinstance(self._live_session, dict) else {}
            merged.update(account_balance)
            self._live_session = merged
            self._render_session_info(self._live_session)
        self._refresh_take_profit_state()

        live_exposure_rows: list[dict[str, Any]] | None = None
        raw_live_rows = data.get("live_exposure_rows")
        if isinstance(raw_live_rows, list):
            live_exposure_rows = [row for row in raw_live_rows if isinstance(row, dict)]

        open_positions, closed_positions = self._extract_positions_payload(data)
        if live_exposure_rows is not None:
            self._live_open_positions = live_exposure_rows
            self._render_open_positions(live_exposure_rows)
        elif open_positions is not None:
            self._live_open_positions = open_positions
            self._render_open_positions(open_positions)
        if closed_positions is not None:
            self._live_closed_positions = closed_positions[-CLOSED_POSITION_LIMIT:]
            self._render_closed_positions(self._live_closed_positions)
        self._render_live_exposure_status(data)

        # Positions summary (previously in PositionsPanel._on_data_updated)
        positions_for_summary = self._live_open_positions
        if live_exposure_rows is None and open_positions is not None:
            positions_for_summary = open_positions
        self._set_text_value("pos_count", str(len(positions_for_summary)))

        session_for_summary = self._live_session if isinstance(self._live_session, dict) else session
        if isinstance(session_for_summary, dict):
            step = session_for_summary.get("step", 0)
            max_steps = session_for_summary.get("max_steps", "?")
            self._set_text_value("pos_mart_step", f"{step}/{max_steps}")
        else:
            self._set_text_value("pos_mart_step", "-")

        replay_results = data.get("replay_results")
        if isinstance(replay_results, list):
            self._replay_results = [self._normalize_replay_result(item) for item in replay_results if item is not None]
            self._render_replay_results(self._replay_results)

    def _render_live_status(self, payload: dict[str, Any] | None = None) -> None:
        state = dict(self._live_status)
        if isinstance(payload, dict):
            if "engine_state" in payload or "state" in payload or "status" in payload or "running" in payload or "active" in payload:
                state["engine_state"] = self._normalize_engine_state(payload, fallback=state["engine_state"])
            if "scan_state" in payload or "phase" in payload:
                state["scan_state"] = self._normalize_scan_state(payload, fallback=state["scan_state"])
            if "grok_status" in payload or "grok" in payload:
                state["grok_status"] = self._normalize_api_status(payload.get("grok_status", payload.get("grok")))
            if "gemini_status" in payload or "gemini" in payload:
                state["gemini_status"] = self._normalize_api_status(payload.get("gemini_status", payload.get("gemini")))

        self._set_text_value("live_engine_status", state["engine_state"])
        self._set_text_color("live_engine_status", self._status_color(state["engine_state"]))
        self._set_text_value("live_scan_state", state["scan_state"])
        self._set_text_color("live_scan_state", self._status_color(state["scan_state"]))
        self._set_text_value("live_api_grok_status", state["grok_status"])
        self._set_text_color("live_api_grok_status", self._status_color(state["grok_status"]))
        self._set_text_value("live_api_gemini_status", state["gemini_status"])
        self._set_text_color("live_api_gemini_status", self._status_color(state["gemini_status"]))

    def _render_current_live_signal(self) -> None:
        signal = self._current_live_signal or {}
        self._set_text_value("live_signal_market", signal.get("market_id", "-"))
        self._set_text_value("live_signal_phase", signal.get("phase", "-"))
        self._set_text_value("live_signal_profile", signal.get("profile", "-"))
        self._set_text_value("live_signal_action", signal.get("action", "-"))
        self._set_text_color("live_signal_action", self._action_color(signal.get("action")))
        self._set_text_value("live_signal_confidence", self._format_ratio(signal.get("confidence_score")))
        self._set_text_value("live_signal_agreement", self._format_ratio(signal.get("agreement_ratio")))
        self._set_text_value("live_signal_source_quality", self._format_ratio(signal.get("source_quality")))
        self._set_text_value("live_signal_summary", signal.get("summary") or "-")
        self._set_text_value("live_signal_reasons", self._format_reasons(signal.get("reasons")))

    def _render_latest_signals(self) -> None:
        self._clear_table("live_latest_signals_table")
        signals = self._latest_live_signals[-LIVE_SIGNAL_LIMIT:]
        if not signals:
            self._render_placeholder_row("live_latest_signals_table", 9, "No live signals yet")
            return
        for signal in reversed(signals):
            with dpg.table_row(parent="live_latest_signals_table"):
                dpg.add_selectable(
                    label=str(signal.get("display_time", "-")),
                    callback=self._on_signal_row_clicked,
                    user_data=signal,
                    span_columns=False,
                )
                dpg.add_text(str(signal.get("market_id", "-")))
                dpg.add_text(str(signal.get("phase", "-")))
                dpg.add_text(str(signal.get("action", "-")))
                dpg.add_text(self._format_ratio(signal.get("confidence_score")))
                dpg.add_text(self._format_ratio(signal.get("agreement_ratio")))
                dpg.add_text(self._format_ratio(signal.get("source_quality")))
                dpg.add_text(str(signal.get("profile", "-")))
                dpg.add_text(str(signal.get("summary_short", "-")))
    def _render_session_info(self, session: dict[str, Any] | None) -> None:
        if not session:
            self._set_text_value("live_session_info", "No live session data")
            return

        lines: list[str] = []

        # ── Balance fields ──
        wallet_balance = self._first_float(session, "wallet_balance")
        clob_balance = self._first_float(session, "clob_balance")
        account_balance = self._first_float(session, "account_balance")
        account_allowance = self._first_float(session, "account_allowance")

        # ── Session bankroll fields (from martingale session) ──
        bankroll_value = self._first_float(session, "current_bankroll", "bankroll", "starting_bankroll")
        starting_bankroll = self._first_float(session, "starting_bankroll", "initial_bankroll", "bankroll")
        allocated = self._first_float(
            session,
            "allocated_usdc",
            "allocated_bankroll",
            "allocated",
            "stake_allocated",
        )
        # Bankroll priority:
        #   1. CLOB balance (actual deposited funds — most authoritative for live trading)
        #   2. Session's current_bankroll / bankroll from DynamoDB
        #   3. Session's starting_bankroll (configured plan)
        #   4. account_balance fallback
        clob_for_bankroll = clob_balance if (clob_balance is not None and clob_balance > 0) else None
        effective_bankroll = (
            clob_for_bankroll
            if clob_for_bankroll is not None
            else (bankroll_value if bankroll_value is not None else starting_bankroll)
        )
        if effective_bankroll is None:
            effective_bankroll = account_balance

        # When CLOB balance is available, recalculate Available from it directly
        # so Bankroll and Available are always consistent.
        # Only fall back to the session's remaining_bankroll when CLOB is unknown.
        if clob_for_bankroll is not None and allocated is not None:
            available = clob_for_bankroll - allocated
        else:
            available = self._first_float(
                session,
                "available_usdc",
                "available_bankroll",
                "available",
                "remaining_bankroll",
            )
            if available is None and effective_bankroll is not None and allocated is not None:
                available = effective_bankroll - allocated

        trades = self._first_int(session, "total_trades", "trades", "trade_count")
        wins = self._first_int(session, "wins", "win_count")
        losses = self._first_int(session, "losses", "loss_count")
        win_rate = self._first_float(session, "win_rate", "winrate")
        total_pnl = self._first_float(session, "total_pnl", "pnl", "pnl_realized")
        max_dd = self._first_float(session, "max_drawdown", "drawdown")

        # ── Line 1: Bankroll ──
        bankroll_text = f"${effective_bankroll:,.2f}" if effective_bankroll is not None else "-"
        allocated_text = f"${allocated:,.2f}" if allocated is not None else "-"
        available_text = f"${available:,.2f}" if available is not None else "-"
        lines.append(f"Bankroll: {bankroll_text} | Allocated: {allocated_text} | Available: {available_text}")

        # ── Line 2: Wallet & CLOB balances ──
        wallet_text = f"${wallet_balance:,.2f}" if wallet_balance is not None else "-"
        clob_text = f"${clob_balance:,.2f}" if clob_balance is not None else (
            f"${account_balance:,.2f}" if account_balance is not None else "-"
        )
        allowance_text: str
        if account_allowance is not None:
            if account_allowance == float("inf"):
                allowance_text = "Unlimited"
            else:
                allowance_text = f"${account_allowance:,.2f}"
        else:
            allowance_text = "-"
        lines.append(f"Wallet: {wallet_text} | CLOB: {clob_text} | Allowance: {allowance_text}")

        # ── Warning if wallet has no funds ──
        has_no_funds = (
            (wallet_balance is not None and wallet_balance == 0)
            and (clob_balance is not None and clob_balance == 0)
        )
        if has_no_funds:
            lines.append("[!] Wallet empty — deposit USDC (Polygon) to trade")

        # ── Trades ──
        if trades is not None or wins is not None or losses is not None or win_rate is not None:
            lines.append(
                "Trades: {trades} | Wins: {wins} | Losses: {losses} | Win Rate: {win_rate}".format(
                    trades=trades if trades is not None else "-",
                    wins=wins if wins is not None else "-",
                    losses=losses if losses is not None else "-",
                    win_rate=f"{win_rate * 100:.1f}%" if win_rate is not None else "-",
                )
            )

        if total_pnl is not None or max_dd is not None:
            lines.append(
                "PnL: {pnl} | Max DD: {dd}".format(
                    pnl=f"{total_pnl:+.2f}" if total_pnl is not None else "-",
                    dd=f"{max_dd * 100:.2f}%" if max_dd is not None else "-",
                )
            )

        session_id = session.get("session_id")
        if session_id:
            lines.append(f"Session ID: {session_id}")

        self._set_text_value("live_session_info", "\n".join(lines))

    def _render_live_exposure_status(self, payload: dict[str, Any] | None) -> None:
        if not dpg.does_item_exist("live_exposure_status"):
            return
        data = payload if isinstance(payload, dict) else {}
        is_stale = bool(data.get("live_exposure_is_stale", False))
        last_error = str(data.get("live_exposure_last_error") or "").strip()
        last_success = str(data.get("live_exposure_last_success_at") or "").strip()

        if is_stale:
            text = "Open orders status: STALE snapshot"
            if last_success:
                text += f" | last success: {last_success}"
            if last_error:
                text += f" | error: {last_error}"
            self._set_text_value("live_exposure_status", text)
            self._set_text_color("live_exposure_status", (255, 214, 10))
            return

        text = "Open orders status: LIVE"
        if last_success:
            text += f" | last success: {last_success}"
        self._set_text_value("live_exposure_status", text)
        self._set_text_color("live_exposure_status", (123, 237, 159))

    def _merge_session_payload(self, incoming: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(self._live_session, dict):
            return dict(incoming)

        merged = dict(self._live_session)
        for key, value in incoming.items():
            if value is not None:
                merged[key] = value
        return merged

    def _render_open_positions(self, positions: list[dict[str, Any]]) -> None:
        self._clear_table("live_open_table")
        if not positions:
            self._render_placeholder_row("live_open_table", 10, "No open exposure")
            return

        now = datetime.now(timezone.utc)
        for position in positions:
            row_type = str(position.get("row_type") or "OPEN_POSITION").upper()
            state = str(position.get("state") or ("LIVE" if row_type == "OPEN_ORDER" else "OPEN")).upper()
            market = str(position.get("market_id") or position.get("question") or position.get("asset_id") or "-")
            side = str(position.get("side") or "-")
            entry_price = position.get("entry_price", position.get("price"))
            stake = position.get("stake_usdc", position.get("size"))
            current_price = position.get("current_price", position.get("mark_price", position.get("price")))
            row_opened_at = position.get("opened_at", position.get("created_at"))
            row_resolve = position.get("resolve_time", position.get("expires_at", position.get("end_date")))
            pnl = self._first_float(position, "unrealized_pnl", "pnl_unrealized", "pnl")

            with dpg.table_row(parent="live_open_table"):
                dpg.add_text("OPEN ORDER" if row_type == "OPEN_ORDER" else "OPEN POSITION")
                dpg.add_text(state)
                dpg.add_text(market)
                dpg.add_text(side)
                dpg.add_text(self._format_price(entry_price))
                dpg.add_text(self._format_money(stake))
                dpg.add_text(self._format_price(current_price))
                if pnl is None:
                    dpg.add_text("-")
                else:
                    pnl_color = (123, 237, 159) if pnl >= 0 else (247, 37, 133)
                    dpg.add_text(f"{pnl:+.2f}", color=pnl_color)
                dpg.add_text(self._compute_age(row_opened_at, now))
                expires_text, expires_color = self._compute_time_to_close(row_resolve, now)
                if expires_color is None:
                    dpg.add_text(expires_text)
                else:
                    dpg.add_text(expires_text, color=expires_color)

    def _render_closed_positions(self, positions: list[dict[str, Any]]) -> None:
        self._clear_table("live_closed_table")
        if not positions:
            self._render_placeholder_row("live_closed_table", 7, "No closed positions")
            return

        for position in positions[-CLOSED_POSITION_LIMIT:]:
            with dpg.table_row(parent="live_closed_table"):
                dpg.add_text(str(position.get("market_id", "-")))
                dpg.add_text(str(position.get("side", "-")))
                dpg.add_text(self._format_price(position.get("entry_price")))
                dpg.add_text(self._format_price(position.get("exit_price", position.get("close_price"))))
                pnl = self._first_float(position, "pnl_realized", "realized_pnl", "pnl")
                pnl_value = pnl if pnl is not None else 0.0
                pnl_color = (123, 237, 159) if pnl_value >= 0 else (247, 37, 133)
                dpg.add_text(f"{pnl_value:+.2f}", color=pnl_color)
                dpg.add_text(str(position.get("resolve_outcome") or position.get("outcome") or "-"))
                opened_at = self._parse_datetime(position.get("opened_at"))
                resolved_at = self._parse_datetime(position.get("resolved_at") or position.get("closed_at"))
                duration = self._compute_duration(opened_at, resolved_at) if opened_at else "-"
                dpg.add_text(duration)

    def _render_replay_results(self, results: list[dict[str, Any]]) -> None:
        self._clear_table("live_replay_table")
        if not results:
            self._render_placeholder_row("live_replay_table", 5, "No replay results")
            return

        for result in results:
            with dpg.table_row(parent="live_replay_table"):
                dpg.add_text(str(result.get("strategy", "-")))
                total_pnl = self._first_float(result, "total_pnl")
                dpg.add_text(f"{total_pnl:+.2f}" if total_pnl is not None else "-")
                max_dd = self._first_float(result, "max_drawdown")
                dpg.add_text(f"{max_dd * 100:.2f}%" if max_dd is not None else "-")
                win_rate = self._first_float(result, "win_rate")
                dpg.add_text(f"{win_rate * 100:.1f}%" if win_rate is not None else "-")
                dpg.add_text(str(result.get("max_consecutive_losses", "-")))

    def _on_run_replay(self, *_args) -> None:
        replay_engine = self._ensure_replay_engine()
        if replay_engine is None:
            self._append_log_record({"level": "warning", "message": "Replay engine unavailable", "scope": "control"})
            return

        try:
            from_dt = self._parse_replay_date(dpg.get_value("live_replay_from"))
            to_dt = self._parse_replay_date(dpg.get_value("live_replay_to"), end_of_day=True)
        except Exception:
            self._append_log_record({"level": "warning", "message": "Invalid replay date format. Use YYYY-MM-DD", "scope": "control"})
            return

        session = self._get_active_session()
        session_id = session.get("session_id") if session else None
        starting_bankroll = self._first_float(session or {}, "starting_bankroll", "current_bankroll", "bankroll")
        if starting_bankroll is None:
            starting_bankroll = 1000.0
        base_stake = max(1.0, starting_bankroll * 0.01)

        try:
            results = replay_engine.run_replay(
                from_dt=from_dt,
                to_dt=to_dt,
                session_id=str(session_id) if session_id else None,
                starting_bankroll=starting_bankroll,
                base_stake=base_stake,
                max_steps=5,
                max_exposure_pct=10.0,
            )
        except Exception as exc:
            self._append_log_record({"level": "error", "message": f"Replay failed: {exc}", "scope": "control"})
            return

        self._replay_results = [self._normalize_replay_result(result) for result in results]
        self._render_replay_results(self._replay_results)
        self._append_log_record({"level": "info", "message": f"Replay completed with {len(self._replay_results)} result(s)", "scope": "control"})

    def _ensure_replay_engine(self) -> MartingaleReplayEngine | None:
        if self._replay_engine is not None:
            return self._replay_engine
        try:
            if self._paper_repository is None:
                self._paper_repository = PaperRepository(prefix=settings.dynamodb_table_prefix)
            self._replay_engine = MartingaleReplayEngine(repository=self._paper_repository)
        except Exception as exc:
            self._append_log_record({"level": "warning", "message": f"Replay unavailable: {exc}", "scope": "control"})
            self._paper_repository = None
            self._replay_engine = None
            return None
        return self._replay_engine

    def _refresh_from_repository(self) -> None:
        repository = self._ensure_repository()
        if repository is None:
            return
        if not self._is_live_mode_enabled():
            return

        repo_is_available = True
        is_storage_available = getattr(repository, "is_storage_available", None)
        if callable(is_storage_available):
            repo_is_available = bool(is_storage_available())
        if not repo_is_available:
            self._append_log_record({
                "level": "warning",
                "message": "Live trade tables missing in DynamoDB. Run bootstrap_database() first.",
                "scope": "control",
            })
            return

        session = repository.get_active_session()
        if session is None:
            return

        self._live_session = session.model_dump()
        open_positions = [item.model_dump() for item in repository.list_open_positions(session_id=session.session_id)]
        closed_positions = [item.model_dump() for item in repository.list_closed_positions(session_id=session.session_id)]
        self._live_open_positions = open_positions
        self._live_closed_positions = closed_positions[-CLOSED_POSITION_LIMIT:]
        self._render_session_info(self._live_session)
        self._render_open_positions(open_positions)
        self._render_closed_positions(self._live_closed_positions)
        self._render_live_exposure_status(None)

    def _ensure_repository(self) -> PaperRepository | None:
        if self._paper_repository is not None:
            return self._paper_repository
        try:
            self._paper_repository = PaperRepository(prefix=settings.dynamodb_table_prefix)
        except Exception as exc:
            self._append_log_record({"level": "warning", "message": f"Paper repository unavailable: {exc}", "scope": "control"})
            self._paper_repository = None
        return self._paper_repository

    def _extract_session_payload(self, data: dict[str, Any]) -> dict[str, Any] | None:
        for key in ("session", "session_info", "active_session", "live_session", "martingale_session"):
            value = data.get(key)
            if isinstance(value, dict):
                return value
        if any(key in data for key in ("starting_bankroll", "current_bankroll", "bankroll", "total_trades", "wins", "losses", "total_pnl")):
            return data
        return None

    def _extract_positions_payload(self, data: dict[str, Any]) -> tuple[list[dict[str, Any]] | None, list[dict[str, Any]] | None]:
        open_positions = self._normalize_position_list(
            data.get("open_positions") or data.get("open") or data.get("active_positions"),
            open_only=True,
        )
        closed_positions = self._normalize_position_list(
            data.get("closed_positions") or data.get("closed") or data.get("resolved_positions"),
            open_only=False,
        )

        if open_positions is None and closed_positions is None and isinstance(data.get("positions"), list):
            open_positions = []
            closed_positions = []
            for item in data["positions"]:
                normalized = self._normalize_position(item, open_only=None)
                if normalized is None:
                    continue
                state = str(normalized.get("state", "")).upper()
                if state in {"CLOSED", "RESOLVED", "SETTLED", "DONE"}:
                    closed_positions.append(normalized)
                else:
                    open_positions.append(normalized)
        return open_positions, closed_positions

    def _normalize_position_list(
        self,
        value: Any,
        *,
        open_only: bool | None,
    ) -> list[dict[str, Any]] | None:
        if value is None:
            return None
        if not isinstance(value, list):
            return None

        rows: list[dict[str, Any]] = []
        for item in value:
            normalized = self._normalize_position(item, open_only=open_only)
            if normalized is not None:
                rows.append(normalized)
        return rows

    def _normalize_position(
        self,
        item: Any,
        *,
        open_only: bool | None,
    ) -> dict[str, Any] | None:
        if item is None:
            return None
        if hasattr(item, "model_dump"):
            try:
                item = item.model_dump()  # type: ignore[call-arg]
            except Exception:
                return None
        if not isinstance(item, dict):
            return None

        state = str(item.get("state", "")).upper()
        if open_only is True and state in {"CLOSED", "RESOLVED", "SETTLED", "DONE"}:
            return None
        if open_only is False and state and state not in {"CLOSED", "RESOLVED", "SETTLED", "DONE"}:
            return None
        return item

    def _get_active_session(self) -> dict[str, Any] | None:
        if isinstance(self._live_session, dict):
            return self._live_session

        repository = self._ensure_repository()
        if repository is None:
            return None
        try:
            session = repository.get_active_session()
        except Exception:
            return None
        if session is None:
            return None
        if hasattr(session, "model_dump"):
            return session.model_dump()  # type: ignore[call-arg]
        if isinstance(session, dict):
            return session
        return None

    def _default_replay_start(self) -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-01")

    def _default_replay_end(self) -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")

    @staticmethod
    def _parse_replay_date(value: Any, *, end_of_day: bool = False) -> datetime:
        dt = datetime.fromisoformat(str(value)).replace(tzinfo=timezone.utc)
        if not end_of_day:
            return dt
        return dt.replace(hour=23, minute=59, second=59, microsecond=999999)

    def _drain_log_capture(self) -> None:
        if self._log_capture is None:
            return
        drain_fn = getattr(self._log_capture, "drain", None)
        if not callable(drain_fn):
            return
        try:
            drained = drain_fn()
        except Exception:
            return
        for line in drained:
            entry = self._normalize_log_record(line)
            if entry is not None:
                self._log_lines.append(entry)

    def _append_log_record(self, payload: Any) -> None:
        entry = self._normalize_log_record(payload)
        if entry is None:
            return
        self._log_lines.append(entry)
        self._redraw_logs()

    def _normalize_log_level(self, level: Any) -> str:
        value = str(level or "info").lower().strip()
        if value == "warn":
            return "warning"
        if value in LOG_LEVELS:
            return value
        return "info"

    def _normalize_log_record(self, payload: Any) -> dict[str, Any] | None:
        if payload is None:
            return None
        if isinstance(payload, str):
            data: dict[str, Any] = {"message": payload}
        elif isinstance(payload, dict):
            data = payload
        else:
            data = {"message": str(payload)}

        message = str(data.get("message") or data.get("summary") or data.get("event") or "").strip()
        if not message:
            return None
        level = self._normalize_log_level(data.get("level"))
        return {
            "timestamp": self._format_timestamp(data.get("timestamp") or data.get("created_at") or data.get("updated_at")),
            "level": level,
            "message": message,
            "logger": str(data.get("logger") or data.get("source") or data.get("scope") or ""),
        }

    @staticmethod
    def _format_log_record(entry: dict[str, Any]) -> str:
        prefix = f"{entry.get('timestamp')} " if entry.get("timestamp") else ""
        level = str(entry.get("level") or "info").upper()[:5]
        logger = f"{entry.get('logger')} " if entry.get("logger") else ""
        return f"{prefix}[{level}] {logger}{entry.get('message', '')}".strip()

    def _normalize_engine_state(self, data: dict[str, Any], *, fallback: str = "STOPPED") -> str:
        if isinstance(data.get("running"), bool):
            return "RUNNING" if data["running"] else "STOPPED"
        if isinstance(data.get("active"), bool):
            return "RUNNING" if data["active"] else "STOPPED"
        value = data.get("engine_state") or data.get("state") or data.get("status")
        if value is None:
            return str(fallback).upper()
        normalized = str(value).upper()
        return "RUNNING" if normalized in {"RUNNING", "ACTIVE", "ON", "TRUE"} else normalized

    def _normalize_scan_state(self, data: dict[str, Any], *, fallback: str = "IDLE") -> str:
        value = data.get("scan_state") or data.get("phase")
        if value is None:
            return str(fallback).upper()
        return str(value).upper()

    @staticmethod
    def _normalize_api_status(value: Any) -> str:
        if isinstance(value, dict):
            status = value.get("status") or value.get("state") or value.get("value") or "IDLE"
            return str(status).upper()
        if value is None:
            return "IDLE"
        return str(value).upper()

    def _normalize_signal_record(self, payload: dict[str, Any]) -> dict[str, Any]:
        reasons = payload.get("reasons")
        if reasons is None and payload.get("reason") is not None:
            reasons = [payload.get("reason")]
        formatted_reasons = self._format_reasons(reasons, as_list=True)
        summary = str(payload.get("summary") or payload.get("message") or "-")
        return {
            "timestamp": self._normalize_timestamp(payload.get("timestamp") or payload.get("created_at") or payload.get("updated_at")),
            "display_time": self._format_timestamp(payload.get("timestamp") or payload.get("created_at") or payload.get("updated_at")),
            "market_id": str(payload.get("market_id") or "-"),
            "phase": str(payload.get("phase") or payload.get("scan_state") or payload.get("status") or "DECIDED").upper(),
            "action": self._normalize_action(payload.get("action")),
            "confidence_score": self._coerce_float(payload.get("confidence_score")),
            "agreement_ratio": self._coerce_float(payload.get("agreement_ratio")),
            "source_quality": self._coerce_float(payload.get("source_quality")),
            "profile": str(payload.get("profile") or payload.get("risk_profile") or "-"),
            "side": str(payload.get("side") or "-").upper(),
            "stake_usdc": self._coerce_float(payload.get("stake_usdc")),
            "order_id": str(payload.get("order_id") or ""),
            "success": payload.get("success"),
            "error_message": str(payload.get("error_message") or ""),
            "reasons": formatted_reasons,
            "summary": summary,
            "summary_short": self._truncate(summary, 90),
        }

    def _normalize_replay_result(self, value: Any) -> dict[str, Any]:
        if hasattr(value, "__dict__") and not isinstance(value, dict):
            data = dict(value.__dict__)
        elif isinstance(value, dict):
            data = dict(value)
        else:
            data = {"strategy": str(value)}
        return {
            "strategy": data.get("strategy", "-"),
            "total_pnl": self._coerce_float(data.get("total_pnl")),
            "max_drawdown": self._coerce_float(data.get("max_drawdown")),
            "win_rate": self._coerce_float(data.get("win_rate")),
            "max_consecutive_losses": data.get("max_consecutive_losses", "-"),
        }

    def _clear_table(self, tag: str) -> None:
        if dpg.does_item_exist(tag):
            dpg.delete_item(tag, children_only=True, slot=1)

    def _render_placeholder_row(self, table_tag: str, columns: int, text: str) -> None:
        if not dpg.does_item_exist(table_tag):
            return
        with dpg.table_row(parent=table_tag):
            dpg.add_text(text)
            for _ in range(max(columns - 1, 0)):
                dpg.add_text("")

    def _on_start_scan(self, *_args: object) -> None:
        controller = self._live_scan_controller
        if controller is None or not callable(getattr(controller, "start_scan", None)):
            self._append_log_record({"level": "warning", "message": "Live program scan controller unavailable.", "scope": "control"})
            self._refresh_program_scan_controls()
            return
        try:
            controller.start_scan()
            self._append_log_record({"level": "info", "message": "Live program scan started from GUI.", "scope": "control"})
        except Exception as exc:
            self._append_log_record({"level": "warning", "message": f"Failed to start live program scan: {exc}", "scope": "control"})
        self._refresh_program_scan_controls()

    def _on_stop_scan(self, *_args: object) -> None:
        controller = self._live_scan_controller
        if controller is None or not callable(getattr(controller, "stop_scan", None)):
            self._append_log_record({"level": "warning", "message": "Live program scan controller unavailable.", "scope": "control"})
            self._refresh_program_scan_controls()
            return
        try:
            controller.stop_scan()
            self._append_log_record({"level": "info", "message": "Live program scan stopped from GUI.", "scope": "control"})
        except Exception as exc:
            self._append_log_record({"level": "warning", "message": f"Failed to stop live program scan: {exc}", "scope": "control"})
        self._refresh_program_scan_controls()

    def _refresh_program_scan_controls(self, payload: dict[str, Any] | None = None) -> None:
        controller = self._live_scan_controller
        enabled: bool | None = None
        available: bool | None = None
        if isinstance(payload, dict) and "enabled" in payload:
            enabled = bool(payload.get("enabled"))
        if isinstance(payload, dict) and "available" in payload:
            available = bool(payload.get("available"))
        elif controller is not None and callable(getattr(controller, "is_scan_enabled", None)):
            try:
                enabled = bool(controller.is_scan_enabled())
            except Exception:
                enabled = None
        if available is None:
            if controller is not None and callable(getattr(controller, "is_scan_available", None)):
                try:
                    available = bool(controller.is_scan_available())
                except Exception:
                    available = False
            else:
                available = controller is not None and enabled is not None

        live_enabled = self._is_live_mode_enabled()
        if not live_enabled:
            enabled = False
            available = False
        status = "RUNNING" if enabled else "STOPPED"
        if not available:
            status = "STOPPED" if not live_enabled else "UNAVAILABLE"

        self._set_text_value("live_program_scan_status", status)
        self._set_text_color("live_program_scan_status", self._status_color(status))

        if dpg.does_item_exist("live_btn_start_scan"):
            dpg.configure_item("live_btn_start_scan", enabled=live_enabled and bool(available) and not bool(enabled))
        if dpg.does_item_exist("live_btn_stop_scan"):
            dpg.configure_item("live_btn_stop_scan", enabled=live_enabled and bool(available) and bool(enabled))

    def _apply_live_mode_state(self) -> None:
        live_enabled = self._is_live_mode_enabled()

        # Notice banner
        notice = (
            ""
            if live_enabled
            else "Live trading is inactive while Paper Mode is ON. Use START/STOP in PAPER tab for paper scan."
        )
        if dpg.does_item_exist("live_mode_notice"):
            dpg.set_value("live_mode_notice", notice)

        # Interactive controls only active during live mode
        for tag in (
            "live_replay_from",
            "live_replay_to",
            "live_btn_run_replay",
            "live_btn_start_scan",
            "live_btn_stop_scan",
            "live_cfg_horizon_hours",
            "live_cfg_refresh_sec",
            "live_cfg_repost_timeout_sec",
            "live_cfg_reprice_ticks",
            "tp_enabled_toggle",
            "tp_target_pct_input",
        ):
            if dpg.does_item_exist(tag):
                dpg.configure_item(tag, enabled=live_enabled)
        if dpg.does_item_exist("live_btn_open_orders"):
            dpg.configure_item("live_btn_open_orders", enabled=live_enabled)
        self._refresh_program_scan_controls()

    def _ensure_open_orders_popup(self) -> Any | None:
        if self._open_orders_popup is not None:
            return self._open_orders_popup
        if self._open_orders_fetcher is None:
            try:
                from src.gui.models.open_orders_fetcher import OpenOrdersFetcher

                self._open_orders_fetcher = OpenOrdersFetcher.from_runtime_settings(settings)
            except Exception:
                self._open_orders_fetcher = None
        if self._open_orders_fetcher is None:
            return None
        from src.gui.panels.open_orders_popup import OpenOrdersPopup

        self._open_orders_popup = OpenOrdersPopup(self._open_orders_fetcher)
        return self._open_orders_popup

    def _ensure_signal_detail_popup(self) -> Any:
        if self._signal_detail_popup is None:
            from src.gui.panels.signal_detail_popup import SignalDetailPopup

            self._signal_detail_popup = SignalDetailPopup()
        return self._signal_detail_popup

    @staticmethod
    def _first_float(data: dict[str, Any], *keys: str) -> float | None:
        for key in keys:
            if key in data and data[key] is not None:
                try:
                    return float(data[key])
                except Exception:
                    continue
        return None

    @staticmethod
    def _first_int(data: dict[str, Any], *keys: str) -> int | None:
        for key in keys:
            if key in data and data[key] is not None:
                try:
                    return int(data[key])
                except Exception:
                    continue
        return None

    @staticmethod
    def _format_price(value: Any) -> str:
        if value is None:
            return "-"
        try:
            return f"{float(value):.4f}"
        except Exception:
            return str(value)

    @staticmethod
    def _format_money(value: Any) -> str:
        if value is None:
            return "-"
        try:
            return f"{float(value):.2f}"
        except Exception:
            return str(value)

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

    @staticmethod
    def _is_live_mode_enabled() -> bool:
        """Live trading is active when paper mode is OFF."""
        return not bool(settings.paper_mode)

