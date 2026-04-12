# pyright: reportAttributeAccessIssue=false, reportUnknownMemberType=false, reportUnknownArgumentType=false, reportUnknownVariableType=false, reportUnknownParameterType=false, reportUnknownLambdaType=false
from __future__ import annotations

import asyncio
import threading
import traceback
from collections import deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, cast

import dearpygui.dearpygui as dpg
import yaml

from src.btc_auto import BTCAutoConfig, IndicatorKey, PRESET_WEIGHTS
from src.btc_auto.candidate_selector import CandidateSelector, TradeOpportunity
from src.btc_auto.executor import BTCExecutor, Position
from src.btc_auto.market_finder import BTCMarketFinder
from src.btc_auto.session_manager import BTCSessionManager
from src.btc_auto.signal_engine import BTCSignalEngine
from src.config import settings
from src.execution.order_builder import SignedOrderBuilder
from src.gui.event_bus import AppEventBus
from src.gui.models.control_proxy import ControlProxy
from src.gui.panels.base import BasePanel

_BTCBacktester: Any | None
_MLSignalEngine: Any | None
_BTCMLTrainer: Any | None

try:
    from src.btc_auto.ml.backtester import BTCBacktester as _BTCBacktester
    from src.btc_auto.ml.ml_signal_engine import MLSignalEngine as _MLSignalEngine
    from src.btc_auto.ml.trainer import BTCMLTrainer as _BTCMLTrainer
except Exception:  # pragma: no cover - optional ML stack
    _BTCBacktester = None
    _MLSignalEngine = None
    _BTCMLTrainer = None

_LOG_LIMIT = 80
_RUNTIME_EVENT = "BTC_AUTO_RUNTIME"
_ML_BACKTEST_EVENT = "BTC_ML_BACKTEST_PROGRESS"
_ML_TRAIN_COMPLETE_EVENT = "BTC_ML_TRAIN_COMPLETE"
_ML_PREDICT_EVENT = "BTC_ML_PREDICT"
_ML_UPDATED_EVENT = "BTC_ML_UPDATED"
_PROFILE_ITEMS = ["momentum", "trend", "volatility", "custom"]

_MATRIX_TEXT_COLOR = (0, 255, 65)
_WARNING_TEXT_COLOR = (255, 214, 10)
_ERROR_TEXT_COLOR = (247, 37, 133)
_INFO_TEXT_COLOR = (100, 210, 255)
_SUCCESS_TEXT_COLOR = (123, 237, 159)
_DIM_TEXT_COLOR = (160, 160, 160)
_BTCA_TP_LOG_LIMIT = 400
_BTCA_TP_TABLE_COLUMNS = 13
_BTCA_TP_LOG_COLORS: dict[str, tuple[int, int, int]] = {
    "debug": (150, 150, 150),
    "info": (0, 255, 65),
    "warning": (255, 214, 10),
    "error": (247, 37, 133),
}
_BTCA_TP_INTERACTIVE_TAGS = [
    "btca_tp_enabled",
    "btca_tp_target_pct",
    "btca_tp_slippage_pct",
    "btca_tp_interval_sec",
    "btca_tp_retry_max",
    "btca_tp_retry_backoff",
    "btca_tp_start_btn",
    "btca_tp_stop_btn",
    "btca_tp_apply_btn",
]

RGBA = tuple[int, int, int, int]


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _try_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _safe_int(value: Any, default: int = 0) -> int:
    parsed = _try_int(value)
    return default if parsed is None else parsed


def _dpg_int(name: str, default: int = 0) -> int:
    value = getattr(dpg, name, default)
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _ml_error_label(error: Any, max_len: int = 42) -> str:
    text = str(error or "").strip()
    if not text:
        return "ERROR"
    text = " ".join(text.split())
    if len(text) > max_len:
        text = f"{text[:max_len - 3]}..."
    return f"ERROR: {text}"


