from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from queue import Empty, Queue
import threading
import time
from typing import TYPE_CHECKING, Any

import structlog

from src.config import settings
from src.execution.market_close_executor import MarketCloseExecutor, PositionCloseResult
from src.execution.wallet_position_provider import WalletPosition, WalletPositionProvider
from src.gui.event_bus import AppEventBus

if TYPE_CHECKING:
    from src.execution.positions_api_provider import PositionsApiProvider

_DUST_QTY = 1e-4
_STALE_QUOTE_SECONDS = 10.0
_METRIC_WINDOWS_SEC = (60, 300, 3600)

logger = structlog.get_logger()


@dataclass(slots=True)
class _TokenRuntime:
    token_id: str
    state: str = "IDLE"
    cycle_id: int = 0
    idempotency_key: str | None = None
    t_detected: datetime | None = None
    t_submit_ack: datetime | None = None
    t_first_fill: datetime | None = None
    t_full_fill: datetime | None = None
    retry_count: int = 0
    first_failure_at: datetime | None = None
    last_error: str = ""
    last_attempt_at: datetime | None = None
    next_attempt_at: datetime | None = None
    degraded_alerted: bool = False
    stale_quote_used: bool = False


@dataclass(slots=True)
class _LatencySample:
    recorded_at: datetime
    ack_ms: float | None
    first_fill_ms: float | None
    full_fill_ms: float | None
    sla_b_hit: bool
    sla_c_hit: bool
    stale_quote_used: bool


@dataclass(slots=True)
class _ExecutionRequest:
    token_id: str
    cycle_id: int
    position: WalletPosition
    idempotency_key: str | None
    stale_quote_used: bool


@dataclass(slots=True)
class _ExecutionOutcome:
    token_id: str
    cycle_id: int
    position: WalletPosition
    result: PositionCloseResult
    completed_at: datetime


