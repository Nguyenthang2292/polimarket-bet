from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from threading import Lock, Thread
from typing import Any, Callable, Literal


AutoMLStatus = Literal[
    "DISABLED",
    "IDLE",
    "SCHEDULED",
    "RUNNING",
    "SUCCESS",
    "FAILED",
    "SKIPPED_BUSY",
]


class AutoMLPipelineError(RuntimeError):
    def __init__(self, phase: str, message: str, *, trace_tail: str | None = None) -> None:
        super().__init__(message)
        self.phase = str(phase or "pipeline")
        self.trace_tail = str(trace_tail or message)


@dataclass(slots=True)
class AutoMLRuntimeState:
    enabled: bool
    interval_hours: float
    next_run_at: datetime | None
    last_run_started_at: datetime | None
    last_run_finished_at: datetime | None
    last_run_status: AutoMLStatus
    last_error: str | None
    trading_locked: bool
    busy: bool


class AutoMLOrchestrator:
    def __init__(
        self,
        *,
        config_provider: Callable[[], Any],
        event_publisher: Callable[[str, dict[str, Any]], None],
        logger: Callable[[str], None],
        is_session_running: Callable[[], bool],
        is_ml_busy: Callable[[], bool],
        run_pipeline: Callable[[Callable[[str, float, str], None], Callable[[], bool]], dict[str, Any]],
    ) -> None:
        self._config_provider = config_provider
        self._event_publisher = event_publisher
        self._logger = logger
        self._is_session_running = is_session_running
        self._is_ml_busy = is_ml_busy
        self._run_pipeline = run_pipeline

        self._lock = Lock()
        self._state = AutoMLRuntimeState(
            enabled=False,
            interval_hours=1.0,
            next_run_at=None,
            last_run_started_at=None,
            last_run_finished_at=None,
            last_run_status="DISABLED",
            last_error=None,
            trading_locked=False,
            busy=False,
        )
        self._run_token = 0

    def on_session_started(self) -> None:
        with self._lock:
            enabled, interval = self._read_auto_settings()
            self._state.enabled = enabled
            self._state.interval_hours = interval
            self._state.last_error = None
            if enabled:
                now = datetime.now().astimezone()
                self._state.next_run_at = self.compute_next_aligned_run(now, interval)
                self._state.last_run_status = "SCHEDULED"
                self._logger(
                    f"auto ml enabled: interval={interval}h next_run={self._state.next_run_at.strftime('%Y-%m-%d %H:%M:%S')}"
                )
            else:
                self._state.next_run_at = None
                self._state.last_run_status = "DISABLED"

        self._emit_state()

    def on_session_stopped(self) -> None:
        with self._lock:
            self._run_token += 1
            enabled, interval = self._read_auto_settings()
            self._state.enabled = enabled
            self._state.interval_hours = interval
            self._state.next_run_at = None
            self._state.trading_locked = False
            self._state.busy = False
            self._state.last_run_status = "IDLE" if enabled else "DISABLED"

        self._emit_state()

    def on_auto_settings_changed(self) -> None:
        with self._lock:
            enabled, interval = self._read_auto_settings()
            self._state.enabled = enabled
            self._state.interval_hours = interval

            if not enabled:
                self._state.next_run_at = None
                if not self._state.busy:
                    self._state.last_run_status = "DISABLED"
            else:
                if self._is_session_running() and not self._state.busy:
                    now = datetime.now().astimezone()
                    self._state.next_run_at = self.compute_next_aligned_run(now, interval)
                    self._state.last_run_status = "SCHEDULED"
                elif self._state.next_run_at is None and self._is_session_running():
                    now = datetime.now().astimezone()
                    self._state.next_run_at = self.compute_next_aligned_run(now, interval)

        self._emit_state()

    def heartbeat(self, now: datetime) -> None:
        should_emit_state = False
        skipped_log: str | None = None
        slot: datetime | None = None
        run_id = 0

        with self._lock:
            enabled, interval = self._read_auto_settings()
            self._state.enabled = enabled
            self._state.interval_hours = interval

            if not self._is_session_running() or not enabled:
                if not self._state.busy:
                    self._state.trading_locked = False
                return

            if self._state.next_run_at is None and not self._state.busy:
                self._state.next_run_at = self.compute_next_aligned_run(now, interval)
                self._state.last_run_status = "SCHEDULED"
                should_emit_state = True

            elif self._state.next_run_at is None:
                return

            elif now < self._state.next_run_at:
                return

            elif self._state.busy or self._is_ml_busy():
                skipped_slot = self._state.next_run_at
                self._state.last_run_status = "SKIPPED_BUSY"
                self._state.next_run_at = self.compute_next_aligned_run(now, interval)
                skipped_log = (
                    f"auto ml slot skipped: previous job still running slot={skipped_slot.strftime('%Y-%m-%d %H:%M:%S')}"
                )
                should_emit_state = True

            else:
                slot = self._state.next_run_at
                self._state.busy = True
                self._state.trading_locked = True
                self._state.last_run_status = "RUNNING"
                self._state.last_run_started_at = now
                self._state.last_error = None
                self._run_token += 1
                run_id = self._run_token

        if skipped_log:
            self._logger(skipped_log)
        if should_emit_state:
            self._emit_state()
            return

        if slot is None:
            return
        self._emit_state()
        self._logger(
            f"auto ml start: slot={slot.strftime('%Y-%m-%d %H:%M:%S')}"
        )
        worker = Thread(target=self._run_job, args=(slot, run_id), daemon=True, name="btca-auto-ml-orchestrator")
        worker.start()

    def is_entry_locked(self) -> bool:
        with self._lock:
            return bool(self._state.trading_locked)

    def snapshot(self) -> AutoMLRuntimeState:
        with self._lock:
            return replace(self._state)

    def _run_job(self, slot: datetime, run_id: int) -> None:
        try:
            metrics = self._run_pipeline(
                lambda phase, progress, message: self._publish_progress(run_id, phase, progress, message),
                lambda: self._is_run_stale(run_id),
            )
            finished_at = datetime.now().astimezone()
            if self._is_run_stale(run_id):
                return
            with self._lock:
                if run_id != self._run_token:
                    return
                self._state.busy = False
                self._state.trading_locked = False
                self._state.last_run_finished_at = finished_at
                self._state.last_run_status = "SUCCESS"
                self._state.last_error = None
                self._state.next_run_at = self.compute_next_aligned_run(finished_at, self._state.interval_hours)

            snap = self.snapshot()
            started_at = snap.last_run_started_at.isoformat() if snap.last_run_started_at else None
            next_run_at_iso = snap.next_run_at.isoformat() if snap.next_run_at else None

            self._event_publisher(
                "BTC_ML_AUTO_SUCCEEDED",
                {
                    "metrics": metrics,
                    "started_at": started_at,
                    "finished_at": finished_at.isoformat(),
                    "next_run_at": next_run_at_iso,
                    "slot": slot.isoformat(),
                },
            )
            next_run_at = snap.next_run_at
            next_run_text = next_run_at.strftime("%Y-%m-%d %H:%M:%S") if next_run_at else "-"
            self._logger(f"auto ml success next_run={next_run_text}")
            self._emit_state()
        except AutoMLPipelineError as exc:
            finished_at = datetime.now().astimezone()
            err_type = type(exc).__name__
            err_text = str(exc)
            trace_tail = str(exc.trace_tail or f"{err_type}: {err_text}")
            if self._is_run_stale(run_id):
                return
            with self._lock:
                if run_id != self._run_token:
                    return
                self._state.busy = False
                self._state.trading_locked = False
                self._state.last_run_finished_at = finished_at
                self._state.last_run_status = "FAILED"
                self._state.last_error = trace_tail

            self._event_publisher(
                "BTC_ML_AUTO_FAILED",
                {
                    "error_type": err_type,
                    "error": err_text,
                    "phase": str(exc.phase or "pipeline"),
                    "trace_tail": trace_tail,
                    "stopped_session_reason": "AUTO_ML_FAILED",
                    "slot": slot.isoformat(),
                },
            )
            self._logger(
                f"auto ml failed phase={exc.phase} type={err_type} message={err_text}"
            )
            self._emit_state()
        except Exception as exc:
            finished_at = datetime.now().astimezone()
            err_type = type(exc).__name__
            err_text = str(exc)
            trace_tail = f"{err_type}: {err_text}" if err_text else err_type
            if self._is_run_stale(run_id):
                return
            with self._lock:
                if run_id != self._run_token:
                    return
                self._state.busy = False
                self._state.trading_locked = False
                self._state.last_run_finished_at = finished_at
                self._state.last_run_status = "FAILED"
                self._state.last_error = trace_tail

            self._event_publisher(
                "BTC_ML_AUTO_FAILED",
                {
                    "error_type": err_type,
                    "error": err_text,
                    "phase": "pipeline",
                    "trace_tail": trace_tail,
                    "stopped_session_reason": "AUTO_ML_FAILED",
                    "slot": slot.isoformat(),
                },
            )
            self._logger(f"auto ml failed phase=pipeline type={err_type} message={err_text}")
            self._emit_state()

    def _publish_progress(self, run_id: int, phase: str, progress: float, message: str) -> None:
        if self._is_run_stale(run_id):
            return
        self._event_publisher(
            "BTC_ML_AUTO_PROGRESS",
            {
                "phase": phase,
                "progress": max(0.0, min(1.0, float(progress))),
                "message": message,
            },
        )

    def _emit_state(self) -> None:
        snapshot = self.snapshot()
        self._event_publisher(
            "BTC_ML_AUTO_STATE",
            {
                "status": snapshot.last_run_status,
                "next_run_at": snapshot.next_run_at.isoformat() if snapshot.next_run_at else None,
                "entry_lock": snapshot.trading_locked,
                "busy": snapshot.busy,
                "last_run_started_at": snapshot.last_run_started_at.isoformat() if snapshot.last_run_started_at else None,
                "last_run_finished_at": snapshot.last_run_finished_at.isoformat() if snapshot.last_run_finished_at else None,
                "last_error": snapshot.last_error,
                "interval_hours": snapshot.interval_hours,
                "enabled": snapshot.enabled,
            },
        )

    def _read_auto_settings(self) -> tuple[bool, float]:
        cfg = self._config_provider()
        enabled = bool(getattr(getattr(cfg.ml, "auto_pipeline", None), "enabled", False))
        raw_interval = getattr(getattr(cfg.ml, "auto_pipeline", None), "interval_hours", 1.0)
        try:
            interval = float(raw_interval)
        except (TypeError, ValueError):
            interval = 1.0
        interval = max(0.25, min(interval, 24.0))
        return enabled, interval

    def _is_run_stale(self, run_id: int) -> bool:
        with self._lock:
            return run_id != self._run_token

    @staticmethod
    def compute_next_aligned_run(now: datetime, interval_hours: float) -> datetime:
        interval = max(0.25, float(interval_hours))

        # Keep historical behavior for whole-hour intervals (calendar aligned).
        rounded_interval = round(interval)
        if abs(interval - rounded_interval) < 1e-9 and rounded_interval >= 1:
            interval_int = int(rounded_interval)
            base = now.replace(minute=0, second=0, microsecond=0)
            candidate = base + timedelta(hours=1)
            while candidate.hour % interval_int != 0:
                candidate += timedelta(hours=1)
            return candidate

        # Fractional intervals schedule as fixed-duration cadence from "now".
        return now + timedelta(hours=interval)