class BTCAutoPanel(BasePanel):
    def __init__(
        self,
        bus: AppEventBus,
        *,
        control_config_path: Path | None = None,
        clob_client: Any | None = None,
        proxy: ControlProxy | None = None,
        tp_service: object | None = None,
    ) -> None:
        super().__init__(bus, tag="panel_btc_auto")
        self._control_config_path = control_config_path or Path("control_config.yaml")
        self._config = self._load_config()
        self._logs: deque[str] = deque(maxlen=_LOG_LIMIT)
        self._latest_signal: dict[str, Any] = {}
        self._latest_ml_predict: dict[str, Any] = {}
        self._latest_ratio: float | None = None
        self._selected_symbol: str = str(self._config.signal.symbol)
        self._last_scanned_symbols: list[str] = []
        self._candidate_count: int = 0
        self._ml_live_trade_count = 0
        self._ml_busy = False
        self._worker_thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._subscriptions_bound = False
        self._tp_subscriptions_bound = False

        self._tp_proxy = proxy
        self._tp_service = tp_service
        self._tp_engine_state = "STOPPED"
        self._tp_engine_reason = "-"
        self._tp_positions: list[dict[str, Any]] = []
        self._tp_expanded_rows: set[str] = set()
        self._tp_logs: deque[tuple[str, tuple[int, int, int]]] = deque(maxlen=_BTCA_TP_LOG_LIMIT)
        self._tp_locked = False

        self._session_manager = BTCSessionManager(table_prefix=settings.dynamodb_table_prefix)
        self._ml_engine = self._build_ml_engine(self._config)
        self._signal_engine = self._make_signal_engine(self._config.signal.symbol)
        self._market_finder = BTCMarketFinder(config=self._config)
        self._candidate_selector = self._build_candidate_selector()
        # Fix 1: Build a real SignedOrderBuilder from settings credentials so that
        # live order placement produces valid EIP-712 signatures.
        order_builder = self._build_order_builder()
        self._executor = BTCExecutor(
            config=self._config,
            clob_client=clob_client,
            order_builder=order_builder,
            table_prefix=settings.dynamodb_table_prefix,
        )

    def build(self, visible: bool = True) -> None:
        self._ensure_button_themes()
        with dpg.child_window(tag=self._tag, show=visible, border=False):
            dpg.add_text("BTC AUTO TRADER", color=(255, 159, 67))
            with dpg.group(horizontal=True):
                dpg.add_text("Status:", color=(76, 201, 240))
                dpg.add_text("IDLE", tag="btc_auto_status", color=_DIM_TEXT_COLOR)

            dpg.add_separator()
            dpg.add_text("SESSION CONFIG", color=(255, 214, 10))
            with dpg.group(horizontal=True):
                dpg.add_text("Capital", color=_INFO_TEXT_COLOR)
                dpg.add_input_float(tag="btc_auto_capital", default_value=100.0, width=120, min_value=1.0, min_clamped=True)
                dpg.add_text("TP%", color=_INFO_TEXT_COLOR)
                dpg.add_input_float(tag="btc_auto_tp_pct", default_value=float(self._config.session.tp_pct), width=110, min_value=0.1, min_clamped=True)
                dpg.add_text("SL%", color=_INFO_TEXT_COLOR)
                dpg.add_input_float(tag="btc_auto_sl_pct", default_value=float(self._config.session.sl_pct), width=110, min_value=0.1, min_clamped=True)

            with dpg.group(horizontal=True):
                dpg.add_text("Sizing", color=_INFO_TEXT_COLOR)
                dpg.add_combo(
                    items=["fixed", "kelly"],
                    default_value=self._config.sizing.mode,
                    tag="btc_auto_sizing_mode",
                    width=140,
                )
                dpg.add_text("Fixed USDC", color=_INFO_TEXT_COLOR)
                dpg.add_input_float(
                    tag="btc_auto_fixed_amount",
                    default_value=float(self._config.sizing.fixed_amount_usdc),
                    width=120,
                    min_value=1.0,
                    min_clamped=True,
                )
                dpg.add_text("Kelly Fraction", color=_INFO_TEXT_COLOR)
                dpg.add_input_float(
                    tag="btc_auto_kelly_fraction",
                    default_value=float(self._config.sizing.kelly_fraction),
                    width=120,
                    min_value=0.0,
                    max_value=1.0,
                    min_clamped=True,
                    max_clamped=True,
                )

            dpg.add_separator()
            dpg.add_text("AUTO TAKE PROFIT", color=(255, 214, 10))
            dpg.add_text("", tag="btca_tp_lock_notice", color=_ERROR_TEXT_COLOR, wrap=-1)

            with dpg.group(tag="btca_tp_section_group"):
                with dpg.group(horizontal=True):
                    dpg.add_checkbox(
                        label="Enable Auto TP",
                        tag="btca_tp_enabled",
                        default_value=False,
                        callback=self._btca_tp_on_enabled_changed,
                    )
                    dpg.add_spacer(width=12)
                    dpg.add_text("Target %")
                    dpg.add_input_float(
                        tag="btca_tp_target_pct",
                        default_value=10.0,
                        min_value=0.1,
                        max_value=1000.0,
                        min_clamped=True,
                        max_clamped=True,
                        width=100,
                        step=0.0,
                        format="%.2f",
                    )
                    dpg.add_spacer(width=8)
                    dpg.add_text("Slippage %")
                    dpg.add_input_float(
                        tag="btca_tp_slippage_pct",
                        default_value=2.0,
                        min_value=0.0,
                        max_value=100.0,
                        min_clamped=True,
                        max_clamped=True,
                        width=100,
                        step=0.0,
                        format="%.2f",
                    )

                dpg.add_spacer(height=6)
                with dpg.group(horizontal=True):
                    dpg.add_text("Interval (s)")
                    dpg.add_input_int(
                        tag="btca_tp_interval_sec",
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
                    dpg.add_input_int(
                        tag="btca_tp_retry_max",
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
                    dpg.add_input_float(
                        tag="btca_tp_retry_backoff",
                        default_value=1.0,
                        min_value=0.1,
                        max_value=60.0,
                        min_clamped=True,
                        max_clamped=True,
                        width=100,
                        step=0.0,
                        format="%.2f",
                    )
                    dpg.add_spacer(width=12)
                    dpg.add_button(label="Start", tag="btca_tp_start_btn", width=90, callback=self._btca_tp_on_start)
                    dpg.add_button(label="Stop", tag="btca_tp_stop_btn", width=90, callback=self._btca_tp_on_stop)
                    dpg.add_button(label="Apply", tag="btca_tp_apply_btn", width=90, callback=self._btca_tp_on_apply)

                dpg.add_spacer(height=6)
                with dpg.group(horizontal=True):
                    dpg.add_text("Engine:", color=(76, 201, 240))
                    dpg.add_text("STOPPED", tag="btca_tp_engine_state")
                    dpg.add_spacer(width=10)
                    dpg.add_text("Reason:", color=(76, 201, 240))
                    dpg.add_text("-", tag="btca_tp_engine_reason")
                dpg.add_text("", tag="btca_tp_mode_notice", color=(255, 159, 67), wrap=-1)

                dpg.add_spacer(height=8)
                with dpg.table(
                    tag="btca_tp_table",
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
                dpg.add_child_window(tag="btca_tp_log_container", width=-1, height=220, border=True)

            dpg.add_separator()
            dpg.add_text("SIGNAL CONFIG", color=(255, 214, 10))
            with dpg.group(horizontal=True):
                dpg.add_text("Profile", color=_INFO_TEXT_COLOR)
                dpg.add_combo(
                    items=_PROFILE_ITEMS,
                    default_value=self._config.signal.preset_profile,
                    tag="btc_auto_profile",
                    callback=self._on_profile_changed,
                    width=140,
                )
                dpg.add_text("Fallback Symbol", color=_INFO_TEXT_COLOR)
                dpg.add_input_text(
                    tag="btc_auto_fallback_symbol",
                    default_value=str(self._config.signal.symbol),
                    width=140,
                )
                dpg.add_text("Score >= ", color=_INFO_TEXT_COLOR)
                dpg.add_input_int(tag="btc_auto_score_threshold", default_value=int(self._config.signal.score_threshold), width=100, min_value=1, max_value=99, min_clamped=True, max_clamped=True)
                dpg.add_text("YES min %", color=_INFO_TEXT_COLOR)
                dpg.add_input_float(tag="btc_auto_ratio_min", default_value=float(self._config.entry.poly_ratio_min), width=105)
                dpg.add_text("YES max %", color=_INFO_TEXT_COLOR)
                dpg.add_input_float(tag="btc_auto_ratio_max", default_value=float(self._config.entry.poly_ratio_max), width=105)

            dpg.add_text("Indicator Weights", color=(181, 228, 140))
            with dpg.table(
                header_row=False,
                borders_innerV=False,
                borders_outerH=False,
                borders_outerV=False,
                borders_innerH=False,
                policy=dpg.mvTable_SizingFixedFit,
                width=-1,
            ):
                dpg.add_table_column(init_width_or_weight=72, width_fixed=True)
                dpg.add_table_column(width_stretch=True)
                self._add_weight_slider("rsi", "RSI")
                self._add_weight_slider("ema_cross", "EMA")
                self._add_weight_slider("macd", "MACD")
                self._add_weight_slider("volume", "Volume")
                self._add_weight_slider("bollinger", "Bollinger")

            dpg.add_separator()
            dpg.add_text("ML SIGNAL FILTER", color=(255, 214, 10))
            with dpg.group(horizontal=True):
                dpg.add_text("Enabled", color=_INFO_TEXT_COLOR)
                dpg.add_combo(
                    items=["off", "on"],
                    default_value="on" if self._config.ml.enabled else "off",
                    tag="btc_auto_ml_enabled",
                    width=90,
                )
                dpg.add_text("ML Threshold %", color=_INFO_TEXT_COLOR)
                dpg.add_input_float(
                    tag="btc_auto_ml_threshold",
                    default_value=float(self._config.ml.probability_threshold * 100.0),
                    width=120,
                    min_value=0.0,
                    max_value=100.0,
                    min_clamped=True,
                    max_clamped=True,
                )
                dpg.add_text("Seq", color=_INFO_TEXT_COLOR)
                dpg.add_input_int(
                    tag="btc_auto_ml_seq_len",
                    default_value=int(self._config.ml.sequence_length),
                    width=90,
                    min_value=5,
                    max_value=120,
                    min_clamped=True,
                    max_clamped=True,
                )
                dpg.add_text("Update batch", color=_INFO_TEXT_COLOR)
                dpg.add_input_int(
                    tag="btc_auto_ml_update_batch",
                    default_value=int(self._config.ml.online_update_batch_size),
                    width=100,
                    min_value=1,
                    max_value=500,
                    min_clamped=True,
                    max_clamped=True,
                )

            with dpg.group(horizontal=True):
                dpg.add_text("XGB %", color=_INFO_TEXT_COLOR)
                dpg.add_input_float(tag="btc_auto_ml_w_xgb", default_value=float(self._config.ml.ensemble_weights.xgboost * 100.0), width=105)
                dpg.add_text("LSTM %", color=_INFO_TEXT_COLOR)
                dpg.add_input_float(tag="btc_auto_ml_w_lstm", default_value=float(self._config.ml.ensemble_weights.lstm * 100.0), width=105)
                dpg.add_text("Bayes %", color=_INFO_TEXT_COLOR)
                dpg.add_input_float(tag="btc_auto_ml_w_bayes", default_value=float(self._config.ml.ensemble_weights.bayesian * 100.0), width=105)
                dpg.add_text("BT months", color=_INFO_TEXT_COLOR)
                dpg.add_input_int(
                    tag="btc_auto_ml_months",
                    default_value=int(self._config.ml.backtester.months_history),
                    width=110,
                    min_value=1,
                    max_value=24,
                    min_clamped=True,
                    max_clamped=True,
                )

            with dpg.group(horizontal=True):
                dpg.add_button(label="Run Backtester", tag="btc_auto_ml_btn_backtest", callback=self._on_run_backtester, width=170)
                dpg.add_button(label="Train Models", tag="btc_auto_ml_btn_train", callback=self._on_train_models, width=150)
                dpg.add_text("Status:", color=_INFO_TEXT_COLOR)
                dpg.add_text("IDLE", tag="btc_auto_ml_status", color=_DIM_TEXT_COLOR)
                dpg.add_text("Live trades:", color=_INFO_TEXT_COLOR)
                dpg.add_text("0", tag="btc_auto_ml_live_trades", color=_MATRIX_TEXT_COLOR)
            dpg.add_progress_bar(default_value=0.0, width=-1, tag="btc_auto_ml_progress")
            dpg.add_text("ML SIGNAL: -", tag="btc_auto_ml_signal", color=_DIM_TEXT_COLOR)

            dpg.add_separator()
            dpg.add_text("SESSION STATUS", color=(255, 214, 10))
            dpg.add_text("PnL: $0.00 (0.00%)", tag="btc_auto_pnl", color=_DIM_TEXT_COLOR)
            dpg.add_text("Trades: 0W / 0L", tag="btc_auto_trades", color=_DIM_TEXT_COLOR)
            dpg.add_text("TP target: - | SL floor: -", tag="btc_auto_targets", color=_WARNING_TEXT_COLOR)
            dpg.add_progress_bar(default_value=0.0, width=-1, tag="btc_auto_progress")

            dpg.add_separator()
            dpg.add_text("CURRENT SIGNAL", color=(255, 214, 10))
            dpg.add_text("Direction: -", tag="btc_auto_signal_direction", color=_DIM_TEXT_COLOR)
            dpg.add_text("Score: -", tag="btc_auto_signal_score", color=_DIM_TEXT_COLOR)
            dpg.add_text("Breakdown: -", tag="btc_auto_signal_breakdown", color=_INFO_TEXT_COLOR)
            dpg.add_text("Polymarket YES ratio: -", tag="btc_auto_signal_ratio", color=_DIM_TEXT_COLOR)
            dpg.add_text("Selected symbol: -", tag="btc_auto_selected_symbol", color=_INFO_TEXT_COLOR)
            dpg.add_text("Candidates: 0", tag="btc_auto_candidate_count", color=_DIM_TEXT_COLOR)
            dpg.add_text("Last scanned symbols: -", tag="btc_auto_last_scanned_symbols", color=_DIM_TEXT_COLOR)

            dpg.add_separator()
            dpg.add_text("ACTIVE POSITION", color=(255, 214, 10))
            dpg.add_text("Market: -", tag="btc_auto_position_market", color=_DIM_TEXT_COLOR)
            dpg.add_text("Side: -", tag="btc_auto_position_side", color=_DIM_TEXT_COLOR)
            dpg.add_text("Amount: -", tag="btc_auto_position_amount", color=_DIM_TEXT_COLOR)
            dpg.add_text("Entry: - | Expires: - | Status: -", tag="btc_auto_position_meta", color=_DIM_TEXT_COLOR)

            dpg.add_separator()
            with dpg.group(horizontal=True):
                dpg.add_button(label="START SESSION", tag="btc_auto_btn_start", callback=self._on_start_session, width=180)
                dpg.add_button(label="STOP", tag="btc_auto_btn_stop", callback=self._on_stop_session, width=120)

            dpg.add_separator()
            dpg.add_text("LOG", color=(123, 237, 159))
            dpg.add_input_text(
                tag="btc_auto_logs",
                default_value="",
                multiline=True,
                readonly=True,
                width=-1,
                height=180,
            )

        self._bind_action_button_themes()
        if dpg.does_item_exist("btca_tp_start_btn"):
            dpg.bind_item_theme("btca_tp_start_btn", "tp_btn_theme_green")
        if dpg.does_item_exist("btca_tp_stop_btn"):
            dpg.bind_item_theme("btca_tp_stop_btn", "tp_btn_theme_red")
        if dpg.does_item_exist("btca_tp_apply_btn"):
            dpg.bind_item_theme("btca_tp_apply_btn", "tp_btn_theme_cyan")

        if not self._subscriptions_bound:
            self._bus.subscribe(_RUNTIME_EVENT, self._on_runtime_event)
            self._bus.subscribe(_ML_BACKTEST_EVENT, self._on_ml_backtest_progress)
            self._bus.subscribe(_ML_TRAIN_COMPLETE_EVENT, self._on_ml_train_complete)
            self._bus.subscribe(_ML_PREDICT_EVENT, self._on_ml_predict_event)
            self._bus.subscribe(_ML_UPDATED_EVENT, self._on_ml_updated_event)
            self._bus.subscribe("DATA_UPDATED", self._on_data_updated)
            self._subscriptions_bound = True

        self._btca_tp_bind_subscriptions()
        self._btca_tp_sync_controls()
        self._btca_tp_render_engine_status()
        self._btca_tp_apply_mode_state()
        self._btca_tp_set_locked(self._tp_locked)
        self._btca_tp_render_positions()
        self._btca_tp_render_logs()

        self._sync_ui_from_state()
        self._refresh_start_stop_buttons()

    def show(self) -> None:
        super().show()
        self._sync_ui_from_state()
        self._refresh_start_stop_buttons()

    def _ensure_button_themes(self) -> None:
        required = ("theme", "theme_component", "add_theme_color", "does_item_exist")
        if not all(hasattr(dpg, name) for name in required):
            return

        mv_button = int(getattr(dpg, "mvButton", 0))
        mv_theme_col_text = int(getattr(dpg, "mvThemeCol_Text", 0))

        def _make(tag: str, base: RGBA, hov: RGBA, act: RGBA, txt: RGBA) -> None:
            if dpg.does_item_exist(tag):
                return
            r, g, b, _ = base
            txt_r, txt_g, txt_b, _ = txt
            with dpg.theme(tag=tag):
                with dpg.theme_component(mv_button, enabled_state=True):
                    dpg.add_theme_color(dpg.mvThemeCol_Button, base)
                    dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, hov)
                    dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, act)
                    dpg.add_theme_color(mv_theme_col_text, txt)
                with dpg.theme_component(mv_button, enabled_state=False):
                    dpg.add_theme_color(dpg.mvThemeCol_Button, (r, g, b, 160))
                    dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (r, g, b, 160))
                    dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (r, g, b, 160))
                    dpg.add_theme_color(mv_theme_col_text, (txt_r, txt_g, txt_b, 160))

        _make("btca_btn_theme_orange", (255, 140, 0, 255), (255, 165, 0, 255), (200, 100, 0, 255), (0, 0, 0, 255))
        _make("btca_btn_theme_green", (39, 174, 96, 255), (46, 204, 113, 255), (30, 150, 80, 255), (0, 0, 0, 255))
        _make("btca_btn_theme_red", (200, 40, 90, 255), (230, 55, 110, 255), (165, 28, 72, 255), (255, 255, 255, 255))
        _make("tp_btn_theme_orange", (255, 140, 0, 255), (255, 165, 0, 255), (200, 100, 0, 255), (0, 0, 0, 255))
        _make("tp_btn_theme_green", (39, 174, 96, 255), (46, 204, 113, 255), (30, 150, 80, 255), (0, 0, 0, 255))
        _make("tp_btn_theme_red", (200, 40, 90, 255), (230, 55, 110, 255), (165, 28, 72, 255), (255, 255, 255, 255))
        _make("tp_btn_theme_cyan", (56, 181, 214, 255), (76, 201, 240, 255), (40, 160, 190, 255), (0, 0, 0, 255))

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

    def _bind_action_button_themes(self) -> None:
        if not hasattr(dpg, "bind_item_theme"):
            return
        button_themes = (
            ("btc_auto_btn_start", "btca_btn_theme_green"),
            ("btc_auto_btn_stop", "btca_btn_theme_red"),
            ("btc_auto_ml_btn_backtest", "btca_btn_theme_orange"),
            ("btc_auto_ml_btn_train", "btca_btn_theme_green"),
        )
        for tag, theme in button_themes:
            if dpg.does_item_exist(tag):
                dpg.bind_item_theme(tag, theme)

    def _add_weight_slider(self, key: IndicatorKey, label: str) -> None:
        value_pct = int(round(float(self._config.signal.weights.get(key, 0.0)) * 100.0))
        with dpg.table_row():
            dpg.add_text(label, color=(181, 228, 140))
            dpg.add_slider_int(
                label=f"##{key}",
                min_value=0,
                max_value=100,
                default_value=value_pct,
                width=-1,
                tag=f"btc_auto_weight_{key}",
                callback=self._on_weights_changed,
            )

    def _on_profile_changed(self, _sender: Any, app_data: Any) -> None:
        profile = str(app_data or "momentum").strip().lower()
        if profile in PRESET_WEIGHTS:
            for key, pct in PRESET_WEIGHTS[profile].items():
                dpg.set_value(f"btc_auto_weight_{key}", int(round(float(pct))))
            self._on_weights_changed(None, None)

    def _on_weights_changed(self, _sender: Any, _app_data: Any) -> None:
        weights = self._read_weight_values()
        self._signal_engine.update_weights(weights)

    def _on_start_session(self, *_args: Any) -> None:
        self._config = self._collect_config_from_ui()
        if hasattr(self._executor, "update_config") and callable(getattr(self._executor, "update_config")):
            self._executor.update_config(self._config)
        self._ml_engine = self._build_ml_engine(self._config)
        self._signal_engine = self._make_signal_engine(self._config.signal.symbol)
        self._market_finder = BTCMarketFinder(config=self._config)
        self._candidate_selector = self._build_candidate_selector()
        self._selected_symbol = str(self._config.signal.symbol)
        self._last_scanned_symbols = []
        self._candidate_count = 0
        self._ml_live_trade_count = 0
        capital = float(dpg.get_value("btc_auto_capital") or 0.0)
        self._session_manager.start_session(
            capital=capital,
            tp_pct=float(self._config.session.tp_pct),
            sl_pct=float(self._config.session.sl_pct),
            config_snapshot=self._config.as_dict(),
        )
        self._save_config(self._config)
        self._append_log("session started")
        self._start_worker()
        self._sync_ui_from_state()
        self._refresh_start_stop_buttons()

    def _on_stop_session(self, *_args: Any) -> None:
        # Fix 6: Do NOT call asyncio.run() on the GUI main thread — it raises
        # RuntimeError if an event loop is already running. Fire cancel in a
        # background thread instead; the worker thread will also stop momentarily.
        def _cancel_and_stop() -> None:
            try:
                asyncio.run(self._executor.cancel_all())
            except Exception:
                pass

        threading.Thread(target=_cancel_and_stop, daemon=True).start()
        self._session_manager.stop_session("MANUAL")
        self._stop_worker()
        self._append_log("session stopped manually")
        self._sync_ui_from_state()
        self._refresh_start_stop_buttons()

    def _start_worker(self) -> None:
        if self._worker_thread is not None and self._worker_thread.is_alive():
            return
        self._stop_event.clear()
        self._worker_thread = threading.Thread(
            target=self._run_loop,
            daemon=True,
            name="btc-auto-worker",
        )
        self._worker_thread.start()

    def _stop_worker(self) -> None:
        self._stop_event.set()
        thread = self._worker_thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=2)

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                asyncio.run(self._tick())
            except Exception as exc:
                self._emit_runtime({"type": "ERROR", "message": f"tick failed: {exc}"})
            self._stop_event.wait(timeout=float(self._config.signal.poll_interval_sec))

    async def _tick(self) -> None:
        state = self._session_manager.get_state()
        if state.status != "RUNNING":
            return

        await self._reconcile_unresolved_positions()
        state = self._session_manager.get_state()
        if state.status != "RUNNING":
            return

        if state.active_position:
            closes_at = self._parse_iso(state.active_position.get("closes_at"))
            if closes_at and _utc_now() >= closes_at:
                position = self._position_from_state(state.active_position)
                # Fix 4: get_position_result returns None when the market has
                # not yet resolved (resolution can lag closes_at by minutes).
                # In that case, skip this cycle and retry on the next poll.
                pnl = await self._executor.get_position_result(position)
                if pnl is None:
                    grace_sec = max(0, int(self._config.unresolved.grace_sec))
                    should_unlock = bool(self._config.unresolved.unlock_enabled) and (
                        _utc_now() >= (closes_at + timedelta(seconds=grace_sec))
                    )
                    if should_unlock:
                        unresolved_record = self._build_unresolved_record(state.active_position)
                        self._session_manager.append_unresolved_position(
                            unresolved_record,
                            max_queue=int(self._config.unresolved.max_queue),
                        )
                        self._session_manager.clear_active_position()
                        self._emit_runtime(
                            {
                                "type": "UNRESOLVED_DEFERRED",
                                "order_id": unresolved_record.get("order_id"),
                                "message": f"position unresolved after grace {grace_sec}s, deferred",
                            }
                        )
                        return
                    self._emit_runtime({"type": "SKIP", "message": "position awaiting resolution"})
                    return
                reason = self._session_manager.on_trade_result(pnl)
                self._signal_engine.on_trade_result(won=float(pnl) >= 0.0, signal_direction=position.outcome)
                self._ml_live_trade_count += 1
                self._bus.publish(
                    _ML_UPDATED_EVENT,
                    {
                        "trade_count": int(self._ml_live_trade_count),
                        "model": "online",
                    },
                )
                self._session_manager.clear_active_position()
                self._emit_runtime({"type": "TRADE_RESULT", "pnl_usdc": pnl, "stop_reason": reason})
                if reason:
                    await self._executor.cancel_all()
                    self._session_manager.stop_session(reason)
                    self._emit_runtime({"type": "STOPPED", "reason": reason})
            else:
                self._emit_runtime({"type": "SKIP", "message": "active position pending settlement"})
            return

        markets = await self._market_finder.find_symbol_candidates()
        self._candidate_count = len(markets)
        self._last_scanned_symbols = [str(m.ccxt_symbol or "") for m in markets if str(m.ccxt_symbol or "")]
        if not markets:
            stats = self._market_finder.last_cycle_stats
            self._emit_runtime(
                {
                    "type": "SKIP",
                    "message": "no valid market",
                    "candidate_count": 0,
                    "gamma_markets": stats.get("gamma_markets", 0),
                    "reject_breakdown": stats.get("reject_counts", {}),
                }
            )
            return

        best: TradeOpportunity | None = await self._candidate_selector.select_best_opportunity(markets)
        if best is None:
            self._emit_runtime(
                {
                    "type": "SKIP",
                    "message": "no signal candidate",
                    "candidate_count": len(markets),
                    "ccxt_errors": int(self._candidate_selector.last_ccxt_errors),
                    "symbol_signals": list(self._candidate_selector.last_symbol_signals),
                }
            )
            return

        selected_symbol = str(best.symbol)
        self._selected_symbol = selected_symbol
        engine = self._candidate_selector.last_engines.get(selected_symbol)
        self._signal_engine = engine if isinstance(engine, BTCSignalEngine) else self._make_signal_engine(selected_symbol)
        signal = best.signal
        market = best.market

        cycle_stats = self._market_finder.last_cycle_stats
        self._emit_runtime(
            {
                "type": "CYCLE_SUMMARY",
                "gamma_markets": int(cycle_stats.get("gamma_markets", 0) or 0),
                "parsed_markets": int(cycle_stats.get("parsed_markets", 0) or 0),
                "symbol_candidates": int(len(markets)),
                "best_symbol": selected_symbol,
                "best_score": int(signal.score),
            }
        )

        self._emit_runtime(
            {
                "type": "SIGNAL",
                "symbol": selected_symbol,
                "direction": signal.direction,
                "score": signal.score,
                "breakdown": signal.breakdown,
                "candidate_count": len(markets),
            }
        )

        ratio = float(market.yes_ratio_pct)
        self._emit_runtime({"type": "RATIO", "symbol": selected_symbol, "yes_ratio_pct": ratio})
        if ratio < float(self._config.entry.poly_ratio_min) or ratio > float(self._config.entry.poly_ratio_max):
            self._emit_runtime(
                {
                    "type": "SKIP",
                    "message": f"ratio gate rejected ({ratio:.2f}%)",
                    "symbol": selected_symbol,
                    "candidate_count": len(markets),
                }
            )
            return

        entry_position: Position | None = await self._executor.place_order(
            market=market,
            signal=signal,
            sizing_mode=str(self._config.sizing.mode),
            session=state,
        )
        if entry_position is None:
            skip_info: dict[str, Any] = {}
            get_skip_info = getattr(self._executor, "get_last_skip_info", None)
            if callable(get_skip_info):
                raw_skip_info = get_skip_info()
                if isinstance(raw_skip_info, dict):
                    skip_info = raw_skip_info

            skip_message = str(skip_info.get("message") or "entry skipped")
            self._emit_runtime(
                {
                    "type": "SKIP",
                    "message": skip_message,
                    "symbol": selected_symbol,
                    "candidate_count": len(markets),
                    "skip_code": str(skip_info.get("code") or ""),
                    "skip_detail": skip_info,
                }
            )
            return
        position_dict = self._position_to_dict(entry_position, symbol=selected_symbol)
        self._session_manager.set_active_position(position_dict)
        self._emit_runtime(
            {
                "type": "ENTRY",
                "symbol": selected_symbol,
                "position": position_dict,
                "market_id": market.market_id,
                "yes_ratio_pct": ratio,
            }
        )

    async def _reconcile_unresolved_positions(self) -> None:
        state = self._session_manager.get_state()
        raw_queue = list(getattr(state, "unresolved_positions", []) or [])
        if not raw_queue:
            return

        next_queue: list[dict[str, Any]] = []
        queue_changed = False
        for idx, record in enumerate(raw_queue):
            normalized = self._normalize_unresolved_record(record)
            if normalized is None:
                queue_changed = True
                continue

            position_payload = cast(dict[str, Any], normalized["position"])
            order_id = str(normalized.get("order_id") or position_payload.get("order_id") or "")
            position = self._position_from_state(position_payload)
            pnl = await self._executor.get_position_result(position)
            if pnl is None:
                normalized["attempt_count"] = int(normalized.get("attempt_count") or 0) + 1
                normalized["last_checked_at"] = _utc_now().isoformat()
                next_queue.append(normalized)
                continue

            queue_changed = True
            reason = self._session_manager.on_trade_result(pnl)
            self._signal_engine.on_trade_result(won=float(pnl) >= 0.0, signal_direction=position.outcome)
            self._ml_live_trade_count += 1
            self._bus.publish(
                _ML_UPDATED_EVENT,
                {
                    "trade_count": int(self._ml_live_trade_count),
                    "model": "online",
                },
            )
            self._emit_runtime(
                {
                    "type": "TRADE_RESULT",
                    "pnl_usdc": pnl,
                    "stop_reason": reason,
                    "order_id": order_id,
                    "deferred": True,
                }
            )
            if reason:
                await self._executor.cancel_all()
                self._session_manager.stop_session(reason)
                self._emit_runtime({"type": "STOPPED", "reason": reason})
                for tail in raw_queue[idx + 1 :]:
                    tail_normalized = self._normalize_unresolved_record(tail)
                    if tail_normalized is not None:
                        next_queue.append(tail_normalized)
                break

        if queue_changed or len(next_queue) != len(raw_queue):
            self._session_manager.set_unresolved_positions(next_queue, version=1)

    @staticmethod
    def _build_unresolved_record(position_payload: dict[str, Any]) -> dict[str, Any]:
        payload = dict(position_payload)
        return {
            "order_id": str(payload.get("order_id") or ""),
            "position": payload,
            "deferred_at": _utc_now().isoformat(),
            "last_checked_at": None,
            "attempt_count": 0,
        }

    @staticmethod
    def _normalize_unresolved_record(record: Any) -> dict[str, Any] | None:
        if not isinstance(record, dict):
            return None

        normalized = cast(dict[str, Any], dict(record))
        raw_position = normalized.get("position")
        if isinstance(raw_position, dict):
            position_payload = cast(dict[str, Any], dict(raw_position))
        else:
            position_payload = dict(normalized)

        order_id = str(normalized.get("order_id") or position_payload.get("order_id") or "")
        if not order_id:
            return None

        return {
            "order_id": order_id,
            "position": position_payload,
            "deferred_at": str(normalized.get("deferred_at") or _utc_now().isoformat()),
            "last_checked_at": normalized.get("last_checked_at"),
            "attempt_count": int(_try_int(normalized.get("attempt_count")) or 0),
        }

    def _emit_runtime(self, payload: dict[str, Any]) -> None:
        self._bus.publish(_RUNTIME_EVENT, payload)

    def _on_runtime_event(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        event_type = str(data.get("type") or "").upper()
        if event_type == "ERROR":
            self._append_log(str(data.get("message") or "runtime error"))
        elif event_type == "UNRESOLVED_DEFERRED":
            order_id = str(data.get("order_id") or "-")
            msg = str(data.get("message") or "position deferred for later reconciliation")
            self._append_log(f"deferred unresolved: {order_id} | {msg}")
        elif event_type == "SKIP":
            extra = ""
            if data.get("symbol"):
                extra = f" [{data.get('symbol')}]"
            elif data.get("candidate_count") is not None:
                extra = f" [candidates={data.get('candidate_count')}]"
            msg = str(data.get("message") or "")
            gamma = data.get("gamma_markets")
            breakdown = data.get("reject_breakdown")
            ccxt_errors = data.get("ccxt_errors")
            if gamma is not None:
                msg += f" | gamma={gamma}"
            if breakdown and isinstance(breakdown, dict):
                typed_breakdown: dict[str, int] = {}
                for raw_key, raw_value in breakdown.items():
                    value_int = _try_int(raw_value)
                    if value_int is None:
                        continue
                    typed_breakdown[str(raw_key)] = value_int
                if typed_breakdown:
                    sorted_items = sorted(typed_breakdown.items(), key=lambda item: item[1], reverse=True)
                    parts = " ".join(f"{key}={value}" for key, value in sorted_items)
                    msg += f" | {parts}"
            if ccxt_errors is not None:
                ccxt_error_count = _try_int(ccxt_errors)
                if ccxt_error_count is not None and ccxt_error_count > 0:
                    msg += f" | ccxt_errors={ccxt_error_count}"

            symbol_signals = data.get("symbol_signals")
            if msg == "no signal candidate" and isinstance(symbol_signals, list):
                symbol_signal_rows = cast(list[Any], symbol_signals)
                best_signal: dict[str, Any] | None = None
                best_score = -10**9
                preview_parts: list[str] = []
                for row in symbol_signal_rows:
                    if not isinstance(row, dict):
                        continue
                    row_dict = cast(dict[str, Any], row)
                    symbol = str(row_dict.get("symbol") or "-")
                    err = row_dict.get("error")
                    if err:
                        if len(preview_parts) < 4:
                            preview_parts.append(f"{symbol}:ERR")
                        continue
                    direction = str(row_dict.get("direction") or "-")
                    score_val = _try_int(row_dict.get("score"))
                    if score_val is None:
                        continue
                    if len(preview_parts) < 4:
                        preview_parts.append(f"{symbol}:{direction}/{score_val}")
                    if score_val > best_score:
                        best_score = score_val
                        best_signal = row_dict

                if best_signal is not None:
                    signal_symbol = str(best_signal.get("symbol") or "-")
                    signal_direction = str(best_signal.get("direction") or "-")
                    signal_score = _safe_int(best_signal.get("score"), 0)
                    signal_breakdown = best_signal.get("breakdown")
                    if not isinstance(signal_breakdown, dict):
                        signal_breakdown = {}
                    self._latest_signal = {
                        "symbol": signal_symbol,
                        "direction": signal_direction,
                        "score": signal_score,
                        "breakdown": signal_breakdown,
                    }
                    self._selected_symbol = signal_symbol

                    if "ml_probability" in signal_breakdown:
                        self._bus.publish(
                            _ML_PREDICT_EVENT,
                            {
                                "probability": float(signal_breakdown.get("ml_probability") or 0.0),
                                "xgb_prob": float(signal_breakdown.get("ml_xgb_prob") or 0.0),
                                "lstm_prob": float(signal_breakdown.get("ml_lstm_prob") or 0.0),
                                "bayesian_prob": float(signal_breakdown.get("ml_bayesian_prob") or 0.0),
                                "passes_gate": bool((signal_breakdown.get("ml_passes_gate") or 0.0) >= 1.0),
                                "is_cold_start": bool((signal_breakdown.get("ml_is_cold_start") or 0.0) >= 1.0),
                            },
                        )

                    msg += f" | top={signal_symbol}:{signal_direction}/{signal_score}"

                if preview_parts:
                    msg += " | scan=" + ", ".join(preview_parts)
            self._append_log(f"skip{extra}: {msg}")
        elif event_type == "SIGNAL":
            self._latest_signal = {
                "symbol": data.get("symbol"),
                "direction": data.get("direction"),
                "score": data.get("score"),
                "breakdown": data.get("breakdown") or {},
            }
            if data.get("symbol"):
                self._selected_symbol = str(data.get("symbol"))
            if data.get("candidate_count") is not None:
                try:
                    self._candidate_count = int(data.get("candidate_count") or 0)
                except (TypeError, ValueError):
                    pass
            breakdown = self._latest_signal.get("breakdown") or {}
            if isinstance(breakdown, dict) and "ml_probability" in breakdown:
                self._bus.publish(
                    _ML_PREDICT_EVENT,
                    {
                        "probability": float(breakdown.get("ml_probability") or 0.0),
                        "xgb_prob": float(breakdown.get("ml_xgb_prob") or 0.0),
                        "lstm_prob": float(breakdown.get("ml_lstm_prob") or 0.0),
                        "bayesian_prob": float(breakdown.get("ml_bayesian_prob") or 0.0),
                        "passes_gate": bool((breakdown.get("ml_passes_gate") or 0.0) >= 1.0),
                        "is_cold_start": bool((breakdown.get("ml_is_cold_start") or 0.0) >= 1.0),
                    },
                )
        elif event_type == "RATIO":
            ratio = _safe_float(data.get("yes_ratio_pct"), float("nan"))
            self._latest_ratio = ratio if ratio == ratio else None
        elif event_type == "ENTRY":
            symbol_text = f"{data.get('symbol')} -> " if data.get("symbol") else ""
            self._append_log(f"entry placed: {symbol_text}{data.get('market_id')}")
        elif event_type == "CYCLE_SUMMARY":
            gamma = _safe_int(data.get("gamma_markets"), 0)
            parsed = _safe_int(data.get("parsed_markets"), 0)
            symbols = _safe_int(data.get("symbol_candidates"), 0)
            best_symbol = str(data.get("best_symbol") or "-")
            best_score = _safe_int(data.get("best_score"), 0)
            self._append_log(
                (
                    "cycle summary: "
                    f"gamma={gamma} parsed={parsed} symbols={symbols} "
                    f"best={best_symbol} score={best_score}"
                )
            )
        elif event_type == "TRADE_RESULT":
            pnl = data.get("pnl_usdc")
            self._append_log(f"trade settled pnl={pnl}")
        elif event_type == "STOPPED":
            self._append_log(f"session auto-stopped: {data.get('reason')}")
            self._stop_worker()
        self._sync_ui_from_state()
        self._refresh_start_stop_buttons()

    def _sync_ui_from_state(self) -> None:
        state = self._session_manager.get_state()
        status = str(state.status).upper()
        self._set_text_value("btc_auto_status", status)
        self._set_text_color("btc_auto_status", self._status_color(status))
        self._set_text_value("btc_auto_pnl", f"PnL: ${state.capital_current - state.capital_initial:+.2f} ({state.pnl_pct:+.2f}%)")
        self._set_text_color("btc_auto_pnl", self._profit_loss_color(state.capital_current - state.capital_initial))
        self._set_text_value("btc_auto_trades", f"Trades: {state.trades_won}W / {state.trades_lost}L")
        if state.trades_won > state.trades_lost:
            self._set_text_color("btc_auto_trades", _SUCCESS_TEXT_COLOR)
        elif state.trades_lost > state.trades_won:
            self._set_text_color("btc_auto_trades", _ERROR_TEXT_COLOR)
        else:
            self._set_text_color("btc_auto_trades", _DIM_TEXT_COLOR)
        tp_value = state.capital_initial * (1.0 + state.tp_target_pct / 100.0) if state.capital_initial else 0.0
        sl_value = state.capital_initial * (1.0 - state.sl_floor_pct / 100.0) if state.capital_initial else 0.0
        self._set_text_value("btc_auto_targets", f"TP target: ${tp_value:.2f} | SL floor: ${sl_value:.2f}")
        self._set_text_color("btc_auto_targets", _WARNING_TEXT_COLOR)

        progress = 0.0
        if state.tp_target_pct > 0:
            progress = max(0.0, min(1.0, state.pnl_pct / state.tp_target_pct))
        if dpg.does_item_exist("btc_auto_progress"):
            dpg.set_value("btc_auto_progress", float(progress))

        direction = str(self._latest_signal.get("direction") or "-")
        signal_symbol = str(self._latest_signal.get("symbol") or self._selected_symbol or "-")
        score = self._latest_signal.get("score")
        breakdown = self._latest_signal.get("breakdown") or {}
        self._set_text_value("btc_auto_signal_direction", f"Direction: {direction} ({signal_symbol})")
        self._set_text_color("btc_auto_signal_direction", self._direction_color(direction))
        self._set_text_value("btc_auto_signal_score", f"Score: {score if score is not None else '-'}")
        if isinstance(score, (int, float)):
            threshold = int(self._config.signal.score_threshold)
            down_threshold = 100 - threshold
            if int(score) >= threshold or int(score) <= down_threshold:
                self._set_text_color("btc_auto_signal_score", _SUCCESS_TEXT_COLOR)
            else:
                self._set_text_color("btc_auto_signal_score", _WARNING_TEXT_COLOR)
        else:
            self._set_text_color("btc_auto_signal_score", _DIM_TEXT_COLOR)
        self._set_text_value("btc_auto_signal_breakdown", f"Breakdown: {self._short_breakdown(breakdown)}")
        self._set_text_color("btc_auto_signal_breakdown", _INFO_TEXT_COLOR)
        if self._latest_ratio is None:
            self._set_text_value("btc_auto_signal_ratio", "Polymarket YES ratio: -")
            self._set_text_color("btc_auto_signal_ratio", _DIM_TEXT_COLOR)
        else:
            self._set_text_value("btc_auto_signal_ratio", f"Polymarket YES ratio: {self._latest_ratio:.2f}%")
            if float(self._config.entry.poly_ratio_min) <= self._latest_ratio <= float(self._config.entry.poly_ratio_max):
                self._set_text_color("btc_auto_signal_ratio", _SUCCESS_TEXT_COLOR)
            else:
                self._set_text_color("btc_auto_signal_ratio", _ERROR_TEXT_COLOR)
        self._set_text_value("btc_auto_selected_symbol", f"Selected symbol: {self._selected_symbol or '-'}")
        self._set_text_color("btc_auto_selected_symbol", _INFO_TEXT_COLOR)
        self._set_text_value("btc_auto_candidate_count", f"Candidates: {int(self._candidate_count)}")
        self._set_text_color("btc_auto_candidate_count", _DIM_TEXT_COLOR)
        scanned = ", ".join(self._last_scanned_symbols[:8]) if self._last_scanned_symbols else "-"
        self._set_text_value("btc_auto_last_scanned_symbols", f"Last scanned symbols: {scanned}")
        self._set_text_color("btc_auto_last_scanned_symbols", _DIM_TEXT_COLOR)

        active = state.active_position or {}
        if active:
            amount_usdc = _safe_float(active.get("amount_usdc"), 0.0)
            entry_price = _safe_float(active.get("entry_price"), 0.0)
            active_symbol = str(active.get("symbol") or "-")
            self._set_text_value("btc_auto_position_market", f"Market: {active.get('market_id')} | Symbol: {active_symbol}")
            self._set_text_color("btc_auto_position_market", _INFO_TEXT_COLOR)
            self._set_text_value("btc_auto_position_side", f"Side: {active.get('outcome')}")
            self._set_text_color("btc_auto_position_side", self._direction_color(active.get("outcome")))
            self._set_text_value("btc_auto_position_amount", f"Amount: ${amount_usdc:.2f}")
            self._set_text_color("btc_auto_position_amount", _MATRIX_TEXT_COLOR)
            self._set_text_value(
                "btc_auto_position_meta",
                f"Entry: {entry_price:.4f} | Expires: {self._format_timestamp(active.get('closes_at'))} | Status: {active.get('status', '-')}",
            )
            self._set_text_color("btc_auto_position_meta", _DIM_TEXT_COLOR)
        else:
            self._set_text_value("btc_auto_position_market", "Market: -")
            self._set_text_color("btc_auto_position_market", _DIM_TEXT_COLOR)
            self._set_text_value("btc_auto_position_side", "Side: -")
            self._set_text_color("btc_auto_position_side", _DIM_TEXT_COLOR)
            self._set_text_value("btc_auto_position_amount", "Amount: -")
            self._set_text_color("btc_auto_position_amount", _DIM_TEXT_COLOR)
            self._set_text_value("btc_auto_position_meta", "Entry: - | Expires: - | Status: -")
            self._set_text_color("btc_auto_position_meta", _DIM_TEXT_COLOR)

        ml_prob = self._latest_ml_predict.get("probability")
        if ml_prob is None:
            self._set_text_value("btc_auto_ml_signal", "ML SIGNAL: -")
            self._set_text_color("btc_auto_ml_signal", _DIM_TEXT_COLOR)
        else:
            self._set_text_value(
                "btc_auto_ml_signal",
                (
                    f"ML SIGNAL: P={float(ml_prob):.3f} "
                    f"XGB={float(self._latest_ml_predict.get('xgb_prob') or 0.0):.3f} "
                    f"LSTM={float(self._latest_ml_predict.get('lstm_prob') or 0.0):.3f} "
                    f"Bayes={float(self._latest_ml_predict.get('bayesian_prob') or 0.0):.3f} "
                    f"PASS={bool(self._latest_ml_predict.get('passes_gate'))}"
                ),
            )
            if bool(self._latest_ml_predict.get("passes_gate")):
                self._set_text_color("btc_auto_ml_signal", _SUCCESS_TEXT_COLOR)
            else:
                self._set_text_color("btc_auto_ml_signal", _WARNING_TEXT_COLOR)
        self._set_text_value("btc_auto_ml_live_trades", str(int(self._ml_live_trade_count)))
        self._set_text_color("btc_auto_ml_live_trades", _MATRIX_TEXT_COLOR)

        self._set_text_value("btc_auto_logs", "\n".join(self._logs))

    def _refresh_start_stop_buttons(self) -> None:
        status = self._session_manager.get_state().status
        running = status == "RUNNING"
        if dpg.does_item_exist("btc_auto_btn_start"):
            dpg.configure_item("btc_auto_btn_start", enabled=not running)
        if dpg.does_item_exist("btc_auto_btn_stop"):
            dpg.configure_item("btc_auto_btn_stop", enabled=running)

    def _btca_tp_bind_subscriptions(self) -> None:
        if self._tp_subscriptions_bound:
            return
        self._bus.subscribe("CONTROL_STATUS", self._btca_tp_on_control_status)
        self._bus.subscribe("TP_ENGINE_STATUS", self._btca_tp_on_engine_status)
        self._bus.subscribe("TP_POSITIONS_UPDATED", self._btca_tp_on_positions_updated)
        self._bus.subscribe("TP_POSITION_TRIGGERED", self._btca_tp_on_position_triggered)
        self._bus.subscribe("TP_POSITION_CLOSE_RESULT", self._btca_tp_on_position_close_result)
        self._bus.subscribe("LOG_LINE", self._btca_tp_on_log_line)
        self._bus.subscribe("TP_EXCLUSIVE_OWNER", self._btca_tp_on_exclusive_owner)
        self._tp_subscriptions_bound = True

    def _btca_tp_sync_controls(self) -> None:
        proxy = self._tp_proxy
        if proxy is None:
            return
        self._btca_tp_apply_config_to_controls(proxy.get_take_profit_positions_config())

    def _btca_tp_apply_config_to_controls(self, config: dict[str, bool | float | int]) -> None:
        if dpg.does_item_exist("btca_tp_enabled"):
            dpg.set_value("btca_tp_enabled", bool(config["tp_pos_enabled"]))
        if dpg.does_item_exist("btca_tp_target_pct"):
            dpg.set_value("btca_tp_target_pct", float(config["tp_pos_target_pct"]))
        if dpg.does_item_exist("btca_tp_slippage_pct"):
            dpg.set_value("btca_tp_slippage_pct", float(config["tp_pos_slippage_pct"]))
        if dpg.does_item_exist("btca_tp_interval_sec"):
            dpg.set_value("btca_tp_interval_sec", int(config["tp_pos_scan_interval_sec"]))
        if dpg.does_item_exist("btca_tp_retry_max"):
            dpg.set_value("btca_tp_retry_max", int(config["tp_pos_retry_max"]))
        if dpg.does_item_exist("btca_tp_retry_backoff"):
            dpg.set_value("btca_tp_retry_backoff", float(config["tp_pos_retry_backoff_sec"]))

    def _btca_tp_on_apply(self, *_args: object) -> None:
        proxy = self._tp_proxy
        if proxy is None:
            self._btca_tp_append_log("Cannot apply TP config: control proxy unavailable.", level="warning")
            return
        config = proxy.apply_take_profit_positions_config(
            enabled=bool(dpg.get_value("btca_tp_enabled")),
            target_pct=float(dpg.get_value("btca_tp_target_pct")),
            slippage_pct=float(dpg.get_value("btca_tp_slippage_pct")),
            scan_interval_sec=int(dpg.get_value("btca_tp_interval_sec")),
            retry_max=int(dpg.get_value("btca_tp_retry_max")),
            retry_backoff_sec=float(dpg.get_value("btca_tp_retry_backoff")),
        )
        self._btca_tp_apply_config_to_controls(config)
        pushed = self._btca_tp_push_config_to_service(config)
        if pushed:
            self._btca_tp_append_log("Applied TP config and pushed to service.")
        else:
            self._btca_tp_append_log("Applied TP config locally.")

    def _btca_tp_on_start(self, *_args: object) -> None:
        if bool(settings.paper_mode):
            self._btca_tp_append_log("TP engine blocked: Paper Mode is ON.", level="warning")
            self._btca_tp_apply_mode_state()
            return
        self._btca_tp_on_apply()
        if self._btca_tp_set_service_enabled(True):
            self._btca_tp_append_log("TP engine start requested.")
            return
        self._btca_tp_append_log("TP engine unavailable: service is not ready.", level="warning")

    def _btca_tp_on_stop(self, *_args: object) -> None:
        if self._btca_tp_set_service_enabled(False):
            self._btca_tp_append_log("TP engine stop requested.")
            return
        self._btca_tp_append_log("TP engine unavailable: service is not ready.", level="warning")

    def _btca_tp_set_service_enabled(self, enabled: bool) -> bool:
        service = self._tp_service
        if service is None:
            return False

        for name in ("set_enabled", "set_scan_enabled"):
            method = getattr(service, name, None)
            if callable(method):
                try:
                    method(bool(enabled))
                    return True
                except Exception as exc:
                    self._btca_tp_append_log(f"TP service {name} failed: {exc}", level="warning")
                    return False

        method_names = ("start", "start_engine") if enabled else ("stop", "stop_engine", "shutdown")
        for name in method_names:
            method = getattr(service, name, None)
            if callable(method):
                try:
                    method()
                    return True
                except Exception as exc:
                    self._btca_tp_append_log(f"TP service {name} failed: {exc}", level="warning")
                    return False
        return False

    def _btca_tp_push_config_to_service(self, config: dict[str, bool | float | int]) -> bool:
        service = self._tp_service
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
                    self._btca_tp_append_log(f"TP service {name} failed: {exc}", level="warning")
                    return False
            except Exception as exc:
                self._btca_tp_append_log(f"TP service {name} failed: {exc}", level="warning")
                return False
        return False

    def _btca_tp_on_enabled_changed(self, _sender: Any, app_data: Any) -> None:
        owner = "btca" if bool(app_data) else None
        self._bus.publish("TP_EXCLUSIVE_OWNER", {"owner": owner})

    def _btca_tp_on_exclusive_owner(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        owner = str(data.get("owner") or "").strip().lower()
        self._btca_tp_set_locked(owner == "tp")

    def _btca_tp_set_locked(self, locked: bool) -> None:
        self._tp_locked = bool(locked)

        if dpg.does_item_exist("btca_tp_section_group"):
            if self._tp_locked and dpg.does_item_exist("tp_locked_overlay_theme"):
                dpg.bind_item_theme("btca_tp_section_group", "tp_locked_overlay_theme")
            else:
                dpg.bind_item_theme("btca_tp_section_group", 0)

        for tag in _BTCA_TP_INTERACTIVE_TAGS:
            if dpg.does_item_exist(tag):
                dpg.configure_item(tag, enabled=not self._tp_locked)

        notice = "BTCA TP locked: TP tab dang nam quyen dieu khien." if self._tp_locked else ""
        self._set_text_value("btca_tp_lock_notice", notice)
        self._btca_tp_apply_mode_state()

    def _btca_tp_on_engine_status(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        if not data:
            return
        if isinstance(data.get("running"), bool):
            self._tp_engine_state = "RUNNING" if bool(data.get("running")) else "STOPPED"
        else:
            state = data.get("state", data.get("status", self._tp_engine_state))
            self._tp_engine_state = str(state).upper()
        reason = data.get("reason")
        if reason is not None:
            self._tp_engine_reason = str(reason)
        pending_count = self._btca_tp_to_float(data.get("pending_count"), default=0.0)
        degraded_count = self._btca_tp_to_float(data.get("degraded_alert_count"), default=0.0)
        if pending_count and pending_count > 0:
            self._tp_engine_reason = f"{self._tp_engine_reason} | pending={int(pending_count)}"
        if degraded_count and degraded_count > 0:
            self._tp_engine_reason = f"{self._tp_engine_reason} | degraded={int(degraded_count)}"
        self._btca_tp_render_engine_status()
        self._btca_tp_apply_mode_state()

    def _btca_tp_on_positions_updated(self, payload: Any) -> None:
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

        self._tp_positions = [
            normalized
            for item in rows
            for normalized in [self._btca_tp_normalize_position_row(item)]
            if normalized is not None
        ]
        valid_row_ids = {str(row.get("_row_id", "")) for row in self._tp_positions}
        self._tp_expanded_rows.intersection_update(valid_row_ids)
        self._btca_tp_render_positions()

    def _btca_tp_on_position_close_result(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        if not data:
            return
        success = bool(data.get("success"))
        market = str(data.get("market", data.get("market_id", "-")))
        action = str(data.get("action", data.get("last_action", "CLOSE")))
        error = str(data.get("error", data.get("last_error", ""))).strip()
        if success:
            self._btca_tp_append_log(f"{action} success for {market}.")
            return
        if error:
            self._btca_tp_append_log(f"{action} failed for {market}: {error}", level="warning")
            return
        self._btca_tp_append_log(f"{action} failed for {market}.", level="warning")

    def _btca_tp_on_position_triggered(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        if not data:
            return
        market = str(data.get("market", data.get("market_id", "-")))
        pnl_pct = self._btca_tp_to_float(data.get("pnl_pct"), default=None)
        threshold_pct = self._btca_tp_to_float(data.get("threshold_pct"), default=None)
        threshold_source = str(data.get("threshold_source") or "global").strip().lower()
        threshold_suffix = " OVERRIDE" if threshold_source == "override" else ""
        self._btca_tp_append_log(
            f"TRIGGER {market}: pnl={self._btca_tp_format_percent(pnl_pct)} threshold={self._btca_tp_format_percent(threshold_pct)}{threshold_suffix}"
        )

    def _btca_tp_on_control_status(self, _payload: Any) -> None:
        self._btca_tp_apply_mode_state()

    def _btca_tp_on_log_line(self, payload: Any) -> None:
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
        self._btca_tp_append_log(message, level=level, timestamp=data.get("timestamp"))

    def _btca_tp_render_engine_status(self) -> None:
        self._set_text_value("btca_tp_engine_state", self._tp_engine_state)
        self._set_text_color("btca_tp_engine_state", self._status_color(self._tp_engine_state))
        self._set_text_value("btca_tp_engine_reason", self._tp_engine_reason)

    def _btca_tp_apply_mode_state(self) -> None:
        if self._tp_locked:
            for tag in _BTCA_TP_INTERACTIVE_TAGS:
                if dpg.does_item_exist(tag):
                    dpg.configure_item(tag, enabled=False)
            self._set_text_value("btca_tp_mode_notice", "BTCA TP panel is locked by TP tab ownership.")
            return

        service_ready = self._tp_service is not None
        paper_mode = bool(settings.paper_mode)
        engine_running = str(self._tp_engine_state).upper() == "RUNNING"

        hotreload_enabled = not paper_mode
        restart_required_enabled = (not paper_mode) and (not engine_running)

        for tag in ("btca_tp_enabled", "btca_tp_target_pct", "btca_tp_slippage_pct", "btca_tp_apply_btn"):
            if dpg.does_item_exist(tag):
                dpg.configure_item(tag, enabled=hotreload_enabled)

        for tag in ("btca_tp_interval_sec", "btca_tp_retry_max", "btca_tp_retry_backoff"):
            if dpg.does_item_exist(tag):
                dpg.configure_item(tag, enabled=restart_required_enabled)

        if dpg.does_item_exist("btca_tp_start_btn"):
            dpg.configure_item("btca_tp_start_btn", enabled=restart_required_enabled and service_ready)
        if dpg.does_item_exist("btca_tp_stop_btn"):
            dpg.configure_item("btca_tp_stop_btn", enabled=(not paper_mode) and engine_running and service_ready)

        notice = ""
        if paper_mode:
            notice = "TP engine is disabled while Paper Mode is ON."
        elif engine_running:
            notice = "TP engine is RUNNING. Interval/Retry/Backoff locked - stop engine to change."
        elif not service_ready:
            notice = "TP engine service is unavailable. Waiting for backend hook."
        self._set_text_value("btca_tp_mode_notice", notice)

    def _btca_tp_render_positions(self) -> None:
        if not dpg.does_item_exist("btca_tp_table"):
            return
        dpg.delete_item("btca_tp_table", children_only=True, slot=1)

        if not self._tp_positions:
            with dpg.table_row(parent="btca_tp_table"):
                dpg.add_text("No open positions")
                for _ in range(_BTCA_TP_TABLE_COLUMNS - 1):
                    dpg.add_text("")
            return

        for row in self._tp_positions:
            row_id = str(row.get("_row_id", ""))
            expanded = row_id in self._tp_expanded_rows
            expand_icon = "v" if expanded else ">"
            trigger = str(row["will_trigger"])
            trigger_color = (220, 220, 220)
            if trigger == "YES":
                trigger_color = (123, 237, 159)
            elif trigger == "STALE":
                trigger_color = (255, 214, 10)
            elif trigger == "NO":
                trigger_color = (160, 160, 160)

            pnl_abs_color = self._btca_tp_pnl_color(self._btca_tp_to_float(row.get("_pnl_abs_value"), default=None))
            pnl_pct_color = self._btca_tp_pnl_color(self._btca_tp_to_float(row.get("_pnl_pct_value"), default=None))
            threshold_color = _ERROR_TEXT_COLOR if bool(row.get("has_override")) else (220, 220, 220)

            with dpg.table_row(parent="btca_tp_table"):
                dpg.add_button(
                    label=f"{expand_icon}##btca_tp_expand_{row_id}",
                    width=24,
                    callback=self._btca_tp_on_toggle_detail,
                    user_data=row_id,
                )
                dpg.add_text(self._truncate(str(row["market"]), 56))
                dpg.add_text(row["outcome"])
                dpg.add_text(row["qty"])
                dpg.add_text(row["avg_entry"])
                dpg.add_text(row["cost"])
                dpg.add_text(row["current"])
                dpg.add_text(row["quote_age"])
                dpg.add_text(row["pnl_abs"], color=pnl_abs_color)
                dpg.add_text(row["pnl_pct"], color=pnl_pct_color)
                dpg.add_text(row["threshold"], color=threshold_color)
                dpg.add_text(trigger, color=trigger_color)
                dpg.add_text(row["last_action"])

            if expanded:
                detail_line_1, detail_line_2, detail_line_3 = self._btca_tp_build_detail_lines(row)
                token_id = str(row.get("token_id") or row_id).strip()
                input_tag = f"btca_tp_override_input_{token_id}"
                dec_tag = f"btca_tp_override_dec_btn_{token_id}"
                inc_tag = f"btca_tp_override_inc_btn_{token_id}"
                set_tag = f"btca_tp_override_set_btn_{token_id}"
                clear_tag = f"btca_tp_override_clear_btn_{token_id}"
                with dpg.table_row(parent="btca_tp_table"):
                    dpg.add_text("")
                    with dpg.group(horizontal=False):
                        dpg.add_text(detail_line_1, color=_MATRIX_TEXT_COLOR)
                        dpg.add_text(detail_line_2, color=_MATRIX_TEXT_COLOR)
                        dpg.add_text(detail_line_3, color=_MATRIX_TEXT_COLOR)
                        with dpg.group(horizontal=True):
                            dpg.add_text("TP Override %", color=(255, 214, 10))
                            override_default = float(row.get("override_input_default") or 10.0)
                            if dpg.does_item_exist(input_tag):
                                dpg.set_value(input_tag, override_default)
                            else:
                                dpg.add_input_float(
                                    tag=input_tag,
                                    default_value=override_default,
                                    min_value=0.1,
                                    max_value=1000.0,
                                    min_clamped=True,
                                    max_clamped=True,
                                    width=88,
                                    step=0.0,
                                    format="%.2f",
                                )
                            dpg.bind_item_theme(input_tag, "tp_input_theme_dark")
                            dpg.add_spacer(width=2)
                            dpg.add_button(
                                label="+",
                                tag=inc_tag,
                                callback=self._btca_tp_on_adjust_row_tp_override,
                                user_data={"token_id": token_id, "input_tag": input_tag, "delta": 5.0},
                                width=28,
                            )
                            dpg.bind_item_theme(inc_tag, "tp_btn_theme_orange")
                            dpg.add_button(
                                label="-",
                                tag=dec_tag,
                                callback=self._btca_tp_on_adjust_row_tp_override,
                                user_data={"token_id": token_id, "input_tag": input_tag, "delta": -5.0},
                                width=28,
                            )
                            dpg.bind_item_theme(dec_tag, "tp_btn_theme_orange")
                            dpg.add_spacer(width=4)
                            dpg.add_button(
                                label="Set",
                                tag=set_tag,
                                callback=self._btca_tp_on_set_row_tp_override,
                                user_data={"token_id": token_id, "input_tag": input_tag},
                                width=56,
                            )
                            dpg.bind_item_theme(set_tag, "tp_btn_theme_orange")
                            dpg.add_button(
                                label="Clear",
                                tag=clear_tag,
                                callback=self._btca_tp_on_clear_row_tp_override,
                                user_data={"token_id": token_id, "input_tag": input_tag},
                                width=56,
                            )
                            dpg.bind_item_theme(clear_tag, "tp_btn_theme_orange")
                    for _ in range(_BTCA_TP_TABLE_COLUMNS - 2):
                        dpg.add_text("")

    def _btca_tp_render_logs(self) -> None:
        if not dpg.does_item_exist("btca_tp_log_container"):
            return
        dpg.delete_item("btca_tp_log_container", children_only=True)
        for text, color in self._tp_logs:
            dpg.add_text(text, parent="btca_tp_log_container", color=color, wrap=0)
        dpg.set_y_scroll("btca_tp_log_container", -1.0)

    def _btca_tp_append_log(self, message: str, *, level: str = "info", timestamp: Any = None) -> None:
        ts_value = timestamp if timestamp is not None else datetime.now(timezone.utc)
        ts_text = self._format_timestamp(ts_value)
        level_key = str(level or "info").lower()
        level_text = level_key.upper()
        color = _BTCA_TP_LOG_COLORS.get(level_key, _BTCA_TP_LOG_COLORS["info"])
        self._tp_logs.append((f"{ts_text} [{level_text}] {message}", color))
        self._btca_tp_render_logs()

    def _btca_tp_on_toggle_detail(self, _sender: Any, _app_data: Any, user_data: Any) -> None:
        row_id = str(user_data or "").strip()
        if not row_id:
            return
        if row_id in self._tp_expanded_rows:
            self._tp_expanded_rows.remove(row_id)
        else:
            self._tp_expanded_rows.add(row_id)
        self._btca_tp_render_positions()

    def _btca_tp_on_adjust_row_tp_override(self, _sender: Any, _app_data: Any, user_data: Any) -> None:
        data = self._payload_dict(user_data)
        token_id = str(data.get("token_id") or "").strip()
        input_tag = str(data.get("input_tag") or "").strip()
        delta = self._btca_tp_to_float(data.get("delta"), default=0.0) or 0.0
        if not token_id:
            self._btca_tp_append_log("Cannot adjust TP override: token_id missing.", level="warning")
            return
        if not input_tag or (not dpg.does_item_exist(input_tag)):
            self._btca_tp_append_log(f"Cannot adjust TP override for {token_id}: input field unavailable.", level="warning")
            return

        current_value = self._btca_tp_normalize_override_value(dpg.get_value(input_tag))
        if current_value is None:
            global_default = 10.0
            if self._tp_proxy is not None:
                global_default = self._btca_tp_to_float(
                    self._tp_proxy.get_take_profit_positions_config().get("tp_pos_target_pct"),
                    default=10.0,
                ) or 10.0
            current_value = float(global_default)
        next_value = self._btca_tp_normalize_override_value(current_value + delta)
        if next_value is None:
            return
        dpg.set_value(input_tag, next_value)
        self._btca_tp_on_set_row_tp_override(_sender, _app_data, {"token_id": token_id, "input_tag": input_tag})

    def _btca_tp_on_set_row_tp_override(self, _sender: Any, _app_data: Any, user_data: Any) -> None:
        data = self._payload_dict(user_data)
        token_id = str(data.get("token_id") or "").strip()
        input_tag = str(data.get("input_tag") or "").strip()
        if not token_id:
            self._btca_tp_append_log("Cannot set TP override: token_id missing.", level="warning")
            return
        if not input_tag or (not dpg.does_item_exist(input_tag)):
            self._btca_tp_append_log(f"Cannot set TP override for {token_id}: input field unavailable.", level="warning")
            return

        raw_value = dpg.get_value(input_tag)
        normalized_value = self._btca_tp_normalize_override_value(raw_value)
        if normalized_value is None:
            self._btca_tp_append_log(
                f"Invalid TP override input for token={token_id}. Please enter a numeric value.",
                level="warning",
            )
            return
        dpg.set_value(input_tag, normalized_value)

        service = self._tp_service
        if service is None:
            self._btca_tp_append_log(f"TP override service unavailable for token={token_id}.", level="warning")
            return

        set_method = getattr(service, "set_target_pct_override", None)
        if not callable(set_method):
            self._btca_tp_append_log("TP override is not supported by current service.", level="warning")
            return

        try:
            set_method(token_id, normalized_value)
        except Exception as exc:
            self._btca_tp_append_log(f"Failed to set TP override for token={token_id}: {exc}", level="warning")
            return

        self._btca_tp_append_log(f"Set TP override token={token_id} target={normalized_value:.2f}%")

    def _btca_tp_on_clear_row_tp_override(self, _sender: Any, _app_data: Any, user_data: Any) -> None:
        data = self._payload_dict(user_data)
        token_id = str(data.get("token_id") or "").strip()
        input_tag = str(data.get("input_tag") or "").strip()
        if not token_id:
            self._btca_tp_append_log("Cannot clear TP override: token_id missing.", level="warning")
            return

        service = self._tp_service
        if service is None:
            self._btca_tp_append_log(f"TP override service unavailable for token={token_id}.", level="warning")
            return

        clear_method = getattr(service, "clear_target_pct_override", None)
        if not callable(clear_method):
            self._btca_tp_append_log("TP override is not supported by current service.", level="warning")
            return

        try:
            removed = bool(clear_method(token_id))
        except Exception as exc:
            self._btca_tp_append_log(f"Failed to clear TP override for token={token_id}: {exc}", level="warning")
            return

        if input_tag and dpg.does_item_exist(input_tag):
            default_threshold = 10.0
            if self._tp_proxy is not None:
                default_threshold = self._btca_tp_to_float(
                    self._tp_proxy.get_take_profit_positions_config().get("tp_pos_target_pct"),
                    default=10.0,
                ) or 10.0
            dpg.set_value(input_tag, float(default_threshold))

        if removed:
            self._btca_tp_append_log(f"Cleared TP override for token={token_id}")
        else:
            self._btca_tp_append_log(f"No TP override found for token={token_id}", level="warning")

    def _btca_tp_normalize_position_row(self, payload: Any) -> dict[str, Any] | None:
        if hasattr(payload, "model_dump"):
            try:
                payload = payload.model_dump()  # type: ignore[call-arg]
            except Exception:
                return None
        if not isinstance(payload, dict):
            return None

        data = cast(dict[str, Any], payload)
        target = self._btca_tp_to_float(data.get("threshold_pct"), default=float(settings.tp_pos_target_pct))
        base_threshold_pct = self._btca_tp_to_float(data.get("base_threshold_pct"), default=float(settings.tp_pos_target_pct))
        override_threshold_pct = self._btca_tp_to_float(data.get("override_threshold_pct"), default=None)
        threshold_source = str(data.get("threshold_source") or "global").strip().lower()
        has_override = bool(data.get("has_override")) or (threshold_source == "override")
        quote_age = self._btca_tp_to_float(data.get("quote_age_sec", data.get("quote_age")), default=None)
        pnl_pct = self._btca_tp_to_float(data.get("pnl_pct"), default=None)
        will_trigger = data.get("will_trigger")
        stale = bool(data.get("is_stale")) or (quote_age is not None and quote_age > 10.0)
        trigger_text = self._btca_tp_normalize_trigger_text(will_trigger, pnl_pct=pnl_pct, target=target, stale=stale)
        pnl_abs = self._btca_tp_to_float(data.get("pnl_abs_usdc", data.get("pnl_usdc")), default=None)

        token_id = self._btca_tp_to_text(data.get("token_id"), "")
        threshold_text = self._btca_tp_format_percent(target)
        if has_override:
            threshold_text = f"{threshold_text} OVERRIDE"

        return {
            "_row_id": token_id
            or self._btca_tp_to_text(data.get("market", data.get("market_id")), "-")
            + ":"
            + self._btca_tp_to_text(data.get("outcome", data.get("side")), "-"),
            "token_id": token_id,
            "market": self._btca_tp_to_text(data.get("market", data.get("market_id", data.get("question"))), "-"),
            "outcome": self._btca_tp_to_text(data.get("outcome", data.get("side")), "-"),
            "qty": self._btca_tp_format_number(data.get("qty", data.get("net_qty", data.get("size"))), 4),
            "avg_entry": self._btca_tp_format_number(
                data.get("avg_entry", data.get("avg_entry_price", data.get("entry_price"))),
                4,
            ),
            "cost": self._btca_tp_format_number(data.get("cost_usdc", data.get("cost")), 2),
            "current": self._btca_tp_format_number(data.get("current_usdc", data.get("current")), 2),
            "quote_age": self._btca_tp_format_number(quote_age, 1),
            "pnl_abs": self._btca_tp_format_number(pnl_abs, 2),
            "pnl_pct": self._btca_tp_format_percent(pnl_pct),
            "_pnl_abs_value": pnl_abs,
            "_pnl_pct_value": pnl_pct,
            "threshold": threshold_text,
            "threshold_source": threshold_source,
            "has_override": has_override,
            "override_input_default": override_threshold_pct if override_threshold_pct is not None else base_threshold_pct,
            "will_trigger": trigger_text,
            "last_action": self._btca_tp_to_text(data.get("last_action", data.get("action")), "-"),
            "last_error": self._btca_tp_to_text(data.get("last_error", data.get("error")), ""),
            "updated_at": self._format_timestamp(data.get("updated_at", data.get("timestamp"))),
        }

    @staticmethod
    def _btca_tp_to_text(value: Any, default: str) -> str:
        text = str(value).strip() if value is not None else ""
        return text if text else default

    @staticmethod
    def _btca_tp_to_float(value: Any, *, default: float | None) -> float | None:
        if value is None:
            return default
        try:
            return float(value)
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _btca_tp_format_number(value: Any, precision: int) -> str:
        if value is None:
            return "-"
        try:
            return f"{float(value):.{precision}f}"
        except (TypeError, ValueError):
            return "-"

    @staticmethod
    def _btca_tp_format_percent(value: Any) -> str:
        if value is None:
            return "-"
        try:
            return f"{float(value):.2f}%"
        except (TypeError, ValueError):
            return "-"

    @staticmethod
    def _btca_tp_build_detail_lines(row: dict[str, Any]) -> tuple[str, str, str]:
        market_raw = str(row.get("market", "-")).strip() or "-"
        market_name, series_name = BTCAutoPanel._btca_tp_split_market_series(market_raw)
        last_error = str(row.get("last_error", "")).strip() or "-"
        updated_at = str(row.get("updated_at", "-")).strip() or "-"
        return (
            f"Market: {market_name}",
            f"Series: {series_name}",
            f"Last Error: {last_error} | Updated: {updated_at}",
        )

    @staticmethod
    def _btca_tp_split_market_series(market: str) -> tuple[str, str]:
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
    def _btca_tp_normalize_override_value(value: Any) -> float | None:
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            return None
        return max(0.1, min(parsed, 1000.0))

    @staticmethod
    def _btca_tp_pnl_color(value: float | None) -> tuple[int, int, int]:
        if value is None:
            return (220, 220, 220)
        if value > 0:
            return (123, 237, 159)
        if value < 0:
            return (255, 107, 107)
        return (220, 220, 220)

    @staticmethod
    def _btca_tp_normalize_trigger_text(value: Any, *, pnl_pct: float | None, target: float | None, stale: bool) -> str:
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

    def _append_log(self, message: str) -> None:
        self._logs.append(f"{_utc_now().strftime('%H:%M:%S')} {message}")

    def _build_ml_engine(self, config: BTCAutoConfig) -> Any | None:
        if _MLSignalEngine is None:
            return None
        if not bool(config.ml.enabled):
            return None
        try:
            engine = _MLSignalEngine(config.ml)
            loaded = engine.load_models()
            if not loaded:
                self._append_log(f"ml gate disabled: {engine.last_error or 'model artifacts missing/corrupt'}")
                return None
            return engine
        except Exception as exc:
            self._append_log(f"ml engine disabled: {exc}")
            return None

    def _set_ml_controls_enabled(self, enabled: bool) -> None:
        for tag in ("btc_auto_ml_btn_backtest", "btc_auto_ml_btn_train"):
            if dpg.does_item_exist(tag):
                dpg.configure_item(tag, enabled=bool(enabled))

    def _on_run_backtester(self, *_args: Any) -> None:
        if self._ml_busy:
            return
        if _BTCBacktester is None:
            self._append_log("ml backtester unavailable: missing dependencies")
            self._set_ml_status("UNAVAILABLE")
            return
        backtester_cls = _BTCBacktester
        cfg = self._collect_config_from_ui()
        months = int(dpg.get_value("btc_auto_ml_months") or cfg.ml.backtester.months_history)
        self._ml_busy = True
        self._set_ml_controls_enabled(False)
        self._set_ml_status("BACKTESTING")

        def _job() -> None:
            try:
                backtester = backtester_cls(config=cfg)

                def _progress(value: float) -> None:
                    self._bus.publish(_ML_BACKTEST_EVENT, {"progress": float(value)})

                asyncio.run(
                    backtester.run(
                        months=months,
                        progress_callback=_progress,
                    )
                )
                self._append_log("ml backtester completed")
            except Exception as exc:
                self._append_log(f"ml backtester failed: {exc}")
                trace = traceback.format_exc().splitlines()
                if trace:
                    self._append_log(trace[-1])
                self._bus.publish(
                    _ML_BACKTEST_EVENT,
                    {
                        "progress": 0.0,
                        "error": f"{type(exc).__name__}: {exc}",
                    },
                )
            finally:
                self._ml_busy = False

        threading.Thread(target=_job, daemon=True, name="btc-ml-backtester").start()

    def _on_train_models(self, *_args: Any) -> None:
        if self._ml_busy:
            return
        if _BTCMLTrainer is None or _BTCBacktester is None:
            self._append_log("ml trainer unavailable: missing dependencies")
            self._set_ml_status("UNAVAILABLE")
            return
        trainer_cls = _BTCMLTrainer
        backtester_cls = _BTCBacktester
        cfg = self._collect_config_from_ui()
        months = int(dpg.get_value("btc_auto_ml_months") or cfg.ml.backtester.months_history)
        self._ml_busy = True
        self._set_ml_controls_enabled(False)
        self._set_ml_status("TRAINING")

        def _job() -> None:
            try:
                trainer = trainer_cls(cfg)
                backtester = backtester_cls(config=cfg)

                def _progress(stage: str, value: float) -> None:
                    _ = stage
                    self._bus.publish(_ML_BACKTEST_EVENT, {"progress": float(value)})

                data = asyncio.run(
                    backtester.run(
                        months=months,
                        progress_callback=lambda value: self._bus.publish(_ML_BACKTEST_EVENT, {"progress": float(value) * 0.5}),
                    )
                )
                metrics = asyncio.run(
                    trainer.train_from_backtest(
                        data,
                        progress_callback=lambda stage, value: _progress(stage, 0.5 + (float(value) * 0.5)),
                    )
                )
                self._bus.publish(_ML_TRAIN_COMPLETE_EVENT, {"metrics": trainer_cls.metrics_as_dict(metrics)})
                self._append_log("ml trainer completed")
                self._ml_engine = self._build_ml_engine(cfg)
                self._signal_engine = self._make_signal_engine(self._selected_symbol)
                self._candidate_selector = self._build_candidate_selector()
            except Exception as exc:
                self._append_log(f"ml trainer failed: {exc}")
                trace = traceback.format_exc().splitlines()
                if trace:
                    self._append_log(trace[-1])
                self._bus.publish(
                    _ML_TRAIN_COMPLETE_EVENT,
                    {
                        "error": f"{type(exc).__name__}: {exc}",
                        "metrics": {},
                    },
                )
            finally:
                self._ml_busy = False

        threading.Thread(target=_job, daemon=True, name="btc-ml-trainer").start()

    def _on_ml_backtest_progress(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        progress = float(data.get("progress") or 0.0)
        if dpg.does_item_exist("btc_auto_ml_progress"):
            dpg.set_value("btc_auto_ml_progress", max(0.0, min(1.0, progress)))
        error = data.get("error")
        if error:
            self._set_ml_status(_ml_error_label(error))
            self._ml_busy = False
            self._set_ml_controls_enabled(True)
        elif progress >= 0.999:
            current_status = str(dpg.get_value("btc_auto_ml_status") or "")
            if current_status.startswith("BACKTESTING"):
                self._set_ml_status("READY")
                self._ml_busy = False
                self._set_ml_controls_enabled(True)

    def _on_ml_train_complete(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        error = data.get("error")
        if error:
            self._set_ml_status(_ml_error_label(error))
            self._ml_busy = False
            self._set_ml_controls_enabled(True)
            return
        self._set_ml_status("TRAINED")
        self._ml_busy = False
        self._set_ml_controls_enabled(True)

    def _on_ml_predict_event(self, payload: Any) -> None:
        self._latest_ml_predict = self._payload_dict(payload)
        self._sync_ui_from_state()

    def _on_ml_updated_event(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        try:
            self._ml_live_trade_count = int(data.get("trade_count") or self._ml_live_trade_count)
        except (TypeError, ValueError):
            pass
        self._sync_ui_from_state()

    def _on_data_updated(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        if not data:
            return

        raw_balance_payload = data.get("account_balance")
        if not isinstance(raw_balance_payload, dict):
            return

        # Prefer explicit effective_balance when present; fall back to account_balance.
        effective_balance = _safe_float(
            raw_balance_payload.get("effective_balance", raw_balance_payload.get("account_balance")),
            default=0.0,
        )
        if effective_balance <= 0.0:
            return
        if not dpg.does_item_exist("btc_auto_capital"):
            return

        # Keep UI capital synchronized with real Polymarket effective balance.
        dpg.set_value("btc_auto_capital", float(effective_balance))

    @staticmethod
    def _build_order_builder() -> SignedOrderBuilder | None:
        """Construct a SignedOrderBuilder from app settings.

        Returns None if required credentials are missing (e.g. in test environments),
        in which case BTCExecutor will raise at order-placement time with a clear
        message rather than silently sending an invalid payload.
        """
        try:
            pk = settings.polymarket_private_key
            if not pk:
                return None
            return SignedOrderBuilder(
                host=settings.polymarket_host,
                chain_id=settings.polymarket_chain_id,
                private_key=pk,
                api_key=settings.polymarket_api_key,
                api_secret=settings.polymarket_api_secret,
                api_passphrase=settings.polymarket_api_passphrase,
                signature_type=settings.polymarket_signature_type,
                funder_address=settings.polymarket_funder_address,
            )
        except Exception:
            return None

    def _load_config(self) -> BTCAutoConfig:
        if not self._control_config_path.exists():
            return BTCAutoConfig()
        try:
            payload = yaml.safe_load(self._control_config_path.read_text(encoding="utf-8")) or {}
        except Exception:
            return BTCAutoConfig()
        if not isinstance(payload, dict):
            return BTCAutoConfig()
        btc_raw = payload.get("btc_auto")
        if not isinstance(btc_raw, dict):
            return BTCAutoConfig()
        return BTCAutoConfig.from_mapping(btc_raw)

    def _save_config(self, config: BTCAutoConfig) -> None:
        payload: dict[str, Any] = {}
        if self._control_config_path.exists():
            try:
                loaded = yaml.safe_load(self._control_config_path.read_text(encoding="utf-8")) or {}
                if isinstance(loaded, dict):
                    payload = loaded
            except Exception:
                payload = {}
        payload["btc_auto"] = config.as_dict()
        self._control_config_path.write_text(
            yaml.safe_dump(payload, default_flow_style=False, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )

    def _collect_config_from_ui(self) -> BTCAutoConfig:
        weights = self._read_weight_values()
        profile = str(dpg.get_value("btc_auto_profile") or "momentum").strip().lower()
        fallback_symbol = str(dpg.get_value("btc_auto_fallback_symbol") or self._config.signal.symbol).strip().upper()
        if not fallback_symbol:
            fallback_symbol = str(self._config.signal.symbol)
        raw = {
            "enabled": True,
            "signal": {
                "ccxt_exchange": self._config.signal.ccxt_exchange,
                "symbol": fallback_symbol,
                "timeframe": self._config.signal.timeframe,
                "candles_lookback": self._config.signal.candles_lookback,
                "poll_interval_sec": self._config.signal.poll_interval_sec,
                "score_threshold": int(dpg.get_value("btc_auto_score_threshold") or 65),
                "preset_profile": profile,
                "weights": weights,
            },
            "entry": {
                "poly_ratio_min": float(dpg.get_value("btc_auto_ratio_min") or 52.0),
                "poly_ratio_max": float(dpg.get_value("btc_auto_ratio_max") or 75.0),
            },
            "sizing": {
                "mode": str(dpg.get_value("btc_auto_sizing_mode") or "fixed").strip().lower(),
                "fixed_amount_usdc": float(dpg.get_value("btc_auto_fixed_amount") or 10.0),
                "kelly_fraction": float(dpg.get_value("btc_auto_kelly_fraction") or 0.5),
                "max_single_bet_usdc": float(self._config.sizing.max_single_bet_usdc),
            },
            "session": {
                "tp_pct": float(dpg.get_value("btc_auto_tp_pct") or 10.0),
                "sl_pct": float(dpg.get_value("btc_auto_sl_pct") or 15.0),
            },
            "unresolved": {
                "unlock_enabled": bool(self._config.unresolved.unlock_enabled),
                "grace_sec": int(self._config.unresolved.grace_sec),
                "max_queue": int(self._config.unresolved.max_queue),
            },
            "ml": {
                "enabled": str(dpg.get_value("btc_auto_ml_enabled") or "off").strip().lower() == "on",
                "probability_threshold": float(dpg.get_value("btc_auto_ml_threshold") or 60.0) / 100.0,
                "sequence_length": int(dpg.get_value("btc_auto_ml_seq_len") or 20),
                "online_update_batch_size": int(dpg.get_value("btc_auto_ml_update_batch") or 10),
                "ensemble_weights": {
                    "xgboost": float(dpg.get_value("btc_auto_ml_w_xgb") or 50.0) / 100.0,
                    "lstm": float(dpg.get_value("btc_auto_ml_w_lstm") or 35.0) / 100.0,
                    "bayesian": float(dpg.get_value("btc_auto_ml_w_bayes") or 15.0) / 100.0,
                },
                "model_dir": self._config.ml.model_dir,
                "backtester": {
                    "months_history": int(dpg.get_value("btc_auto_ml_months") or 6),
                    "symbol": self._config.ml.backtester.symbol,
                    "timeframe": self._config.ml.backtester.timeframe,
                },
            },
        }
        return BTCAutoConfig.from_mapping(raw)

    def _read_weight_values(self) -> dict[str, float]:
        return {
            "rsi": float(dpg.get_value("btc_auto_weight_rsi") or 0.0),
            "ema_cross": float(dpg.get_value("btc_auto_weight_ema_cross") or 0.0),
            "macd": float(dpg.get_value("btc_auto_weight_macd") or 0.0),
            "volume": float(dpg.get_value("btc_auto_weight_volume") or 0.0),
            "bollinger": float(dpg.get_value("btc_auto_weight_bollinger") or 0.0),
        }

    @staticmethod
    def _position_to_dict(position: Position, *, symbol: str | None = None) -> dict[str, Any]:
        payload = {
            "market_id": position.market_id,
            "outcome": position.outcome,
            "amount_usdc": position.amount_usdc,
            "entry_price": position.entry_price,
            "closes_at": position.closes_at.isoformat(),
            "order_id": position.order_id,
            "status": position.status,
        }
        if symbol:
            payload["symbol"] = str(symbol)
        return payload

    @staticmethod
    def _position_from_state(payload: dict[str, Any]) -> Position:
        closes_at = BTCAutoPanel._parse_iso(payload.get("closes_at")) or _utc_now()
        return Position(
            market_id=str(payload.get("market_id") or ""),
            outcome=str(payload.get("outcome") or "YES").upper(),  # type: ignore[arg-type]
            amount_usdc=float(payload.get("amount_usdc") or 0.0),
            entry_price=float(payload.get("entry_price") or 0.0),
            closes_at=closes_at,
            order_id=str(payload.get("order_id") or ""),
            status=str(payload.get("status") or "MATCHED").upper(),  # type: ignore[arg-type]
        )

    @staticmethod
    def _parse_iso(value: Any) -> datetime | None:
        if value is None:
            return None
        try:
            dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt

    @staticmethod
    def _short_breakdown(breakdown: dict[str, Any]) -> str:
        keys = ("rsi", "ema_cross", "macd", "volume", "bollinger")
        chunks: list[str] = []
        for key in keys:
            if key in breakdown:
                try:
                    chunks.append(f"{key}:{float(breakdown[key]):+.3f}")
                except (TypeError, ValueError):
                    continue
        return " ".join(chunks) if chunks else "-"

    def _set_ml_status(self, value: str) -> None:
        self._set_text_value("btc_auto_ml_status", value)
        text = str(value or "").upper()
        if text.startswith("ERROR") or text.startswith("UNAVAILABLE"):
            self._set_text_color("btc_auto_ml_status", _ERROR_TEXT_COLOR)
        elif text.startswith("BACKTESTING") or text.startswith("TRAINING"):
            self._set_text_color("btc_auto_ml_status", _WARNING_TEXT_COLOR)
        elif text.startswith("READY") or text.startswith("TRAINED"):
            self._set_text_color("btc_auto_ml_status", _SUCCESS_TEXT_COLOR)
        else:
            self._set_text_color("btc_auto_ml_status", _DIM_TEXT_COLOR)

    @staticmethod
    def _profit_loss_color(value: float) -> tuple[int, int, int]:
        if value > 0:
            return _SUCCESS_TEXT_COLOR
        if value < 0:
            return _ERROR_TEXT_COLOR
        return _DIM_TEXT_COLOR

    @staticmethod
    def _direction_color(value: Any) -> tuple[int, int, int]:
        text = str(value or "").upper()
        if text in {"UP", "YES", "BUY"}:
            return _SUCCESS_TEXT_COLOR
        if text in {"DOWN", "NO", "SELL"}:
            return _ERROR_TEXT_COLOR
        return _DIM_TEXT_COLOR

    def _make_signal_engine(self, symbol: str | None = None) -> BTCSignalEngine:
        return BTCSignalEngine(
            config=self._config,
            ml_signal_engine=self._ml_engine,
            symbol_override=symbol,
        )

    def _build_candidate_selector(self) -> CandidateSelector:
        return CandidateSelector(
            config=self._config,
            signal_engine_factory=lambda symbol: self._make_signal_engine(symbol),
        )
