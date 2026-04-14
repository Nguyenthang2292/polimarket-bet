# pyright: reportAttributeAccessIssue=false, reportUnknownMemberType=false, reportUnknownArgumentType=false, reportUnknownVariableType=false, reportUnknownParameterType=false, reportUnknownLambdaType=false
from __future__ import annotations

import asyncio
import importlib
import threading
import traceback
from typing import Any, Callable, cast

from src.btc_auto.ml.auto_orchestrator import AutoMLPipelineError, AutoMLRuntimeState, AutoMLStatus
from src.gui.panels.btc_auto_parts.btc_auto_constants import (
    ML_BACKTEST_EVENT as _ML_BACKTEST_EVENT,
    ML_TRAIN_COMPLETE_EVENT as _ML_TRAIN_COMPLETE_EVENT,
    ml_error_label as _ml_error_label,
    safe_float as _safe_float,
)


class _DPGProxy:
    def __getattr__(self, name: str) -> Any:
        panel_module = importlib.import_module("src.gui.panels.btc_auto")
        return getattr(getattr(panel_module, "dpg"), name)


dpg = _DPGProxy()


def _panel_module() -> Any:
    return importlib.import_module("src.gui.panels.btc_auto")


class BTCAutoMLMixin:
    _entry_locked_by_auto_ml: bool
    _ml_busy: bool
    _ml_live_trade_count: int
    _auto_ml_state: AutoMLRuntimeState

    _VALID_AUTO_ML_STATUSES = {
        "DISABLED",
        "IDLE",
        "SCHEDULED",
        "RUNNING",
        "SUCCESS",
        "FAILED",
        "SKIPPED_BUSY",
    }

    def _build_ml_engine(self, config: Any) -> Any | None:
        ml_signal_engine_cls = _panel_module()._MLSignalEngine
        if ml_signal_engine_cls is None:
            return None
        if not bool(config.ml.enabled):
            return None
        try:
            engine = ml_signal_engine_cls(config.ml)
            loaded = engine.load_models()
            if not loaded:
                self._append_log(f"ml gate disabled: {engine.last_error or 'model artifacts missing/corrupt'}")
                return None
            return engine
        except Exception as exc:
            self._append_log(f"ml engine disabled: {exc}")
            return None

    def _set_ml_controls_enabled(self, enabled: bool) -> None:
        effective_enabled = bool(enabled) and (not self._entry_locked_by_auto_ml)
        for tag in ("btc_auto_ml_btn_backtest", "btc_auto_ml_btn_train"):
            if dpg.does_item_exist(tag):
                dpg.configure_item(tag, enabled=effective_enabled)

    def _on_run_backtester(self, *_args: Any) -> None:
        if self._entry_locked_by_auto_ml:
            self._append_log("manual backtest blocked: auto ml job running")
            return
        if self._ml_busy:
            return

        backtester_cls = _panel_module()._BTCBacktester
        if backtester_cls is None:
            self._append_log("ml backtester unavailable: missing dependencies")
            self._set_ml_status("UNAVAILABLE")
            return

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
        if self._entry_locked_by_auto_ml:
            self._append_log("manual train blocked: auto ml job running")
            return
        if self._ml_busy:
            return

        panel_module = _panel_module()
        trainer_cls = panel_module._BTCMLTrainer
        backtester_cls = panel_module._BTCBacktester
        if trainer_cls is None or backtester_cls is None:
            self._append_log("ml trainer unavailable: missing dependencies")
            self._set_ml_status("UNAVAILABLE")
            return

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

        effective_balance = _safe_float(
            raw_balance_payload.get("effective_balance", raw_balance_payload.get("account_balance")),
            default=0.0,
        )
        if effective_balance <= 0.0:
            return
        if not dpg.does_item_exist("btc_auto_capital"):
            return

        state = self._session_manager.get_state()
        if str(getattr(state, "status", "")).upper() == "RUNNING":
            return

        dpg.set_value("btc_auto_capital", float(effective_balance))

    def _run_auto_ml_pipeline(
        self,
        progress_callback: Callable[[str, float, str], None],
        should_abort: Callable[[], bool],
    ) -> dict[str, Any]:
        panel_module = _panel_module()
        backtester_cls = panel_module._BTCBacktester
        trainer_cls = panel_module._BTCMLTrainer
        if backtester_cls is None or trainer_cls is None:
            raise RuntimeError("ML auto pipeline unavailable: missing dependencies")

        def _ensure_not_aborted(phase: str) -> None:
            if bool(should_abort()):
                raise AutoMLPipelineError(
                    phase,
                    "auto ml aborted: session stopped",
                    trace_tail="AutoMLAborted",
                )

        def _report_progress(phase: str, progress: float, message: str) -> None:
            _ensure_not_aborted(phase)
            progress_callback(phase, progress, message)

        self._ml_busy = True
        self._set_ml_controls_enabled(False)
        self._set_ml_status("AUTO RUNNING")

        cfg = self._config
        months = int(cfg.ml.backtester.months_history)

        try:
            backtester = backtester_cls(config=cfg)
            trainer = trainer_cls(cfg)

            _report_progress("backtest", 0.0, f"start months={months}")
            try:
                data = asyncio.run(
                    backtester.run(
                        months=months,
                        progress_callback=lambda value: _report_progress("backtest", float(value), "running"),
                    )
                )
            except Exception as exc:
                raise AutoMLPipelineError(
                    "backtest",
                    f"backtest failed: {exc}",
                    trace_tail=f"{type(exc).__name__}: {exc}",
                ) from exc

            _report_progress("train", 0.0, "start")
            try:
                metrics = asyncio.run(
                    trainer.train_from_backtest(
                        data,
                        progress_callback=lambda stage, value: _report_progress("train", float(value), str(stage)),
                    ),
                )
            except Exception as exc:
                raise AutoMLPipelineError(
                    "train",
                    f"train failed: {exc}",
                    trace_tail=f"{type(exc).__name__}: {exc}",
                ) from exc

            _report_progress("reload", 0.0, "rebuild ml engine")
            try:
                self._ml_engine = self._build_ml_engine(cfg)
                if bool(cfg.ml.enabled) and self._ml_engine is None:
                    raise RuntimeError("ML reload failed after training")
                self._signal_engine = self._make_signal_engine(self._selected_symbol)
                self._candidate_selector = self._build_candidate_selector()
                _report_progress("reload", 1.0, "done")
            except Exception as exc:
                raise AutoMLPipelineError(
                    "reload",
                    f"reload failed: {exc}",
                    trace_tail=f"{type(exc).__name__}: {exc}",
                ) from exc

            _ensure_not_aborted("reload")
            self._set_ml_status("TRAINED")
            metrics_dict = trainer_cls.metrics_as_dict(metrics)
            _ensure_not_aborted("reload")
            self._bus.publish(_ML_TRAIN_COMPLETE_EVENT, {"metrics": metrics_dict})
            return metrics_dict
        finally:
            self._ml_busy = False
            self._set_ml_controls_enabled(True)

    def _on_auto_ml_state_event(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        if not data:
            return

        status_text = str(data.get("status") or self._auto_ml_state.last_run_status).upper()
        if status_text not in self._VALID_AUTO_ML_STATUSES:
            status_text = str(self._auto_ml_state.last_run_status).upper()
        status_value = cast(AutoMLStatus, status_text)

        self._auto_ml_state = AutoMLRuntimeState(
            enabled=bool(data.get("enabled", self._auto_ml_state.enabled)),
            interval_hours=float(data.get("interval_hours", self._auto_ml_state.interval_hours) or 1.0),
            next_run_at=self._parse_iso(data.get("next_run_at")),
            last_run_started_at=self._parse_iso(data.get("last_run_started_at")),
            last_run_finished_at=self._parse_iso(data.get("last_run_finished_at")),
            last_run_status=status_value,
            last_error=str(data.get("last_error") or "").strip() or None,
            trading_locked=bool(data.get("entry_lock", False)),
            busy=bool(data.get("busy", False)),
        )
        self._entry_locked_by_auto_ml = bool(self._auto_ml_state.trading_locked)

        if self._auto_ml_state.last_run_status == "RUNNING":
            self._set_ml_status("AUTO RUNNING")
            self._set_ml_controls_enabled(False)
        elif not self._ml_busy:
            self._set_ml_controls_enabled(True)

        self._render_auto_ml_status()
        self._refresh_start_stop_buttons()

    def _on_auto_ml_progress_event(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        phase = str(data.get("phase") or "").strip()
        message = str(data.get("message") or "").strip()
        progress = float(data.get("progress") or 0.0)

        if phase:
            self._append_log(f"auto ml phase={phase} progress={progress:.2f} {message}".strip())

    def _on_auto_ml_failed_event(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        error_type = str(data.get("error_type") or "RuntimeError")
        error = str(data.get("error") or "")
        phase = str(data.get("phase") or "pipeline")
        trace_tail = str(data.get("trace_tail") or "")

        self._append_log(f"auto ml failed phase={phase} type={error_type} message={error}")
        if trace_tail:
            self._append_log(f"auto ml failed trace={trace_tail}")

        def _cancel_and_stop() -> None:
            try:
                asyncio.run(self._executor.cancel_all())
            except Exception:
                pass

        threading.Thread(target=_cancel_and_stop, daemon=True).start()
        self._session_manager.stop_session("AUTO_ML_FAILED")
        self._auto_ml_orchestrator.on_session_stopped()
        self._stop_worker()
        self._append_log("session auto-stopped: AUTO_ML_FAILED")
        self._sync_ui_from_state()
        self._render_auto_ml_status()
        self._refresh_start_stop_buttons()

    def _on_auto_ml_succeeded_event(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        metrics = data.get("metrics") if isinstance(data.get("metrics"), dict) else {}
        if metrics:
            acc = _safe_float(metrics.get("ensemble_accuracy"), 0.0)
            auc = _safe_float(metrics.get("ensemble_auc"), 0.0)
            self._append_log(f"auto ml success: acc={acc:.3f} auc={auc:.3f}")
        else:
            self._append_log("auto ml success")
        self._render_auto_ml_status()
