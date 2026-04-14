# pyright: reportAttributeAccessIssue=false, reportUnknownMemberType=false, reportUnknownArgumentType=false, reportUnknownVariableType=false, reportUnknownParameterType=false, reportUnknownLambdaType=false
from __future__ import annotations

import importlib
from typing import Any

from src.btc_auto import IndicatorKey, PRESET_WEIGHTS
from src.gui.panels.btc_auto_parts.btc_auto_constants import (
    DIM_TEXT_COLOR as _DIM_TEXT_COLOR,
    ERROR_TEXT_COLOR as _ERROR_TEXT_COLOR,
    INFO_TEXT_COLOR as _INFO_TEXT_COLOR,
    MATRIX_TEXT_COLOR as _MATRIX_TEXT_COLOR,
    ML_AUTO_FAILED_EVENT as _ML_AUTO_FAILED_EVENT,
    ML_AUTO_PROGRESS_EVENT as _ML_AUTO_PROGRESS_EVENT,
    ML_AUTO_STATE_EVENT as _ML_AUTO_STATE_EVENT,
    ML_AUTO_SUCCEEDED_EVENT as _ML_AUTO_SUCCEEDED_EVENT,
    ML_BACKTEST_EVENT as _ML_BACKTEST_EVENT,
    ML_PREDICT_EVENT as _ML_PREDICT_EVENT,
    ML_TRAIN_COMPLETE_EVENT as _ML_TRAIN_COMPLETE_EVENT,
    ML_UPDATED_EVENT as _ML_UPDATED_EVENT,
    PROFILE_ITEMS as _PROFILE_ITEMS,
    RUNTIME_EVENT as _RUNTIME_EVENT,
    SUCCESS_TEXT_COLOR as _SUCCESS_TEXT_COLOR,
    WARNING_TEXT_COLOR as _WARNING_TEXT_COLOR,
    RGBA,
)


class _DPGProxy:
    def __getattr__(self, name: str) -> Any:
        panel_module = importlib.import_module("src.gui.panels.btc_auto")
        return getattr(getattr(panel_module, "dpg"), name)


dpg = _DPGProxy()


def _panel_module() -> Any:
    return importlib.import_module("src.gui.panels.btc_auto")


