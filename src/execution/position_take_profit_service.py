from __future__ import annotations

import asyncio
from collections import deque
from datetime import datetime, timedelta, timezone
import math
from queue import Empty, Queue
import threading
import time
from typing import TYPE_CHECKING, Any

import structlog

from src.config import settings
from src.execution.close_coordinator import PositionCloseCoordinator
from src.execution.market_close_executor import MarketCloseExecutor, PositionCloseResult
from src.execution.position_take_profit.events_mixin import PositionTakeProfitEventsMixin
from src.execution.position_take_profit.metrics_mixin import PositionTakeProfitMetricsMixin
from src.execution.position_take_profit.rows_mixin import PositionTakeProfitRowsMixin
from src.execution.position_take_profit.tiers_mixin import PartialTpTiersMixin
from src.execution.position_take_profit import utils as _tp_utils
from src.execution.position_take_profit.models import (
    DEFAULT_TP_TIERS,
    ExecutionOutcome as _ExecutionOutcome,
    ExecutionRequest as _ExecutionRequest,
    LatencySample as _LatencySample,
    TokenRuntime as _TokenRuntime,
    TrailingTierConfig,
)
from src.execution.wallet_position_provider import WalletPosition, WalletPositionProvider
from src.gui.event_bus import AppEventBus

if TYPE_CHECKING:
    from src.execution.positions_api_provider import PositionsApiProvider

logger = structlog.get_logger()


class PositionTakeProfitService(
    PositionTakeProfitRowsMixin,
    PositionTakeProfitMetricsMixin,
    PositionTakeProfitEventsMixin,
    PartialTpTiersMixin,
):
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
        close_coordinator: PositionCloseCoordinator | None = None,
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
        self._close_coordinator = close_coordinator

        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._worker_stop_event = threading.Event()
        self._worker_thread: threading.Thread | None = None
        self._execution_queue: Queue[_ExecutionRequest] = Queue()
        self._execution_results: Queue[_ExecutionOutcome] = Queue()
        self._manual_trigger_queue: Queue[str] = Queue()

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

        self.__init_tiers__()
        # Tiers are enabled by default in runtime and config-only modes.
        self._tiers_active = True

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

    def trigger_close(self, token_id: str) -> bool:
        """Manually enqueue a position for immediate close via FOK→IOC→chunk.

        Thread-safe: posts to _manual_trigger_queue; actual enqueue happens on
        the service worker thread in _drain_manual_triggers().
        """
        token_key = str(token_id or "").strip()
        if not token_key:
            return False
        if token_key not in self._latest_positions_by_token:
            return False
        self._manual_trigger_queue.put(token_key)
        self._wake_event.set()
        return True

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

        if "tp_tiers" in data:
            try:
                self._parsed_tiers = self._load_tiers_from_payload(data)
                self._tiers_active = True
            except ValueError as exc:
                logger.warning("tp_position.invalid_tiers_config", error=str(exc))
                # Revert to defaults rather than keeping a partially-broken state
                self._parsed_tiers = list(DEFAULT_TP_TIERS)
                self._tiers_active = True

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
            
            acquired = True
            if self._close_coordinator:
                acquired = self._close_coordinator.try_acquire(request.token_id, request.position.market_id, "take_profit")

            try:
                if acquired:
                    result = self._execute_close(
                        request.position,
                        request.idempotency_key,
                        request.stale_quote_used,
                        override_qty=request.override_qty,
                    )
                else:
                    result = PositionCloseResult(
                        token_id=request.token_id,
                        success=False,
                        retry_count=0,
                        error="close coordinator busy",
                        idempotency_key=request.idempotency_key,
                        stale_quote_used=request.stale_quote_used,
                    )
            finally:
                if acquired and self._close_coordinator:
                    self._close_coordinator.release(request.token_id, request.position.market_id)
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

        self._drain_manual_triggers(rows_by_token, now_utc)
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

    def _drain_manual_triggers(self, rows_by_token: dict[str, Any], now_utc: datetime) -> None:
        """Process manual close requests posted by trigger_close() from the GUI thread."""
        while True:
            try:
                token_id = self._manual_trigger_queue.get_nowait()
            except Empty:
                break
            position = self._latest_positions_by_token.get(token_id)
            if position is None:
                continue
            row = rows_by_token.get(token_id, dict(self._position_state.get(token_id) or {}))
            self._enqueue_trigger(position, row, now_utc)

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

            if not self._has_executable_reference_price(position):
                runtime.state = "DONE"
                runtime.next_attempt_at = None
                runtime.last_error = "QUOTE_UNAVAILABLE"
                row["will_trigger"] = "NO"
                row["partial_close_qty"] = None
                row["last_action"] = "SKIPPED"
                row["last_error"] = "QUOTE_UNAVAILABLE"
                rows_by_token[token_id] = row
                self._position_state[token_id] = {
                    "last_action": "SKIPPED",
                    "last_error": "QUOTE_UNAVAILABLE",
                }
                self._count_skip_reason("QUOTE_UNAVAILABLE")
                self._publish_log(
                    f"Skip token={token_id}: QUOTE_UNAVAILABLE for close attempt",
                    level="warning",
                )
                continue

            row["last_action"] = "CLOSING"

            if async_dispatch:
                self._execution_queue.put(
                    _ExecutionRequest(
                        token_id=token_id,
                        cycle_id=runtime.cycle_id,
                        position=position,
                        idempotency_key=runtime.idempotency_key,
                        stale_quote_used=runtime.stale_quote_used,
                        override_qty=row.get("partial_close_qty"),
                    )
                )
                continue

            result = self._execute_close(
                position,
                runtime.idempotency_key,
                runtime.stale_quote_used,
                override_qty=row.get("partial_close_qty"),
            )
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
        override_qty: float | None = None,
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
                    override_qty=override_qty,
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
            tiers = self._parsed_tiers
            if self._tiers_have_override() and runtime.tier_index < len(tiers):
                runtime.tiers_done += 1
                runtime.tier_index += 1
                runtime.peak_pnl_pct = None if not runtime.trailing_active else runtime.peak_pnl_pct
                if runtime.tier_index < len(tiers):
                    runtime.trailing_active = isinstance(tiers[runtime.tier_index], TrailingTierConfig)
                else:
                    runtime.trailing_active = False
                runtime.state = "IDLE"
            else:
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
        return _tp_utils.is_non_retryable_close_error(error_text)

    @staticmethod
    def _has_executable_reference_price(position: WalletPosition) -> bool:
        for raw in (position.best_bid, position.mark_price, position.best_ask):
            if raw is None:
                continue
            try:
                value = float(raw)
            except (TypeError, ValueError):
                continue
            if math.isfinite(value) and value > 0:
                return True
        return False

    @staticmethod
    def _parse_iso_dt(value: str | None) -> datetime | None:
        return _tp_utils.parse_iso_dt(value)

    @staticmethod
    def _normalize_int(value: Any, *, default: int, minimum: int, maximum: int) -> int:
        return _tp_utils.normalize_int(
            value,
            default=default,
            minimum=minimum,
            maximum=maximum,
        )

    @staticmethod
    def _normalize_float(value: Any, *, default: float, minimum: float, maximum: float) -> float:
        return _tp_utils.normalize_float(
            value,
            default=default,
            minimum=minimum,
            maximum=maximum,
        )