class PositionTakeProfitService:
    """Position-level TP scanner for live wallet positions.

    Runtime model (Option A):
    1) Trigger Scanner: detect triggers fast and enqueue token IDs.
    2) Close Scheduler: round-robin pending queue, one attempt/token/round.
    3) Execution Worker: execute close, retry forever with per-token backoff.
    """

    def __init__(
        self,
        *,
        wallet_provider: WalletPositionProvider | PositionsApiProvider | None,
        close_executor: MarketCloseExecutor | None,
        event_bus: AppEventBus | None,
        enabled: bool = False,
        target_pct: float = 10.0,
        slippage_pct: float = 2.0,
        scan_interval_sec: int = 5,
        retry_max: int = 3,
        retry_backoff_sec: float = 1.0,
    ) -> None:
        self._wallet_provider = wallet_provider
        self._close_executor = close_executor
        self._event_bus = event_bus

        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._worker_stop_event = threading.Event()
        self._worker_thread: threading.Thread | None = None
        self._execution_queue: Queue[_ExecutionRequest] = Queue()
        self._execution_results: Queue[_ExecutionOutcome] = Queue()

        self._scan_enabled = bool(enabled)
        self._target_pct = 10.0
        self._scan_interval_sec = 5
        self._retry_max = 3
        self._retry_backoff_sec = 1.0
        self._slippage_pct = 2.0
        self._fast_scan_interval_ms = 250
        self._degraded_alert_sec = 60.0
        self._allow_stale_quote_close = True

        self._tp_cancelling_tokens: set[str] = set()
        self._tp_cancelling_market_ids: set[str] = set()
        self._tp_cancelling_lock = threading.RLock()
        self._tp_cancelling_event = threading.Event()

        self._position_state: dict[str, dict[str, str]] = {}
        self._target_pct_overrides: dict[str, float] = {}
        self._override_lock = threading.RLock()

        self._token_runtime: dict[str, _TokenRuntime] = {}
        self._latest_positions_by_token: dict[str, WalletPosition] = {}
        self._pending_queue: deque[str] = deque()
        self._pending_set: set[str] = set()

        self._cycle_seq = 0
        self._scheduler_round = 0
        self._degraded_alert_count = 0
        self._trigger_count = 0
        self._close_success_count = 0
        self._close_failure_count = 0
        self._stale_trigger_count = 0
        self._skip_reason_count: dict[str, int] = {}
        self._latency_samples_by_cycle: dict[str, _LatencySample] = {}

        self.apply_config(
            enabled=enabled,
            target_pct=target_pct,
            slippage_pct=slippage_pct,
            scan_interval_sec=scan_interval_sec,
            retry_max=retry_max,
            retry_backoff_sec=retry_backoff_sec,
        )

    @property
    def tp_cancelling_event(self) -> threading.Event:
        return self._tp_cancelling_event

    def is_market_cancelling(self, market_id: str) -> bool:
        if not market_id:
            return False
        with self._tp_cancelling_lock:
            return market_id in self._tp_cancelling_market_ids

    def start(self) -> None:
        thread = self._thread
        if thread is not None and thread.is_alive():
            return
        self._stop_event.clear()
        self._worker_stop_event.clear()
        self._wake_event.clear()
        self._ensure_worker_started()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="tp-position-service")
        self._thread.start()
        self._publish_engine_status("RUNNING", reason="service thread started")

    def stop(self) -> None:
        self._scan_enabled = False
        self._stop_event.set()
        self._worker_stop_event.set()
        self._wake_event.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=5)
        self._thread = None
        worker_thread = self._worker_thread
        if worker_thread is not None:
            worker_thread.join(timeout=5)
        self._worker_thread = None
        self._clear_cancelling_tokens()
        self._publish_engine_status("STOPPED", reason="service thread stopped")

    def shutdown(self) -> None:
        self.stop()

    def is_scan_enabled(self) -> bool:
        return bool(self._scan_enabled)

    def set_scan_enabled(self, enabled: bool) -> None:
        self._scan_enabled = bool(enabled)
        if enabled:
            self.start()
        else:
            self.stop()
        self._wake_event.set()

    def set_enabled(self, enabled: bool) -> None:
        self.set_scan_enabled(enabled)

    def set_target_pct_override(self, token_id: str, target_pct: float) -> None:
        token_key = str(token_id or "").strip()
        if not token_key:
            return
        normalized_target = self._normalize_float(
            target_pct,
            default=self._target_pct,
            minimum=0.1,
            maximum=1000.0,
        )
        with self._override_lock:
            self._target_pct_overrides[token_key] = float(normalized_target)
        self._wake_event.set()

    def clear_target_pct_override(self, token_id: str) -> bool:
        token_key = str(token_id or "").strip()
        if not token_key:
            return False
        removed = False
        with self._override_lock:
            if token_key in self._target_pct_overrides:
                del self._target_pct_overrides[token_key]
                removed = True
        self._wake_event.set()
        return removed

    def get_target_pct_override(self, token_id: str) -> float | None:
        token_key = str(token_id or "").strip()
        if not token_key:
            return None
        with self._override_lock:
            return self._target_pct_overrides.get(token_key)

    def prune_target_pct_overrides(self, active_token_ids: set[str]) -> None:
        with self._override_lock:
            stale_tokens = [
                token_id
                for token_id in self._target_pct_overrides
                if token_id not in active_token_ids
            ]
            for token_id in stale_tokens:
                del self._target_pct_overrides[token_id]

    def apply_config(
        self,
        payload: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        data = dict(payload) if isinstance(payload, dict) else {}
        data.update(kwargs)

        enabled_raw = data.get("enabled")
        if enabled_raw is not None:
            self._scan_enabled = bool(enabled_raw)

        self._target_pct = self._normalize_float(
            data.get("target_pct", self._target_pct),
            default=self._target_pct,
            minimum=0.1,
            maximum=1000.0,
        )
        self._slippage_pct = self._normalize_float(
            data.get("slippage_pct", self._slippage_pct),
            default=self._slippage_pct,
            minimum=0.0,
            maximum=100.0,
        )
        self._scan_interval_sec = self._normalize_int(
            data.get("scan_interval_sec", self._scan_interval_sec),
            default=self._scan_interval_sec,
            minimum=1,
            maximum=300,
        )
        self._retry_max = self._normalize_int(
            data.get("retry_max", self._retry_max),
            default=self._retry_max,
            minimum=1,
            maximum=20,
        )
        self._retry_backoff_sec = self._normalize_float(
            data.get("retry_backoff_sec", self._retry_backoff_sec),
            default=self._retry_backoff_sec,
            minimum=0.1,
            maximum=60.0,
        )
        self._fast_scan_interval_ms = self._normalize_int(
            data.get("fast_scan_interval_ms", self._fast_scan_interval_ms),
            default=self._fast_scan_interval_ms,
            minimum=100,
            maximum=3000,
        )
        self._degraded_alert_sec = self._normalize_float(
            data.get("degraded_alert_sec", self._degraded_alert_sec),
            default=self._degraded_alert_sec,
            minimum=5.0,
            maximum=3600.0,
        )
        allow_stale = data.get("allow_stale_quote_close")
        if allow_stale is not None:
            self._allow_stale_quote_close = bool(allow_stale)

        executor = self._close_executor
        if executor is not None:
            executor.update_config(
                slippage_pct=self._slippage_pct,
                max_retries=self._retry_max,
                retry_backoff_sec=self._retry_backoff_sec,
            )
        self._wake_event.set()

    def _loop(self) -> None:
        try:
            while not self._stop_event.is_set():
                try:
                    self._run_scan_cycle(async_dispatch=True)
                except Exception as exc:
                    logger.warning("tp_position.cycle_failed", error=str(exc))
                    self._publish_engine_status("RUNNING", reason=f"cycle error: {exc}")
                    self._publish_log(f"TP cycle error: {exc}", level="warning")
                wait_timeout = self._compute_wait_timeout()
                self._wake_event.wait(timeout=wait_timeout)
                self._wake_event.clear()
        finally:
            self._drain_execution_outcomes()

    def _compute_wait_timeout(self) -> float:
        if not self._scan_enabled:
            return float(self._scan_interval_sec)
        return max(0.1, float(self._fast_scan_interval_ms) / 1000.0)

    def _ensure_worker_started(self) -> None:
        worker_thread = self._worker_thread
        if worker_thread is not None and worker_thread.is_alive():
            return
        self._worker_stop_event.clear()
        self._worker_thread = threading.Thread(
            target=self._worker_loop,
            daemon=True,
            name="tp-position-execution-worker",
        )
        self._worker_thread.start()

    def _worker_loop(self) -> None:
        while not self._worker_stop_event.is_set():
            try:
                request = self._execution_queue.get(timeout=0.1)
            except Empty:
                continue

            self._set_cancelling_token(request.token_id, True, request.position.market_id)
            try:
                result = self._execute_close(request.position, request.idempotency_key, request.stale_quote_used)
            finally:
                self._set_cancelling_token(request.token_id, False, request.position.market_id)

            self._execution_results.put(
                _ExecutionOutcome(
                    token_id=request.token_id,
                    cycle_id=request.cycle_id,
                    position=request.position,
                    result=result,
                    completed_at=datetime.now(timezone.utc),
                )
            )
            self._wake_event.set()

    def _run_scan_cycle(self, *, async_dispatch: bool = False) -> None:
        cycle_started = time.perf_counter()
        now_utc = datetime.now(timezone.utc)
        if async_dispatch:
            self._ensure_worker_started()
        self._drain_execution_outcomes()

        if bool(settings.paper_mode):
            self._publish_engine_status("STOPPED", reason="paper mode enabled")
            self._publish_positions([])
            self._publish_metrics((time.perf_counter() - cycle_started) * 1000.0)
            return

        if not self._scan_enabled:
            self._publish_engine_status("STOPPED", reason="scan disabled")
            self._publish_positions([])
            self._publish_metrics((time.perf_counter() - cycle_started) * 1000.0)
            return

        if self._wallet_provider is None:
            self._publish_engine_status("RUNNING", reason="wallet provider unavailable")
            self._publish_log("Wallet provider unavailable.", level="warning")
            self._publish_positions([])
            self._publish_metrics((time.perf_counter() - cycle_started) * 1000.0)
            return

        self._publish_engine_status("RUNNING", reason="scanning")

        positions = self._wallet_provider.sync_positions()
        last_sync_error = getattr(self._wallet_provider, "last_sync_error", None)
        if last_sync_error:
            self._publish_log(
                f"Skip TP scan cycle: sync_positions failed ({last_sync_error})",
                level="warning",
            )
            self._publish_metrics((time.perf_counter() - cycle_started) * 1000.0)
            return

        active_token_ids = {
            str(position.token_id or "").strip()
            for position in positions
            if str(position.token_id or "").strip()
        }

        self.prune_target_pct_overrides(active_token_ids)
        self._cleanup_inactive_tokens(active_token_ids)

        rows_by_token: dict[str, dict[str, Any]] = {}
        for position in positions:
            token_id = str(position.token_id or "").strip()
            if not token_id:
                continue
            self._latest_positions_by_token[token_id] = position
            row = self._build_row(position)
            rows_by_token[token_id] = row
            if row.get("will_trigger") == "YES":
                self._enqueue_trigger(position, row, now_utc)

        self._run_scheduler_round(rows_by_token, now_utc, async_dispatch=async_dispatch)
        self._drain_execution_outcomes(rows_by_token=rows_by_token)

        rows = list(rows_by_token.values())
        self._apply_runtime_overlay(rows)
        self._publish_positions(rows)
        self._publish_engine_status(
            "RUNNING",
            reason="scanning",
            extra={
                "scheduler_round": self._scheduler_round,
                "pending_count": self._pending_runtime_count(),
                "max_pending_age_sec": self._max_pending_age_seconds(now_utc),
                "degraded_alert_count": self._degraded_alert_count,
            },
        )
        self._publish_metrics((time.perf_counter() - cycle_started) * 1000.0)

    def _cleanup_inactive_tokens(self, active_token_ids: set[str]) -> None:
        stale_state = [token_id for token_id in self._position_state if token_id not in active_token_ids]
        for token_id in stale_state:
            del self._position_state[token_id]

        stale_runtime = [token_id for token_id in self._token_runtime if token_id not in active_token_ids]
        for token_id in stale_runtime:
            del self._token_runtime[token_id]
            self._remove_pending_token(token_id)

        stale_positions = [token_id for token_id in self._latest_positions_by_token if token_id not in active_token_ids]
        for token_id in stale_positions:
            del self._latest_positions_by_token[token_id]

    def _remove_pending_token(self, token_id: str) -> None:
        if token_id in self._pending_set:
            self._pending_set.discard(token_id)
        if not self._pending_queue:
            return
        kept = deque(item for item in self._pending_queue if item != token_id)
        self._pending_queue = kept

    def _enqueue_pending_token(self, token_id: str) -> None:
        if token_id in self._pending_set:
            return
        self._pending_queue.append(token_id)
        self._pending_set.add(token_id)

    def _enqueue_trigger(self, position: WalletPosition, row: dict[str, Any], now_utc: datetime) -> None:
        token_id = str(position.token_id or "").strip()
        if not token_id:
            return

        runtime = self._token_runtime.get(token_id)
        if runtime is None:
            runtime = _TokenRuntime(token_id=token_id)
            self._token_runtime[token_id] = runtime

        if runtime.state in {"TRIGGERED", "IN_FLIGHT", "RETRY_PENDING", "DEGRADED_ALERTED", "DONE"}:
            return

        self._cycle_seq += 1
        runtime.cycle_id = self._cycle_seq
        runtime.idempotency_key = f"{token_id}:{runtime.cycle_id}"
        runtime.state = "TRIGGERED"
        runtime.t_detected = now_utc
        runtime.retry_count = 0
        runtime.first_failure_at = None
        runtime.last_error = ""
        runtime.last_attempt_at = None
        runtime.next_attempt_at = None
        runtime.degraded_alerted = False
        runtime.t_submit_ack = None
        runtime.t_first_fill = None
        runtime.t_full_fill = None
        runtime.stale_quote_used = bool(row.get("is_stale"))

        self._trigger_count += 1
        if runtime.stale_quote_used:
            self._stale_trigger_count += 1

        self._enqueue_pending_token(token_id)
        row["last_action"] = "TRIGGERED"
        self._position_state[token_id] = {"last_action": "TRIGGERED", "last_error": ""}
        self._publish_triggered(position, row, runtime)

    def _run_scheduler_round(
        self,
        rows_by_token: dict[str, dict[str, Any]],
        now_utc: datetime,
        *,
        async_dispatch: bool,
    ) -> None:
        if not self._pending_queue:
            return

        self._scheduler_round += 1
        round_size = len(self._pending_queue)
        for _ in range(round_size):
            token_id = self._pending_queue.popleft()
            self._pending_set.discard(token_id)

            runtime = self._token_runtime.get(token_id)
            if runtime is None:
                continue

            position = self._latest_positions_by_token.get(token_id)
            if position is None:
                runtime.state = "IDLE"
                runtime.last_error = "POSITION_MISSING"
                continue

            if runtime.next_attempt_at is not None and now_utc < runtime.next_attempt_at:
                self._enqueue_pending_token(token_id)
                continue

            runtime.state = "IN_FLIGHT"
            runtime.last_attempt_at = now_utc
            runtime.retry_count += 1

            row = rows_by_token.get(token_id)
            if row is None:
                row = self._build_row(position)
                rows_by_token[token_id] = row
            row["last_action"] = "CLOSING"

            if async_dispatch:
                self._execution_queue.put(
                    _ExecutionRequest(
                        token_id=token_id,
                        cycle_id=runtime.cycle_id,
                        position=position,
                        idempotency_key=runtime.idempotency_key,
                        stale_quote_used=runtime.stale_quote_used,
                    )
                )
                continue

            result = self._execute_close(position, runtime.idempotency_key, runtime.stale_quote_used)
            self._handle_execution_outcome(
                _ExecutionOutcome(
                    token_id=token_id,
                    cycle_id=runtime.cycle_id,
                    position=position,
                    result=result,
                    completed_at=now_utc,
                ),
                rows_by_token=rows_by_token,
            )

    def _execute_close(
        self,
        position: WalletPosition,
        idempotency_key: str | None,
        stale_quote_used: bool,
    ) -> PositionCloseResult:
        executor = self._close_executor
        if executor is None:
            return PositionCloseResult(
                token_id=position.token_id,
                success=False,
                retry_count=0,
                error="close executor unavailable",
                idempotency_key=idempotency_key,
                stale_quote_used=stale_quote_used,
            )
        try:
            return asyncio.run(
                executor.close_position(
                    position,
                    idempotency_key=idempotency_key,
                    stale_quote_used=stale_quote_used,
                )
            )
        except Exception as exc:
            logger.warning("tp_position.execute_close_failed", token_id=position.token_id, error=str(exc))
            return PositionCloseResult(
                token_id=position.token_id,
                success=False,
                retry_count=1,
                error=str(exc),
                idempotency_key=idempotency_key,
                stale_quote_used=stale_quote_used,
            )

    def _drain_execution_outcomes(
        self,
        *,
        rows_by_token: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        while True:
            try:
                outcome = self._execution_results.get_nowait()
            except Empty:
                break
            self._handle_execution_outcome(outcome, rows_by_token=rows_by_token)

    def _handle_execution_outcome(
        self,
        outcome: _ExecutionOutcome,
        *,
        rows_by_token: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        runtime = self._token_runtime.get(outcome.token_id)
        if runtime is None or runtime.cycle_id != outcome.cycle_id:
            return

        result = outcome.result
        runtime.t_submit_ack = self._parse_iso_dt(result.t_submit_ack)
        runtime.t_first_fill = self._parse_iso_dt(result.t_first_fill)
        runtime.t_full_fill = self._parse_iso_dt(result.t_full_fill)

        row = rows_by_token.get(outcome.token_id) if rows_by_token is not None else None
        if row is not None and rows_by_token is not None:
            row = self._apply_close_result(row, result)
            rows_by_token[outcome.token_id] = row
        else:
            if result.success:
                self._close_success_count += 1
                self._position_state[outcome.token_id] = {"last_action": "CLOSED", "last_error": ""}
            else:
                self._close_failure_count += 1
                self._position_state[outcome.token_id] = {
                    "last_action": "FAILED",
                    "last_error": str(result.error or "close failed"),
                }

        self._publish_close_result(outcome.position, result, runtime)
        self._record_latency_sample(runtime, result, outcome.completed_at)

        if result.success:
            runtime.state = "DONE"
            runtime.last_error = ""
            runtime.first_failure_at = None
            runtime.next_attempt_at = None
            runtime.degraded_alerted = False
            return

        runtime.last_error = str(result.error or "close failed")
        if self._is_non_retryable_close_error(runtime.last_error):
            runtime.state = "DONE"
            runtime.first_failure_at = None
            runtime.next_attempt_at = None
            runtime.degraded_alerted = False
            if row is not None and rows_by_token is not None:
                row["last_action"] = "SKIPPED"
                row["last_error"] = "NON_RETRYABLE_CLOSE_ERROR"
                rows_by_token[outcome.token_id] = row
            self._position_state[outcome.token_id] = {
                "last_action": "SKIPPED",
                "last_error": "NON_RETRYABLE_CLOSE_ERROR",
            }
            self._count_skip_reason("NON_RETRYABLE_CLOSE_ERROR")
            self._publish_log(
                f"Skip retries token={outcome.token_id}: non-retryable close error ({runtime.last_error})",
                level="warning",
            )
            return

        if runtime.first_failure_at is None:
            runtime.first_failure_at = outcome.completed_at

        runtime.next_attempt_at = outcome.completed_at + timedelta(
            seconds=float(self._retry_backoff_sec) * max(1, min(runtime.retry_count, 10))
        )
        failure_elapsed = (outcome.completed_at - runtime.first_failure_at).total_seconds()
        if failure_elapsed > self._degraded_alert_sec:
            if not runtime.degraded_alerted:
                runtime.degraded_alerted = True
                self._degraded_alert_count += 1
                self._publish_log(
                    (
                        f"DEGRADED ALERT token={outcome.token_id}: close retry > {self._degraded_alert_sec:.0f}s "
                        f"last_error={runtime.last_error}"
                    ),
                    level="warning",
                )
                self._publish_degraded_alert(outcome.token_id, runtime, outcome.position)
            runtime.state = "DEGRADED_ALERTED"
        else:
            runtime.state = "RETRY_PENDING"

        self._enqueue_pending_token(outcome.token_id)

    def _build_row(self, position: WalletPosition) -> dict[str, Any]:
        token_id = str(position.token_id)
        state = self._position_state.get(token_id, {})
        last_action = str(state.get("last_action", "NONE"))
        last_error = str(state.get("last_error", ""))

        current_price: float | None = None
        for raw_price in (position.best_bid, position.mark_price):
            if raw_price is None:
                continue
            try:
                parsed_price = float(raw_price)
            except (TypeError, ValueError):
                continue
            if parsed_price > 0:
                current_price = parsed_price
                break

        current_usdc = current_price * position.net_qty if current_price is not None else None
        pnl_abs = None
        pnl_pct = None
        will_trigger = "NO"

        with self._override_lock:
            override_threshold_pct = self._target_pct_overrides.get(token_id)
            if override_threshold_pct is None:
                effective_threshold_pct = float(self._target_pct)
                threshold_source = "global"
                has_override = False
            else:
                effective_threshold_pct = float(override_threshold_pct)
                threshold_source = "override"
                has_override = True

        if position.net_qty <= _DUST_QTY:
            will_trigger = "NO"
            last_action = "SKIPPED"
            last_error = "DUST"
            self._count_skip_reason(last_error)
            self._publish_log(
                f"Skip token={token_id}: DUST qty={position.net_qty}",
                level="warning",
            )
        elif position.cost_usdc <= 0:
            will_trigger = "NO"
            last_action = "SKIPPED"
            last_error = "COST_ZERO"
            self._count_skip_reason(last_error)
            self._publish_log(
                f"Skip token={token_id}: COST_ZERO cost={position.cost_usdc}",
                level="warning",
            )
        elif current_usdc is None:
            will_trigger = "NO"
            last_action = "SKIPPED"
            last_error = "QUOTE_MISSING"
            self._count_skip_reason(last_error)
            self._publish_log(
                f"Skip token={token_id}: QUOTE_MISSING",
                level="warning",
            )
        else:
            pnl_abs = current_usdc - position.cost_usdc
            pnl_pct = (current_usdc / position.cost_usdc - 1.0) * 100.0
            if pnl_pct >= effective_threshold_pct:
                runtime = self._token_runtime.get(token_id)
                sticky_non_retryable = (
                    runtime is not None
                    and runtime.state == "DONE"
                    and last_error == "NON_RETRYABLE_CLOSE_ERROR"
                )
                if sticky_non_retryable:
                    will_trigger = "NO"
                    last_action = "SKIPPED"
                elif self._allow_stale_quote_close or not self._is_row_stale(position):
                    will_trigger = "YES"
                    last_action = "TRIGGERED"
                    last_error = ""
                else:
                    will_trigger = "STALE"
                    last_action = "SKIPPED"
                    last_error = "STALE_QUOTE"
                    self._count_skip_reason(last_error)

        row: dict[str, Any] = {
            "token_id": token_id,
            "market": str(position.question or position.market_id or token_id),
            "market_id": position.market_id,
            "outcome": str(position.outcome or "-"),
            "qty": float(position.net_qty),
            "avg_entry": float(position.avg_entry_price),
            "cost_usdc": float(position.cost_usdc),
            "current_usdc": current_usdc,
            "quote_age_sec": position.quote_age_seconds,
            "pnl_abs_usdc": pnl_abs,
            "pnl_pct": pnl_pct,
            "threshold_pct": effective_threshold_pct,
            "base_threshold_pct": float(self._target_pct),
            "override_threshold_pct": override_threshold_pct,
            "threshold_source": threshold_source,
            "has_override": has_override,
            "will_trigger": will_trigger,
            "last_action": last_action,
            "last_error": last_error,
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "is_stale": self._is_row_stale(position),
            "runtime_state": "IDLE",
            "retry_count": 0,
            "pending_age_sec": None,
        }
        self._position_state[token_id] = {
            "last_action": str(row["last_action"]),
            "last_error": str(row["last_error"]),
        }
        return row

    def _is_row_stale(self, position: WalletPosition) -> bool:
        if bool(position.quote_is_stale):
            return True
        age = position.quote_age_seconds
        return age is not None and float(age) > _STALE_QUOTE_SECONDS

    def _apply_close_result(self, row: dict[str, Any], result: PositionCloseResult) -> dict[str, Any]:
        token_id = str(row.get("token_id", ""))
        if result.success:
            row["last_action"] = "CLOSED"
            row["last_error"] = ""
            self._close_success_count += 1
        else:
            row["last_action"] = "FAILED"
            row["last_error"] = str(result.error or "close failed")
            self._close_failure_count += 1
        row["updated_at"] = datetime.now(timezone.utc).isoformat()
        self._position_state[token_id] = {
            "last_action": str(row["last_action"]),
            "last_error": str(row["last_error"]),
        }
        return row

    def _apply_runtime_overlay(self, rows: list[dict[str, Any]]) -> None:
        now_utc = datetime.now(timezone.utc)
        for row in rows:
            token_id = str(row.get("token_id") or "").strip()
            runtime = self._token_runtime.get(token_id)
            if runtime is None:
                continue
            row["runtime_state"] = runtime.state
            row["retry_count"] = runtime.retry_count
            if runtime.t_detected is not None and runtime.state in {"TRIGGERED", "IN_FLIGHT", "RETRY_PENDING", "DEGRADED_ALERTED"}:
                row["pending_age_sec"] = max(0.0, (now_utc - runtime.t_detected).total_seconds())
            else:
                row["pending_age_sec"] = None

    def _record_latency_sample(self, runtime: _TokenRuntime, result: PositionCloseResult, now_utc: datetime) -> None:
        detected = runtime.t_detected
        if detected is None:
            return

        ack_dt = self._parse_iso_dt(result.t_submit_ack)
        first_fill_dt = self._parse_iso_dt(result.t_first_fill)
        full_fill_dt = self._parse_iso_dt(result.t_full_fill)

        ack_ms = (ack_dt - detected).total_seconds() * 1000.0 if ack_dt is not None else None
        first_fill_ms = (first_fill_dt - detected).total_seconds() * 1000.0 if first_fill_dt is not None else None
        full_fill_ms = (full_fill_dt - detected).total_seconds() * 1000.0 if full_fill_dt is not None else None

        cycle_key = runtime.idempotency_key or f"{runtime.token_id}:{runtime.cycle_id}"
        sample = self._latency_samples_by_cycle.get(cycle_key)
        if sample is None:
            sample = _LatencySample(
                recorded_at=detected,
                ack_ms=ack_ms,
                first_fill_ms=first_fill_ms,
                full_fill_ms=full_fill_ms,
                sla_b_hit=bool(ack_ms is not None and ack_ms <= 1000.0),
                # SLA C is completion SLA (detect -> full fill), not first partial fill.
                sla_c_hit=bool(full_fill_ms is not None and full_fill_ms <= 3000.0),
                stale_quote_used=bool(result.stale_quote_used),
            )
        else:
            if ack_ms is not None:
                sample.ack_ms = ack_ms if sample.ack_ms is None else min(sample.ack_ms, ack_ms)
            if first_fill_ms is not None:
                sample.first_fill_ms = (
                    first_fill_ms
                    if sample.first_fill_ms is None
                    else min(sample.first_fill_ms, first_fill_ms)
                )
            if full_fill_ms is not None:
                sample.full_fill_ms = (
                    full_fill_ms
                    if sample.full_fill_ms is None
                    else min(sample.full_fill_ms, full_fill_ms)
                )
            sample.stale_quote_used = sample.stale_quote_used or bool(result.stale_quote_used)

        sample.sla_b_hit = bool(sample.ack_ms is not None and sample.ack_ms <= 1000.0)
        sample.sla_c_hit = bool(sample.full_fill_ms is not None and sample.full_fill_ms <= 3000.0)
        self._latency_samples_by_cycle[cycle_key] = sample

        cutoff = now_utc - timedelta(seconds=max(_METRIC_WINDOWS_SEC))
        stale_cycle_keys = [
            key
            for key, value in self._latency_samples_by_cycle.items()
            if value.recorded_at < cutoff
        ]
        for stale_key in stale_cycle_keys:
            del self._latency_samples_by_cycle[stale_key]

    def _publish_metrics(self, cycle_elapsed_ms: float) -> None:
        now_utc = datetime.now(timezone.utc)
        windows_payload: dict[str, Any] = {}
        for window_sec in _METRIC_WINDOWS_SEC:
            windows_payload[f"w{window_sec}s"] = self._compute_window_metrics(now_utc, window_sec)

        stale_ratio = float(self._stale_trigger_count) / float(self._trigger_count) if self._trigger_count > 0 else 0.0

        metrics_payload: dict[str, Any] = {
            "tp_scan_cycle_ms": round(cycle_elapsed_ms, 2),
            "tp_trigger_count": self._trigger_count,
            "tp_close_success_count": self._close_success_count,
            "tp_close_failure_count": self._close_failure_count,
            "tp_skip_reason_count": dict(self._skip_reason_count),
            "pending_count": self._pending_runtime_count(),
            "max_pending_age_sec": self._max_pending_age_seconds(now_utc),
            "degraded_alert_count": self._degraded_alert_count,
            "stale_quote_trigger_ratio": stale_ratio,
            "latency_windows": windows_payload,
        }
        # This metric is emitted each scan cycle; keep it at debug to avoid
        # flooding terminal output while still available when needed.
        logger.debug("tp_position.metrics", **metrics_payload)

        bus = self._event_bus
        if bus is not None:
            bus.publish("TP_REALTIME_METRICS", metrics_payload)

    def _compute_window_metrics(self, now_utc: datetime, window_sec: int) -> dict[str, Any]:
        cutoff = now_utc - timedelta(seconds=window_sec)
        samples = [sample for sample in self._latency_samples_by_cycle.values() if sample.recorded_at >= cutoff]
        total = len(samples)
        ack_values = [float(sample.ack_ms) for sample in samples if sample.ack_ms is not None]
        first_fill_values = [float(sample.first_fill_ms) for sample in samples if sample.first_fill_ms is not None]
        full_fill_values = [float(sample.full_fill_ms) for sample in samples if sample.full_fill_ms is not None]

        sla_b_ratio = (sum(1 for sample in samples if sample.sla_b_hit) / total) if total > 0 else None
        sla_c_ratio = (sum(1 for sample in samples if sample.sla_c_hit) / total) if total > 0 else None

        return {
            "count": total,
            "detect_to_ack_ms": self._percentiles(ack_values),
            "detect_to_first_fill_ms": self._percentiles(first_fill_values),
            "detect_to_full_fill_ms": self._percentiles(full_fill_values),
            "sla_b_hit_ratio": sla_b_ratio,
            "sla_c_hit_ratio": sla_c_ratio,
        }

    @staticmethod
    def _percentiles(values: list[float]) -> dict[str, float | None]:
        if not values:
            return {"p50": None, "p95": None, "p99": None}
        sorted_values = sorted(values)
        return {
            "p50": PositionTakeProfitService._percentile(sorted_values, 0.50),
            "p95": PositionTakeProfitService._percentile(sorted_values, 0.95),
            "p99": PositionTakeProfitService._percentile(sorted_values, 0.99),
        }

    @staticmethod
    def _percentile(sorted_values: list[float], p: float) -> float:
        if len(sorted_values) == 1:
            return float(sorted_values[0])
        idx = (len(sorted_values) - 1) * p
        lo = int(idx)
        hi = min(lo + 1, len(sorted_values) - 1)
        frac = idx - lo
        return float(sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * frac)

    def _max_pending_age_seconds(self, now_utc: datetime) -> float:
        ages: list[float] = []
        for runtime in self._token_runtime.values():
            if runtime.t_detected is None:
                continue
            if runtime.state not in {"TRIGGERED", "IN_FLIGHT", "RETRY_PENDING", "DEGRADED_ALERTED"}:
                continue
            ages.append(max(0.0, (now_utc - runtime.t_detected).total_seconds()))
        return max(ages) if ages else 0.0

    def _pending_runtime_count(self) -> int:
        return sum(
            1
            for runtime in self._token_runtime.values()
            if runtime.state in {"TRIGGERED", "IN_FLIGHT", "RETRY_PENDING", "DEGRADED_ALERTED"}
        )

    def _publish_close_result(
        self,
        position: WalletPosition,
        result: PositionCloseResult,
        runtime: _TokenRuntime,
    ) -> None:
        bus = self._event_bus
        if bus is None:
            return
        bus.publish(
            "TP_POSITION_CLOSE_RESULT",
            {
                "token_id": position.token_id,
                "market": position.question or position.market_id or position.token_id,
                "market_id": position.market_id,
                "outcome": position.outcome,
                "success": result.success,
                "retry_count": runtime.retry_count,
                "order_id": result.order_id,
                "status": result.status,
                "fill_price": result.fill_price,
                "fill_size": result.fill_size,
                "error": result.error,
                "action": "CLOSE",
                "cycle_id": runtime.cycle_id,
                "idempotency_key": result.idempotency_key,
                "state": runtime.state,
                "t_detected": runtime.t_detected.isoformat() if runtime.t_detected is not None else None,
                "t_submit_ack": result.t_submit_ack,
                "t_first_fill": result.t_first_fill,
                "t_full_fill": result.t_full_fill,
                "stale_quote_used": bool(result.stale_quote_used),
                "pending_age_sec": self._max_pending_age_seconds(datetime.now(timezone.utc)),
            },
        )

    def _publish_triggered(self, position: WalletPosition, row: dict[str, Any], runtime: _TokenRuntime) -> None:
        bus = self._event_bus
        if bus is None:
            return
        bus.publish(
            "TP_POSITION_TRIGGERED",
            {
                "token_id": position.token_id,
                "market": position.question or position.market_id or position.token_id,
                "market_id": position.market_id,
                "outcome": position.outcome,
                "pnl_pct": row.get("pnl_pct"),
                "threshold_pct": row.get("threshold_pct"),
                "threshold_source": row.get("threshold_source"),
                "base_threshold_pct": row.get("base_threshold_pct"),
                "current_usdc": row.get("current_usdc"),
                "cost_usdc": row.get("cost_usdc"),
                "cycle_id": runtime.cycle_id,
                "idempotency_key": runtime.idempotency_key,
                "stale_quote_used": runtime.stale_quote_used,
                "t_detected": runtime.t_detected.isoformat() if runtime.t_detected is not None else None,
            },
        )

    def _publish_positions(self, rows: list[dict[str, Any]]) -> None:
        bus = self._event_bus
        if bus is None:
            return
        bus.publish("TP_POSITIONS_UPDATED", {"positions": rows})

    def _publish_engine_status(self, state: str, *, reason: str, extra: dict[str, Any] | None = None) -> None:
        bus = self._event_bus
        if bus is None:
            return
        payload: dict[str, Any] = {
            "state": str(state).upper(),
            "reason": str(reason),
            "running": state.upper() == "RUNNING",
            "scan_enabled": bool(self._scan_enabled),
            "pending_count": self._pending_runtime_count(),
            "max_pending_age_sec": self._max_pending_age_seconds(datetime.now(timezone.utc)),
            "degraded_alert_count": self._degraded_alert_count,
            "scheduler_round": self._scheduler_round,
        }
        if isinstance(extra, dict):
            payload.update(extra)
        bus.publish("TP_ENGINE_STATUS", payload)

    def _publish_degraded_alert(self, token_id: str, runtime: _TokenRuntime, position: WalletPosition) -> None:
        bus = self._event_bus
        if bus is None:
            return
        bus.publish(
            "TP_POSITION_DEGRADED",
            {
                "token_id": token_id,
                "market_id": position.market_id,
                "market": position.question or position.market_id or token_id,
                "state": runtime.state,
                "cycle_id": runtime.cycle_id,
                "idempotency_key": runtime.idempotency_key,
                "retry_count": runtime.retry_count,
                "first_failure_at": runtime.first_failure_at.isoformat() if runtime.first_failure_at is not None else None,
                "last_error": runtime.last_error,
                "alert_after_sec": self._degraded_alert_sec,
            },
        )

    def _publish_log(self, message: str, *, level: str = "info") -> None:
        bus = self._event_bus
        if bus is None:
            return
        bus.publish(
            "LOG_LINE",
            {
                "scope": "take_profit_position",
                "source": "position_take_profit_service",
                "level": level,
                "message": message,
            },
        )

    def _set_cancelling_token(self, token_id: str, value: bool, market_id: str | None = None) -> None:
        with self._tp_cancelling_lock:
            if value:
                self._tp_cancelling_tokens.add(token_id)
                if market_id:
                    self._tp_cancelling_market_ids.add(market_id)
            else:
                self._tp_cancelling_tokens.discard(token_id)
                if market_id:
                    self._tp_cancelling_market_ids.discard(market_id)
            if self._tp_cancelling_tokens:
                self._tp_cancelling_event.set()
            else:
                self._tp_cancelling_event.clear()

    def _clear_cancelling_tokens(self) -> None:
        with self._tp_cancelling_lock:
            self._tp_cancelling_tokens.clear()
            self._tp_cancelling_market_ids.clear()
            self._tp_cancelling_event.clear()

    def _count_skip_reason(self, reason: str) -> None:
        key = str(reason).strip().upper()
        if not key:
            return
        self._skip_reason_count[key] = self._skip_reason_count.get(key, 0) + 1

    @staticmethod
    def _is_non_retryable_close_error(error_text: str) -> bool:
        text = str(error_text or "").strip().lower()
        if not text:
            return False
        return ("orderbook" in text and "does not exist" in text) or (
            "order book" in text and "does not exist" in text
        )

    @staticmethod
    def _parse_iso_dt(value: str | None) -> datetime | None:
        if not value:
            return None
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    @staticmethod
    def _normalize_int(value: Any, *, default: int, minimum: int, maximum: int) -> int:
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            parsed = int(default)
        return max(minimum, min(parsed, maximum))

    @staticmethod
    def _normalize_float(value: Any, *, default: float, minimum: float, maximum: float) -> float:
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            parsed = float(default)
        return max(minimum, min(parsed, maximum))