class BTCAutoUIMixin:
    _subscriptions_bound: bool

    def build(self, visible: bool = True) -> None:
        self._ensure_button_themes()
        with dpg.child_window(tag=self._tag, show=visible, border=False):
            dpg.add_text("BTC AUTO TRADER", color=(255, 159, 67))
            with dpg.group(horizontal=True):
                dpg.add_text("Status:", color=(76, 201, 240))
                dpg.add_text("IDLE", tag="btc_auto_status", color=_DIM_TEXT_COLOR)

            dpg.add_separator()
            with dpg.group(horizontal=True):
                with dpg.group():
                    dpg.add_text("SESSION CONFIG", color=(255, 214, 10))
                    with dpg.group(horizontal=True):
                        dpg.add_text("Capital", color=_INFO_TEXT_COLOR)
                        dpg.add_input_float(tag="btc_auto_capital", default_value=100.0, width=120, min_value=1.0, min_clamped=True, format="%.1f")
                        dpg.add_text("TP%", color=_INFO_TEXT_COLOR)
                        dpg.add_input_float(tag="btc_auto_tp_pct", default_value=float(self._config.session.tp_pct), width=110, min_value=0.1, min_clamped=True, format="%.1f")
                        dpg.add_text("SL%", color=_INFO_TEXT_COLOR)
                        dpg.add_input_float(tag="btc_auto_sl_pct", default_value=float(self._config.session.sl_pct), width=110, min_value=0.1, min_clamped=True, format="%.1f")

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
                            format="%.1f",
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
                            format="%.1f",
                        )

                    with dpg.group(horizontal=True):
                        dpg.add_button(
                            label="Apply",
                            tag="btc_auto_btn_apply",
                            callback=self._on_apply_session_config,
                            width=100,
                        )

                dpg.add_spacer(width=24)

                with dpg.group():
                    dpg.add_text("SESSION STATUS", color=(255, 214, 10))
                    dpg.add_text("PnL: $0.00 (0.00%)", tag="btc_auto_pnl", color=_DIM_TEXT_COLOR)
                    dpg.add_text("Trades: 0W / 0L", tag="btc_auto_trades", color=_DIM_TEXT_COLOR)
                    with dpg.group(horizontal=True):
                        dpg.add_text("TP target:", tag="btc_auto_targets_tp_label", color=_SUCCESS_TEXT_COLOR)
                        dpg.add_text("-", tag="btc_auto_targets_tp_value", color=_SUCCESS_TEXT_COLOR)
                        dpg.add_text("|", tag="btc_auto_targets_sep", color=_DIM_TEXT_COLOR)
                        dpg.add_text("SL floor:", tag="btc_auto_targets_sl_label", color=(255, 96, 96))
                        dpg.add_text("-", tag="btc_auto_targets_sl_value", color=(255, 96, 96))
                    # Backward-compatible snapshot tag used by tests/tooling.
                    dpg.add_text(
                        "TP target: - | SL floor: -",
                        tag="btc_auto_targets",
                        color=_WARNING_TEXT_COLOR,
                        show=False,
                    )
                    dpg.add_progress_bar(default_value=0.0, width=420, tag="btc_auto_progress")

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
                        format="%.1f",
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
                        format="%.1f",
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
                        format="%.1f",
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
                        ("", 0.45),
                        ("Market", 1.95),
                        ("Outcome", 0.8),
                        ("Qty", 0.6),
                        ("Avg Entry", 0.7),
                        ("Cost (USDC)", 0.8),
                        ("Current (USDC)", 0.8),
                        ("Quote Age (s)", 0.7),
                        ("Countdown", 0.75),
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
                dpg.add_text("Side min %", color=_INFO_TEXT_COLOR)
                dpg.add_input_float(tag="btc_auto_ratio_min", default_value=float(self._config.entry.poly_ratio_min), width=105, format="%.1f")
                dpg.add_text("Side max %", color=_INFO_TEXT_COLOR)
                dpg.add_input_float(tag="btc_auto_ratio_max", default_value=float(self._config.entry.poly_ratio_max), width=105, format="%.1f")
                dpg.add_button(
                    label="Apply",
                    tag="btc_auto_signal_apply_btn",
                    callback=self._on_apply_session_config,
                    width=90,
                )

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
                    format="%.1f",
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
                dpg.add_button(
                    label="Apply",
                    tag="btc_auto_ml_filter_apply_btn",
                    callback=self._on_apply_session_config,
                    width=90,
                )

            with dpg.group(horizontal=True):
                dpg.add_checkbox(
                    label="Auto Train & Backtest",
                    tag="btc_auto_ml_auto_enabled",
                    default_value=bool(self._config.ml.auto_pipeline.enabled),
                    callback=self._on_auto_ml_enabled_changed,
                )
                dpg.add_text("Interval (hours)", color=_INFO_TEXT_COLOR)
                dpg.add_input_float(
                    tag="btc_auto_ml_auto_interval_hours",
                    default_value=float(self._config.ml.auto_pipeline.interval_hours),
                    width=90,
                    min_value=0.25,
                    max_value=24.0,
                    min_clamped=True,
                    max_clamped=True,
                    step=0.0,
                    format="%.1f",
                    callback=self._on_auto_ml_interval_changed,
                )
                dpg.add_button(
                    label="-",
                    tag="btc_auto_ml_auto_interval_dec",
                    width=26,
                    callback=self._on_auto_ml_interval_decrement,
                )
                dpg.add_button(
                    label="+",
                    tag="btc_auto_ml_auto_interval_inc",
                    width=26,
                    callback=self._on_auto_ml_interval_increment,
                )
                dpg.add_text("Next run:", color=_INFO_TEXT_COLOR)
                dpg.add_text("-", tag="btc_auto_ml_auto_next_run", color=_DIM_TEXT_COLOR)

            with dpg.group(horizontal=True):
                dpg.add_text("Auto status:", color=_INFO_TEXT_COLOR)
                dpg.add_text("DISABLED", tag="btc_auto_ml_auto_status", color=_DIM_TEXT_COLOR)
                dpg.add_spacer(width=8)
                dpg.add_text("Entry lock:", color=_INFO_TEXT_COLOR)
                dpg.add_text("OFF", tag="btc_auto_ml_auto_lock_state", color=_DIM_TEXT_COLOR)
                dpg.add_spacer(width=8)
                dpg.add_text("Last auto run:", color=_INFO_TEXT_COLOR)
                dpg.add_text("-", tag="btc_auto_ml_auto_last_run", color=_DIM_TEXT_COLOR)

            with dpg.group(horizontal=True):
                dpg.add_text("XGB %", color=_INFO_TEXT_COLOR)
                dpg.add_input_float(tag="btc_auto_ml_w_xgb", default_value=float(self._config.ml.ensemble_weights.xgboost * 100.0), width=105, format="%.1f")
                dpg.add_text("LSTM %", color=_INFO_TEXT_COLOR)
                dpg.add_input_float(tag="btc_auto_ml_w_lstm", default_value=float(self._config.ml.ensemble_weights.lstm * 100.0), width=105, format="%.1f")
                dpg.add_text("Bayes %", color=_INFO_TEXT_COLOR)
                dpg.add_input_float(tag="btc_auto_ml_w_bayes", default_value=float(self._config.ml.ensemble_weights.bayesian * 100.0), width=105, format="%.1f")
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
            dpg.add_text("VISION FILTER (GEMINI)", color=(255, 214, 10))
            with dpg.group(horizontal=True):
                dpg.add_text("Enabled", color=_INFO_TEXT_COLOR)
                dpg.add_combo(
                    items=["off", "on"],
                    default_value="on" if self._config.vision_filter.enabled else "off",
                    tag="btc_auto_vision_enabled",
                    width=90,
                )
                dpg.add_text("Confidence %", color=_INFO_TEXT_COLOR)
                dpg.add_input_float(
                    tag="btc_auto_vision_threshold",
                    default_value=float(self._config.vision_filter.confidence_threshold * 100.0),
                    width=120,
                    min_value=0.0,
                    max_value=100.0,
                    min_clamped=True,
                    max_clamped=True,
                    format="%.1f",
                )
                dpg.add_text("Timeout (ms)", color=_INFO_TEXT_COLOR)
                dpg.add_input_int(
                    tag="btc_auto_vision_timeout_ms",
                    default_value=int(self._config.vision_filter.timeout_ms),
                    width=120,
                    min_value=1000,
                    max_value=60000,
                    min_clamped=True,
                    max_clamped=True,
                )
                dpg.add_button(
                    label="Apply",
                    tag="btc_auto_vision_apply_btn",
                    callback=self._on_apply_session_config,
                    width=90,
                )

            dpg.add_separator()
            dpg.add_text("CURRENT SIGNAL", color=(255, 214, 10))
            dpg.add_text("Direction: -", tag="btc_auto_signal_direction", color=_DIM_TEXT_COLOR)
            dpg.add_text("Score: -", tag="btc_auto_signal_score", color=_DIM_TEXT_COLOR)
            dpg.add_text("Breakdown: -", tag="btc_auto_signal_breakdown", color=_INFO_TEXT_COLOR)
            dpg.add_text("Polymarket side ratio: -", tag="btc_auto_signal_ratio", color=_DIM_TEXT_COLOR)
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
            dpg.add_child_window(tag="btc_auto_logs_panel", width=-1, height=280, border=True)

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
            self._bus.subscribe(_ML_AUTO_STATE_EVENT, self._on_auto_ml_state_event)
            self._bus.subscribe(_ML_AUTO_PROGRESS_EVENT, self._on_auto_ml_progress_event)
            self._bus.subscribe(_ML_AUTO_FAILED_EVENT, self._on_auto_ml_failed_event)
            self._bus.subscribe(_ML_AUTO_SUCCEEDED_EVENT, self._on_auto_ml_succeeded_event)
            self._bus.subscribe("DATA_UPDATED", self._on_data_updated)
            self._subscriptions_bound = True

        self._btca_tp_bind_subscriptions()
        self._btca_tp_sync_controls()
        self._btca_tp_render_engine_status()
        self._btca_tp_apply_mode_state()
        self._btca_tp_set_locked(self._tp_locked)
        self._btca_tp_render_positions()
        self._btca_tp_render_logs()
        self._sync_auto_ml_controls()
        self._render_auto_ml_status()

        self._sync_ui_from_state()
        self._refresh_start_stop_buttons()

    def show(self) -> None:
        parent_show = getattr(super(), "show", None)
        if callable(parent_show):
            parent_show()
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

        panel_module = _panel_module()
        _dpg_int = getattr(panel_module, "_dpg_int")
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
            ("btc_auto_btn_apply", "tp_btn_theme_cyan"),
            ("btc_auto_signal_apply_btn", "tp_btn_theme_cyan"),
            ("btc_auto_ml_filter_apply_btn", "tp_btn_theme_cyan"),
            ("btc_auto_vision_apply_btn", "tp_btn_theme_cyan"),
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

    def _on_auto_ml_enabled_changed(self, _sender: Any, _app_data: Any) -> None:
        self._persist_auto_ml_settings_from_ui()
        self._auto_ml_orchestrator.on_auto_settings_changed()
        self._render_auto_ml_status()

    def _on_auto_ml_interval_changed(self, _sender: Any, _app_data: Any) -> None:
        self._persist_auto_ml_settings_from_ui()
        self._auto_ml_orchestrator.on_auto_settings_changed()
        self._render_auto_ml_status()

    def _on_auto_ml_interval_decrement(self, _sender: Any, _app_data: Any) -> None:
        self._step_auto_ml_interval(-0.5)

    def _on_auto_ml_interval_increment(self, _sender: Any, _app_data: Any) -> None:
        self._step_auto_ml_interval(0.5)

    def _step_auto_ml_interval(self, delta_hours: float) -> None:
        tag = "btc_auto_ml_auto_interval_hours"
        if not dpg.does_item_exist(tag):
            return
        try:
            current = float(dpg.get_value(tag) or self._config.ml.auto_pipeline.interval_hours)
        except (TypeError, ValueError):
            current = float(self._config.ml.auto_pipeline.interval_hours)

        stepped = current + float(delta_hours)
        stepped = round(stepped * 2.0) / 2.0
        stepped = max(0.25, min(stepped, 24.0))
        dpg.set_value(tag, float(stepped))
        self._on_auto_ml_interval_changed(None, None)

    def _persist_auto_ml_settings_from_ui(self) -> None:
        if dpg.does_item_exist("btc_auto_ml_auto_enabled"):
            self._config.ml.auto_pipeline.enabled = bool(dpg.get_value("btc_auto_ml_auto_enabled"))
        if dpg.does_item_exist("btc_auto_ml_auto_interval_hours"):
            try:
                interval = float(dpg.get_value("btc_auto_ml_auto_interval_hours") or 1.0)
            except (TypeError, ValueError):
                interval = 1.0
            self._config.ml.auto_pipeline.interval_hours = max(0.25, min(interval, 24.0))
            dpg.set_value("btc_auto_ml_auto_interval_hours", float(self._config.ml.auto_pipeline.interval_hours))
        self._save_config(self._config)

    def _sync_auto_ml_controls(self) -> None:
        if dpg.does_item_exist("btc_auto_ml_auto_enabled"):
            dpg.set_value("btc_auto_ml_auto_enabled", bool(self._config.ml.auto_pipeline.enabled))
        if dpg.does_item_exist("btc_auto_ml_auto_interval_hours"):
            dpg.set_value("btc_auto_ml_auto_interval_hours", float(self._config.ml.auto_pipeline.interval_hours))

    def _render_auto_ml_status(self) -> None:
        state = self._auto_ml_state
        status = str(state.last_run_status or "DISABLED").upper()
        lock_on = bool(state.trading_locked)

        self._set_text_value("btc_auto_ml_auto_status", status)
        self._set_text_color("btc_auto_ml_auto_status", self._status_color(status))
        self._set_text_value("btc_auto_ml_auto_lock_state", "ON" if lock_on else "OFF")
        self._set_text_color(
            "btc_auto_ml_auto_lock_state",
            _WARNING_TEXT_COLOR if lock_on else _DIM_TEXT_COLOR,
        )

        if state.next_run_at is not None:
            self._set_text_value("btc_auto_ml_auto_next_run", self._format_timestamp(state.next_run_at))
            self._set_text_color("btc_auto_ml_auto_next_run", _INFO_TEXT_COLOR)
        else:
            self._set_text_value("btc_auto_ml_auto_next_run", "-")
            self._set_text_color("btc_auto_ml_auto_next_run", _DIM_TEXT_COLOR)

        if state.last_run_finished_at is not None:
            self._set_text_value("btc_auto_ml_auto_last_run", self._format_timestamp(state.last_run_finished_at))
            self._set_text_color("btc_auto_ml_auto_last_run", _INFO_TEXT_COLOR)
        else:
            self._set_text_value("btc_auto_ml_auto_last_run", "-")
            self._set_text_color("btc_auto_ml_auto_last_run", _DIM_TEXT_COLOR)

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
        capital_base = float(getattr(state, "capital_initial", 0.0) or 0.0)
        tp_pct = float(getattr(state, "tp_target_pct", 0.0) or 0.0)
        sl_pct = float(getattr(state, "sl_floor_pct", 0.0) or 0.0)

        if capital_base <= 0.0 and dpg.does_item_exist("btc_auto_capital"):
            try:
                capital_base = float(dpg.get_value("btc_auto_capital") or 0.0)
            except (TypeError, ValueError):
                capital_base = 0.0
        if tp_pct <= 0.0 and dpg.does_item_exist("btc_auto_tp_pct"):
            try:
                tp_pct = float(dpg.get_value("btc_auto_tp_pct") or 0.0)
            except (TypeError, ValueError):
                tp_pct = 0.0
        if sl_pct <= 0.0 and dpg.does_item_exist("btc_auto_sl_pct"):
            try:
                sl_pct = float(dpg.get_value("btc_auto_sl_pct") or 0.0)
            except (TypeError, ValueError):
                sl_pct = 0.0

        tp_value = float(getattr(state, "tp_target_value", 0.0) or 0.0)
        if tp_value <= 0.0 and capital_base > 0.0 and tp_pct > 0.0:
            tp_value = capital_base * (1.0 + (tp_pct / 100.0))

        sl_value = float(getattr(state, "sl_floor_value", 0.0) or 0.0)
        if sl_value == 0.0 and capital_base > 0.0 and sl_pct > 0.0:
            sl_value = capital_base * (1.0 - (sl_pct / 100.0))

        tp_text = f"${tp_value:.2f}"
        sl_text = f"${sl_value:.2f}"
        self._set_text_value("btc_auto_targets", f"TP target: {tp_text} | SL floor: {sl_text}")
        self._set_text_value("btc_auto_targets_tp_label", "TP target:")
        self._set_text_value("btc_auto_targets_tp_value", tp_text)
        self._set_text_value("btc_auto_targets_sep", "|")
        self._set_text_value("btc_auto_targets_sl_label", "SL floor:")
        self._set_text_value("btc_auto_targets_sl_value", sl_text)
        self._set_text_color("btc_auto_targets_tp_label", _SUCCESS_TEXT_COLOR)
        self._set_text_color("btc_auto_targets_tp_value", _SUCCESS_TEXT_COLOR)
        self._set_text_color("btc_auto_targets_sep", _DIM_TEXT_COLOR)
        self._set_text_color("btc_auto_targets_sl_label", (255, 96, 96))
        self._set_text_color("btc_auto_targets_sl_value", (255, 96, 96))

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
            self._set_text_value("btc_auto_signal_ratio", "Polymarket side ratio: -")
            self._set_text_color("btc_auto_signal_ratio", _DIM_TEXT_COLOR)
        else:
            outcome_suffix = f" ({self._latest_ratio_outcome})" if self._latest_ratio_outcome else ""
            self._set_text_value("btc_auto_signal_ratio", f"Polymarket side ratio{outcome_suffix}: {self._latest_ratio:.2f}%")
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
            amount_usdc = float(active.get("amount_usdc") or 0.0)
            entry_price = float(active.get("entry_price") or 0.0)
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
        self._render_runtime_logs()

    def _render_runtime_logs(self) -> None:
        if not dpg.does_item_exist("btc_auto_logs_panel"):
            return

        dpg.delete_item("btc_auto_logs_panel", children_only=True)
        runtime_lines = [str(line) for line, _color in self._logs]

        for line, color in reversed(self._logs):
            dpg.add_text(str(line), color=color, parent="btc_auto_logs_panel")

        # Newest logs are rendered first, so keep the viewport pinned to top.
        dpg.set_y_scroll("btc_auto_logs_panel", 0.0)

        # Backward-compatible string snapshot used by legacy tests and tooling.
        self._set_text_value("btc_auto_logs", "\n".join(reversed(runtime_lines)))

    def _refresh_start_stop_buttons(self) -> None:
        status = self._session_manager.get_state().status
        running = status == "RUNNING"
        if dpg.does_item_exist("btc_auto_btn_start"):
            dpg.configure_item("btc_auto_btn_start", enabled=not running)
        if dpg.does_item_exist("btc_auto_btn_stop"):
            dpg.configure_item("btc_auto_btn_stop", enabled=running)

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
