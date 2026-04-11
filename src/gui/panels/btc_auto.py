from __future__ import annotations

import asyncio
import threading
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import dearpygui.dearpygui as dpg
import yaml

from src.btc_auto import BTCAutoConfig, IndicatorKey, PRESET_WEIGHTS
from src.btc_auto.executor import BTCExecutor, Position
from src.btc_auto.market_finder import BTCMarketFinder
from src.btc_auto.session_manager import BTCSessionManager
from src.btc_auto.signal_engine import BTCSignalEngine
from src.config import settings
from src.execution.order_builder import SignedOrderBuilder
from src.gui.event_bus import AppEventBus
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


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


class BTCAutoPanel(BasePanel):
    def __init__(
        self,
        bus: AppEventBus,
        *,
        control_config_path: Path | None = None,
        clob_client: Any | None = None,
    ) -> None:
        super().__init__(bus, tag="panel_btc_auto")
        self._control_config_path = control_config_path or Path("control_config.yaml")
        self._config = self._load_config()
        self._logs: deque[str] = deque(maxlen=_LOG_LIMIT)
        self._latest_signal: dict[str, Any] = {}
        self._latest_ml_predict: dict[str, Any] = {}
        self._latest_ratio: float | None = None
        self._ml_live_trade_count = 0
        self._ml_busy = False
        self._worker_thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._subscriptions_bound = False

        self._session_manager = BTCSessionManager(table_prefix=settings.dynamodb_table_prefix)
        self._ml_engine = self._build_ml_engine(self._config)
        self._signal_engine = BTCSignalEngine(config=self._config, ml_signal_engine=self._ml_engine)
        self._market_finder = BTCMarketFinder()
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
        with dpg.child_window(tag=self._tag, show=visible, border=False):
            dpg.add_text("BTC AUTO TRADER", color=(255, 159, 67))
            with dpg.group(horizontal=True):
                dpg.add_text("Status:", color=(76, 201, 240))
                dpg.add_text("IDLE", tag="btc_auto_status")

            dpg.add_separator()
            dpg.add_text("SESSION CONFIG", color=(255, 214, 10))
            with dpg.group(horizontal=True):
                dpg.add_text("Capital")
                dpg.add_input_float(tag="btc_auto_capital", default_value=100.0, width=120, min_value=1.0, min_clamped=True)
                dpg.add_text("TP%")
                dpg.add_input_float(tag="btc_auto_tp_pct", default_value=float(self._config.session.tp_pct), width=90, min_value=0.1, min_clamped=True)
                dpg.add_text("SL%")
                dpg.add_input_float(tag="btc_auto_sl_pct", default_value=float(self._config.session.sl_pct), width=90, min_value=0.1, min_clamped=True)

            with dpg.group(horizontal=True):
                dpg.add_text("Sizing")
                dpg.add_combo(
                    items=["fixed", "kelly"],
                    default_value=self._config.sizing.mode,
                    tag="btc_auto_sizing_mode",
                    width=140,
                )
                dpg.add_text("Fixed USDC")
                dpg.add_input_float(
                    tag="btc_auto_fixed_amount",
                    default_value=float(self._config.sizing.fixed_amount_usdc),
                    width=120,
                    min_value=1.0,
                    min_clamped=True,
                )
                dpg.add_text("Kelly Fraction")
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
            dpg.add_text("SIGNAL CONFIG", color=(255, 214, 10))
            with dpg.group(horizontal=True):
                dpg.add_text("Profile")
                dpg.add_combo(
                    items=_PROFILE_ITEMS,
                    default_value=self._config.signal.preset_profile,
                    tag="btc_auto_profile",
                    callback=self._on_profile_changed,
                    width=140,
                )
                dpg.add_text("Score >= ")
                dpg.add_input_int(tag="btc_auto_score_threshold", default_value=int(self._config.signal.score_threshold), width=100, min_value=1, max_value=99, min_clamped=True, max_clamped=True)
                dpg.add_text("YES min %")
                dpg.add_input_float(tag="btc_auto_ratio_min", default_value=float(self._config.entry.poly_ratio_min), width=90)
                dpg.add_text("YES max %")
                dpg.add_input_float(tag="btc_auto_ratio_max", default_value=float(self._config.entry.poly_ratio_max), width=90)

            dpg.add_text("Indicator Weights", color=(181, 228, 140))
            self._add_weight_slider("rsi", "RSI")
            self._add_weight_slider("ema_cross", "EMA")
            self._add_weight_slider("macd", "MACD")
            self._add_weight_slider("volume", "Volume")
            self._add_weight_slider("bollinger", "Bollinger")

            dpg.add_separator()
            dpg.add_text("ML SIGNAL FILTER", color=(255, 214, 10))
            with dpg.group(horizontal=True):
                dpg.add_text("Enabled")
                dpg.add_combo(
                    items=["off", "on"],
                    default_value="on" if self._config.ml.enabled else "off",
                    tag="btc_auto_ml_enabled",
                    width=90,
                )
                dpg.add_text("ML Threshold %")
                dpg.add_input_float(
                    tag="btc_auto_ml_threshold",
                    default_value=float(self._config.ml.probability_threshold * 100.0),
                    width=120,
                    min_value=0.0,
                    max_value=100.0,
                    min_clamped=True,
                    max_clamped=True,
                )
                dpg.add_text("Seq")
                dpg.add_input_int(
                    tag="btc_auto_ml_seq_len",
                    default_value=int(self._config.ml.sequence_length),
                    width=90,
                    min_value=5,
                    max_value=120,
                    min_clamped=True,
                    max_clamped=True,
                )
                dpg.add_text("Update batch")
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
                dpg.add_text("XGB %")
                dpg.add_input_float(tag="btc_auto_ml_w_xgb", default_value=float(self._config.ml.ensemble_weights.xgboost * 100.0), width=90)
                dpg.add_text("LSTM %")
                dpg.add_input_float(tag="btc_auto_ml_w_lstm", default_value=float(self._config.ml.ensemble_weights.lstm * 100.0), width=90)
                dpg.add_text("Bayes %")
                dpg.add_input_float(tag="btc_auto_ml_w_bayes", default_value=float(self._config.ml.ensemble_weights.bayesian * 100.0), width=90)
                dpg.add_text("Backtest months")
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
                dpg.add_text("Status:")
                dpg.add_text("IDLE", tag="btc_auto_ml_status")
                dpg.add_text("Live trades:")
                dpg.add_text("0", tag="btc_auto_ml_live_trades")
            dpg.add_progress_bar(default_value=0.0, width=-1, tag="btc_auto_ml_progress")
            dpg.add_text("ML SIGNAL: -", tag="btc_auto_ml_signal")

            dpg.add_separator()
            dpg.add_text("SESSION STATUS", color=(255, 214, 10))
            dpg.add_text("PnL: $0.00 (0.00%)", tag="btc_auto_pnl")
            dpg.add_text("Trades: 0W / 0L", tag="btc_auto_trades")
            dpg.add_text("TP target: - | SL floor: -", tag="btc_auto_targets")
            dpg.add_progress_bar(default_value=0.0, width=-1, tag="btc_auto_progress")

            dpg.add_separator()
            dpg.add_text("CURRENT SIGNAL", color=(255, 214, 10))
            dpg.add_text("Direction: -", tag="btc_auto_signal_direction")
            dpg.add_text("Score: -", tag="btc_auto_signal_score")
            dpg.add_text("Breakdown: -", tag="btc_auto_signal_breakdown")
            dpg.add_text("Polymarket YES ratio: -", tag="btc_auto_signal_ratio")

            dpg.add_separator()
            dpg.add_text("ACTIVE POSITION", color=(255, 214, 10))
            dpg.add_text("Market: -", tag="btc_auto_position_market")
            dpg.add_text("Side: -", tag="btc_auto_position_side")
            dpg.add_text("Amount: -", tag="btc_auto_position_amount")
            dpg.add_text("Entry: - | Expires: - | Status: -", tag="btc_auto_position_meta")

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

        if not self._subscriptions_bound:
            self._bus.subscribe(_RUNTIME_EVENT, self._on_runtime_event)
            self._bus.subscribe(_ML_BACKTEST_EVENT, self._on_ml_backtest_progress)
            self._bus.subscribe(_ML_TRAIN_COMPLETE_EVENT, self._on_ml_train_complete)
            self._bus.subscribe(_ML_PREDICT_EVENT, self._on_ml_predict_event)
            self._bus.subscribe(_ML_UPDATED_EVENT, self._on_ml_updated_event)
            self._subscriptions_bound = True
        self._sync_ui_from_state()
        self._refresh_start_stop_buttons()

    def show(self) -> None:
        super().show()
        self._sync_ui_from_state()
        self._refresh_start_stop_buttons()

    def _add_weight_slider(self, key: IndicatorKey, label: str) -> None:
        value_pct = int(round(float(self._config.signal.weights.get(key, 0.0)) * 100.0))
        dpg.add_slider_int(
            label=label,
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
        self._ml_engine = self._build_ml_engine(self._config)
        self._signal_engine = BTCSignalEngine(config=self._config, ml_signal_engine=self._ml_engine)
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

        if state.active_position:
            closes_at = self._parse_iso(state.active_position.get("closes_at"))
            if closes_at and _utc_now() >= closes_at:
                position = self._position_from_state(state.active_position)
                # Fix 4: get_position_result returns None when the market has
                # not yet resolved (resolution can lag closes_at by minutes).
                # In that case, skip this cycle and retry on the next poll.
                pnl = await self._executor.get_position_result(position)
                if pnl is None:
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

        signal = await self._signal_engine.get_signal()
        self._emit_runtime(
            {
                "type": "SIGNAL",
                "direction": signal.direction,
                "score": signal.score,
                "breakdown": signal.breakdown,
            }
        )
        if signal.direction == "NEUTRAL":
            skip_reason = "neutral signal"
            breakdown = signal.breakdown if isinstance(signal.breakdown, dict) else {}
            if float(breakdown.get("ml_gate_blocked") or 0.0) >= 1.0:
                skip_reason = "ml gate blocked"
            elif isinstance(signal.score, (int, float)):
                threshold = int(self._config.signal.score_threshold)
                down_threshold = 100 - threshold
                if int(signal.score) < threshold and int(signal.score) > down_threshold:
                    skip_reason = f"indicator score in neutral band ({int(signal.score)})"
            self._emit_runtime({"type": "SKIP", "message": skip_reason})
            return

        market = await self._market_finder.find_active_market()
        if market is None:
            self._emit_runtime({"type": "SKIP", "message": "no valid market"})
            return

        ratio = float(market.yes_ratio_pct)
        self._emit_runtime({"type": "RATIO", "yes_ratio_pct": ratio})
        if ratio < float(self._config.entry.poly_ratio_min) or ratio > float(self._config.entry.poly_ratio_max):
            self._emit_runtime({"type": "SKIP", "message": f"ratio gate rejected ({ratio:.2f}%)"})
            return

        position = await self._executor.place_order(
            market=market,
            signal=signal,
            sizing_mode=str(self._config.sizing.mode),
            session=state,
        )
        position_dict = self._position_to_dict(position)
        self._session_manager.set_active_position(position_dict)
        self._emit_runtime(
            {
                "type": "ENTRY",
                "position": position_dict,
                "market_id": market.market_id,
                "yes_ratio_pct": ratio,
            }
        )

    def _emit_runtime(self, payload: dict[str, Any]) -> None:
        self._bus.publish(_RUNTIME_EVENT, payload)

    def _on_runtime_event(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        event_type = str(data.get("type") or "").upper()
        if event_type == "ERROR":
            self._append_log(str(data.get("message") or "runtime error"))
        elif event_type == "SKIP":
            self._append_log(f"skip: {data.get('message')}")
        elif event_type == "SIGNAL":
            self._latest_signal = {
                "direction": data.get("direction"),
                "score": data.get("score"),
                "breakdown": data.get("breakdown") or {},
            }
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
            self._append_log(f"entry placed: {data.get('market_id')}")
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
        self._set_text_value("btc_auto_trades", f"Trades: {state.trades_won}W / {state.trades_lost}L")
        tp_value = state.capital_initial * (1.0 + state.tp_target_pct / 100.0) if state.capital_initial else 0.0
        sl_value = state.capital_initial * (1.0 - state.sl_floor_pct / 100.0) if state.capital_initial else 0.0
        self._set_text_value("btc_auto_targets", f"TP target: ${tp_value:.2f} | SL floor: ${sl_value:.2f}")

        progress = 0.0
        if state.tp_target_pct > 0:
            progress = max(0.0, min(1.0, state.pnl_pct / state.tp_target_pct))
        if dpg.does_item_exist("btc_auto_progress"):
            dpg.set_value("btc_auto_progress", float(progress))

        direction = str(self._latest_signal.get("direction") or "-")
        score = self._latest_signal.get("score")
        breakdown = self._latest_signal.get("breakdown") or {}
        self._set_text_value("btc_auto_signal_direction", f"Direction: {direction}")
        self._set_text_value("btc_auto_signal_score", f"Score: {score if score is not None else '-'}")
        self._set_text_value("btc_auto_signal_breakdown", f"Breakdown: {self._short_breakdown(breakdown)}")
        if self._latest_ratio is None:
            self._set_text_value("btc_auto_signal_ratio", "Polymarket YES ratio: -")
        else:
            self._set_text_value("btc_auto_signal_ratio", f"Polymarket YES ratio: {self._latest_ratio:.2f}%")

        active = state.active_position or {}
        if active:
            amount_usdc = _safe_float(active.get("amount_usdc"), 0.0)
            entry_price = _safe_float(active.get("entry_price"), 0.0)
            self._set_text_value("btc_auto_position_market", f"Market: {active.get('market_id')}")
            self._set_text_value("btc_auto_position_side", f"Side: {active.get('outcome')}")
            self._set_text_value("btc_auto_position_amount", f"Amount: ${amount_usdc:.2f}")
            self._set_text_value(
                "btc_auto_position_meta",
                f"Entry: {entry_price:.4f} | Expires: {self._format_timestamp(active.get('closes_at'))} | Status: {active.get('status', '-')}",
            )
        else:
            self._set_text_value("btc_auto_position_market", "Market: -")
            self._set_text_value("btc_auto_position_side", "Side: -")
            self._set_text_value("btc_auto_position_amount", "Amount: -")
            self._set_text_value("btc_auto_position_meta", "Entry: - | Expires: - | Status: -")

        ml_prob = self._latest_ml_predict.get("probability")
        if ml_prob is None:
            self._set_text_value("btc_auto_ml_signal", "ML SIGNAL: -")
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
        self._set_text_value("btc_auto_ml_live_trades", str(int(self._ml_live_trade_count)))

        self._set_text_value("btc_auto_logs", "\n".join(self._logs))

    def _refresh_start_stop_buttons(self) -> None:
        status = self._session_manager.get_state().status
        running = status == "RUNNING"
        if dpg.does_item_exist("btc_auto_btn_start"):
            dpg.configure_item("btc_auto_btn_start", enabled=not running)
        if dpg.does_item_exist("btc_auto_btn_stop"):
            dpg.configure_item("btc_auto_btn_stop", enabled=running)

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
            self._set_text_value("btc_auto_ml_status", "UNAVAILABLE")
            return
        self._ml_busy = True
        self._set_ml_controls_enabled(False)
        self._set_text_value("btc_auto_ml_status", "BACKTESTING")

        def _job() -> None:
            try:
                backtester = _BTCBacktester(config=self._collect_config_from_ui())

                def _progress(value: float) -> None:
                    self._bus.publish(_ML_BACKTEST_EVENT, {"progress": float(value)})

                asyncio.run(
                    backtester.run(
                        months=int(dpg.get_value("btc_auto_ml_months") or 6),
                        progress_callback=_progress,
                    )
                )
                self._append_log("ml backtester completed")
            except Exception as exc:
                self._append_log(f"ml backtester failed: {exc}")
                self._bus.publish(_ML_BACKTEST_EVENT, {"progress": 0.0, "error": str(exc)})
            finally:
                self._ml_busy = False
                self._set_ml_controls_enabled(True)

        threading.Thread(target=_job, daemon=True, name="btc-ml-backtester").start()

    def _on_train_models(self, *_args: Any) -> None:
        if self._ml_busy:
            return
        if _BTCMLTrainer is None or _BTCBacktester is None:
            self._append_log("ml trainer unavailable: missing dependencies")
            self._set_text_value("btc_auto_ml_status", "UNAVAILABLE")
            return
        self._ml_busy = True
        self._set_ml_controls_enabled(False)
        self._set_text_value("btc_auto_ml_status", "TRAINING")

        def _job() -> None:
            try:
                cfg = self._collect_config_from_ui()
                trainer = _BTCMLTrainer(cfg)
                backtester = _BTCBacktester(config=cfg)

                def _progress(stage: str, value: float) -> None:
                    _ = stage
                    self._bus.publish(_ML_BACKTEST_EVENT, {"progress": float(value)})

                data = asyncio.run(
                    backtester.run(
                        months=int(dpg.get_value("btc_auto_ml_months") or cfg.ml.backtester.months_history),
                        progress_callback=lambda value: self._bus.publish(_ML_BACKTEST_EVENT, {"progress": float(value) * 0.5}),
                    )
                )
                metrics = asyncio.run(
                    trainer.train_from_backtest(
                        data,
                        progress_callback=lambda stage, value: _progress(stage, 0.5 + (float(value) * 0.5)),
                    )
                )
                self._bus.publish(_ML_TRAIN_COMPLETE_EVENT, {"metrics": _BTCMLTrainer.metrics_as_dict(metrics)})
                self._append_log("ml trainer completed")
                self._ml_engine = self._build_ml_engine(cfg)
                self._signal_engine = BTCSignalEngine(config=cfg, ml_signal_engine=self._ml_engine)
            except Exception as exc:
                self._append_log(f"ml trainer failed: {exc}")
                self._bus.publish(_ML_TRAIN_COMPLETE_EVENT, {"error": str(exc), "metrics": {}})
            finally:
                self._ml_busy = False
                self._set_ml_controls_enabled(True)

        threading.Thread(target=_job, daemon=True, name="btc-ml-trainer").start()

    def _on_ml_backtest_progress(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        progress = float(data.get("progress") or 0.0)
        if dpg.does_item_exist("btc_auto_ml_progress"):
            dpg.set_value("btc_auto_ml_progress", max(0.0, min(1.0, progress)))
        error = data.get("error")
        if error:
            self._set_text_value("btc_auto_ml_status", "ERROR")
        elif progress >= 0.999:
            self._set_text_value("btc_auto_ml_status", "READY")

    def _on_ml_train_complete(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        error = data.get("error")
        if error:
            self._set_text_value("btc_auto_ml_status", "ERROR")
            return
        self._set_text_value("btc_auto_ml_status", "TRAINED")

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
        raw = {
            "enabled": True,
            "signal": {
                "ccxt_exchange": self._config.signal.ccxt_exchange,
                "symbol": self._config.signal.symbol,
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
    def _position_to_dict(position: Position) -> dict[str, Any]:
        return {
            "market_id": position.market_id,
            "outcome": position.outcome,
            "amount_usdc": position.amount_usdc,
            "entry_price": position.entry_price,
            "closes_at": position.closes_at.isoformat(),
            "order_id": position.order_id,
            "status": position.status,
        }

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
