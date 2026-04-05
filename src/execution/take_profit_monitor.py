from __future__ import annotations

import asyncio
import threading
from dataclasses import dataclass
from typing import Any, Protocol

import structlog

from src.execution.cancel_models import CancelAllResult

# Re-export so existing callers that import CancelAllResult from here still work.
__all__ = ["CancelAllResult", "TakeProfitResult", "TakeProfitMonitor"]

logger = structlog.get_logger()

MAX_CANCEL_RETRIES = 3
MONITOR_INTERVAL_SECONDS = 30.0


class CLOBClientLike(Protocol):
    async def cancel_all(self) -> CancelAllResult: ...


class DynamoReaderLike(Protocol):
    def get_account_balance_allowance(self) -> dict[str, Any] | None: ...


@dataclass
class TakeProfitResult:
    triggered: bool
    current_pnl_pct: float
    target_pct: float
    baseline: float
    current_balance: float
    canceled_count: int = 0
    failed_count: int = 0
    error: str | None = None


class TakeProfitMonitor:
    """Background account-level take-profit monitor.

    Runs as an independent daemon thread (start/stop via set_enabled).
    Checks account balance every MONITOR_INTERVAL_SECONDS and cancels all
    open orders (including manually-placed ones) when PnL% >= target_pct.

    Thread safety:
    - _tp_cancelling (threading.Event) is shared with LiveTradingRuntime so
      run_cycle() can skip execution while cancel_all is in flight.
    - _tp_cancelling is always cleared in a finally block inside
      check_and_execute, guaranteeing release even on unexpected errors.
    - _stop_thread only clears _tp_cancelling after the thread is confirmed
      dead to avoid premature release during an in-flight cancel.
    """

    def __init__(
        self,
        *,
        clob_client: CLOBClientLike | None = None,
        dynamo_reader: DynamoReaderLike | None = None,
        enabled: bool = False,
        target_pct: float = 10.0,
        event_bus: Any | None = None,
    ) -> None:
        self._clob_client = clob_client
        self._dynamo_reader = dynamo_reader
        self._enabled = False
        self._target_pct = max(0.1, float(target_pct))
        self._tp_baseline: float | None = None
        self._event_bus = event_bus

        self._tp_cancelling = threading.Event()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

        if enabled:
            self.set_enabled(True)

    # ------------------------------------------------------------------ #
    #  Public interface
    # ------------------------------------------------------------------ #

    @property
    def tp_cancelling_event(self) -> threading.Event:
        """Shared Event injected into LiveTradingRuntime as a cycle guard."""
        return self._tp_cancelling

    @property
    def is_enabled(self) -> bool:
        return self._enabled

    @property
    def target_pct(self) -> float:
        return self._target_pct

    @property
    def tp_baseline(self) -> float | None:
        return self._tp_baseline

    def set_enabled(self, value: bool) -> None:
        self._enabled = bool(value)
        logger.info("take_profit.enabled_changed", enabled=self._enabled)
        if self._enabled:
            self._start_thread()
            return
        self._stop_thread()

    def set_target_pct(self, value: float) -> None:
        self._target_pct = max(0.1, float(value))

    def set_clob_client(self, clob_client: CLOBClientLike) -> None:
        self._clob_client = clob_client

    def set_dynamo_reader(self, dynamo_reader: DynamoReaderLike) -> None:
        self._dynamo_reader = dynamo_reader

    def reset_baseline(self, balance: float | None = None) -> None:
        self._tp_baseline = balance

    # ------------------------------------------------------------------ #
    #  Thread lifecycle
    # ------------------------------------------------------------------ #

    def _start_thread(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._monitor_loop,
            daemon=True,
            name="take-profit-monitor",
        )
        self._thread.start()
        logger.info("take_profit.thread_started")

    def _stop_thread(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            # FIX CRITICAL-2: join timeout raised to 15s (> max cancel retry
            # window: 3 retries × backoff 1s+2s + HTTP call overhead).
            # Only clear _tp_cancelling once the thread is confirmed dead.
            # If it's still alive after 15s the finally block in
            # check_and_execute will clear the flag when cancel finishes.
            self._thread.join(timeout=15)
            if not self._thread.is_alive():
                self._tp_cancelling.clear()
        self._thread = None
        logger.info("take_profit.thread_stopped")

    def _monitor_loop(self) -> None:
        """Background loop — runs first check immediately, then every 30s.

        FIX CRITICAL-1: uses new_event_loop()/run_until_complete()/close()
        instead of asyncio.run() to avoid RuntimeError when called from a
        context that already owns a running event loop (e.g. pytest-asyncio).

        FIX ISSUE-3: balance fetch and baseline init happen on the first
        iteration before any sleep, so the GUI shows a baseline instantly
        and the monitor can trigger within the first 30-second window.
        """
        logger.info("take_profit.monitor_loop_started")
        while not self._stop_event.is_set():
            balance = self._get_balance()
            if balance is not None:
                loop = asyncio.new_event_loop()
                try:
                    loop.run_until_complete(self.check_and_execute(balance))
                except Exception as exc:
                    logger.warning("take_profit.monitor_loop_error", error=str(exc))
                finally:
                    loop.close()
            self._stop_event.wait(timeout=MONITOR_INTERVAL_SECONDS)
        logger.info("take_profit.monitor_loop_stopped")

    # ------------------------------------------------------------------ #
    #  Balance fetch
    # ------------------------------------------------------------------ #

    def _get_balance(self) -> float | None:
        if self._dynamo_reader is None:
            return None
        try:
            info = self._dynamo_reader.get_account_balance_allowance()
            if isinstance(info, dict):
                raw = info.get("account_balance")
                return float(raw) if raw is not None else None
        except Exception as exc:
            logger.warning("take_profit.balance_fetch_failed", error=str(exc))
        return None

    # ------------------------------------------------------------------ #
    #  Core logic
    # ------------------------------------------------------------------ #

    async def check_and_execute(self, current_balance: float) -> TakeProfitResult:
        """Check PnL and cancel all orders if threshold is reached.

        Never raises — all errors are caught and logged internally.
        _tp_cancelling is always cleared in the finally block.
        """
        baseline = self._tp_baseline
        if baseline is None:
            baseline = current_balance
            self._tp_baseline = current_balance
            logger.info("take_profit.baseline_initialized", baseline=current_balance)

        pnl_pct = ((current_balance - baseline) / baseline * 100.0) if baseline > 0 else 0.0

        base_result = TakeProfitResult(
            triggered=False,
            current_pnl_pct=pnl_pct,
            target_pct=self._target_pct,
            baseline=baseline,
            current_balance=current_balance,
        )
        if pnl_pct < self._target_pct:
            return base_result

        logger.info(
            "take_profit.threshold_reached",
            current_balance=current_balance,
            baseline=baseline,
            pnl_pct=pnl_pct,
            target_pct=self._target_pct,
        )
        self._publish_log(
            f"TAKE PROFIT triggered! PnL={pnl_pct:.2f}% >= target={self._target_pct:.1f}%. "
            "Cancelling all open orders...",
            level="info",
        )

        self._tp_cancelling.set()
        cancel_result = CancelAllResult(
            canceled=[],
            not_canceled={},
            success=False,
            error="take profit execution did not complete",
        )
        try:
            cancel_result = await self._cancel_all_with_retry()
            if cancel_result.success:
                self._tp_baseline = current_balance
                # FIX ISSUE-2: log not_canceled order IDs explicitly.
                if cancel_result.not_canceled:
                    not_canceled_ids = list(cancel_result.not_canceled.keys())
                    self._publish_log(
                        f"TAKE PROFIT partial: {len(not_canceled_ids)} orders NOT canceled: "
                        f"{not_canceled_ids}. Baseline reset anyway.",
                        level="warning",
                    )
                    logger.warning(
                        "take_profit.partial_cancel",
                        not_canceled_ids=not_canceled_ids,
                        not_canceled_count=len(not_canceled_ids),
                    )
                self._publish_log(
                    f"TAKE PROFIT complete. Canceled {len(cancel_result.canceled)} orders. "
                    f"New baseline: {current_balance:.2f} USDC. Resuming scan...",
                    level="info",
                )
                logger.info(
                    "take_profit.executed",
                    canceled=len(cancel_result.canceled),
                    not_canceled=len(cancel_result.not_canceled),
                    new_baseline=current_balance,
                )
            else:
                self._publish_log(
                    f"TAKE PROFIT: cancel_all failed after {MAX_CANCEL_RETRIES} retries. "
                    f"Error: {cancel_result.error}. Baseline NOT reset.",
                    level="warning",
                )
                logger.warning("take_profit.cancel_failed", error=cancel_result.error)
        except Exception as exc:
            cancel_result = CancelAllResult(
                canceled=[],
                not_canceled={},
                success=False,
                error=str(exc),
            )
            logger.warning("take_profit.execute_failed", error=str(exc))
            self._publish_log(
                f"TAKE PROFIT failed with unexpected error: {exc}. Baseline NOT reset.",
                level="warning",
            )
        finally:
            self._tp_cancelling.clear()

        return TakeProfitResult(
            triggered=True,
            current_pnl_pct=pnl_pct,
            target_pct=self._target_pct,
            baseline=baseline,
            current_balance=current_balance,
            canceled_count=len(cancel_result.canceled),
            failed_count=len(cancel_result.not_canceled),
            error=cancel_result.error,
        )

    async def _cancel_all_with_retry(self) -> CancelAllResult:
        if self._clob_client is None:
            return CancelAllResult(
                canceled=[],
                not_canceled={},
                success=False,
                error="CLOBClient not configured",
            )

        last_error: str | None = None
        for attempt in range(1, MAX_CANCEL_RETRIES + 1):
            try:
                result = await self._clob_client.cancel_all()
                if result.success:
                    return result
                last_error = result.error or "cancel_all returned failure"
                logger.warning("take_profit.cancel_retry", attempt=attempt, error=last_error)
            except Exception as exc:
                last_error = str(exc)
                logger.warning("take_profit.cancel_exception", attempt=attempt, error=last_error)
            if attempt < MAX_CANCEL_RETRIES:
                await asyncio.sleep(1.0 * attempt)

        return CancelAllResult(
            canceled=[],
            not_canceled={},
            success=False,
            error=f"Failed after {MAX_CANCEL_RETRIES} retries: {last_error}",
        )

    def _publish_log(self, message: str, level: str = "info") -> None:
        if self._event_bus is None:
            return
        try:
            self._event_bus.publish(
                "LOG_LINE",
                {
                    "level": level,
                    "message": message,
                    "scope": "take_profit",
                    "source": "take_profit_monitor",
                },
            )
        except Exception:
            return
