from __future__ import annotations

import asyncio
import threading
import time
from typing import Callable

import pytest

from src.execution.cancel_models import CancelAllResult
from src.execution.take_profit_monitor import TakeProfitMonitor
from src.gui.event_bus import AppEventBus


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

class _StaticDynamoReader:
    def __init__(self, balance: float = 100.0) -> None:
        self._balance = balance

    def get_account_balance_allowance(self) -> dict[str, float]:
        return {"account_balance": self._balance}


class _SuccessCLOBClient:
    async def cancel_all(self) -> CancelAllResult:
        return CancelAllResult(
            canceled=["ord-1", "ord-2"],
            not_canceled={},
            success=True,
        )


class _FailureCLOBClient:
    async def cancel_all(self) -> CancelAllResult:
        return CancelAllResult(
            canceled=[],
            not_canceled={"ord-1": "rejected"},
            success=False,
            error="cancel failed",
        )


def _wait_for(condition: Callable[[], bool], timeout: float = 2.0, interval: float = 0.01) -> bool:
    """Poll condition until True or timeout. Returns True if condition was met."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(interval)
    return False


# ---------------------------------------------------------------------------
# check_and_execute unit tests
# ---------------------------------------------------------------------------

def test_check_and_execute_initializes_baseline_without_trigger() -> None:
    monitor = TakeProfitMonitor(target_pct=10.0)

    result = asyncio.run(monitor.check_and_execute(100.0))

    assert result.triggered is False
    assert result.current_pnl_pct == pytest.approx(0.0)
    assert monitor.tp_baseline == pytest.approx(100.0)


def test_check_and_execute_triggers_and_resets_baseline_on_success() -> None:
    bus = AppEventBus()
    logs: list[dict] = []
    bus.subscribe("LOG_LINE", lambda payload: logs.append(payload))

    monitor = TakeProfitMonitor(
        clob_client=_SuccessCLOBClient(),
        target_pct=10.0,
        event_bus=bus,
    )
    monitor.reset_baseline(100.0)

    result = asyncio.run(monitor.check_and_execute(112.0))
    bus.drain()

    assert result.triggered is True
    assert result.canceled_count == 2
    assert result.error is None
    assert monitor.tp_baseline == pytest.approx(112.0)
    assert monitor.tp_cancelling_event.is_set() is False
    assert any("TAKE PROFIT triggered!" in str(item.get("message")) for item in logs)
    assert any("TAKE PROFIT complete." in str(item.get("message")) for item in logs)


def test_check_and_execute_keeps_baseline_on_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _no_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr("src.execution.take_profit_monitor.asyncio.sleep", _no_sleep)

    monitor = TakeProfitMonitor(
        clob_client=_FailureCLOBClient(),
        target_pct=10.0,
    )
    monitor.reset_baseline(100.0)

    result = asyncio.run(monitor.check_and_execute(120.0))

    assert result.triggered is True
    assert result.canceled_count == 0
    assert "Failed after" in str(result.error)
    assert monitor.tp_baseline == pytest.approx(100.0)
    assert monitor.tp_cancelling_event.is_set() is False


def test_tp_cancelling_event_is_set_during_cancel_and_cleared_after() -> None:
    checkpoints: dict[str, bool] = {"seen_set": False}
    monitor = TakeProfitMonitor(target_pct=10.0)

    class _AssertingCLOBClient:
        async def cancel_all(self) -> CancelAllResult:
            checkpoints["seen_set"] = monitor.tp_cancelling_event.is_set()
            await asyncio.sleep(0)
            return CancelAllResult(canceled=["ord-1"], not_canceled={}, success=True)

    monitor.set_clob_client(_AssertingCLOBClient())
    monitor.reset_baseline(100.0)

    result = asyncio.run(monitor.check_and_execute(115.0))

    assert result.triggered is True
    assert checkpoints["seen_set"] is True
    assert monitor.tp_cancelling_event.is_set() is False


def test_cancel_all_with_retry_recovers_after_transient_failures(monkeypatch: pytest.MonkeyPatch) -> None:
    class _FlakyCLOBClient:
        def __init__(self) -> None:
            self.calls = 0

        async def cancel_all(self) -> CancelAllResult:
            self.calls += 1
            if self.calls < 3:
                raise RuntimeError("transient")
            return CancelAllResult(canceled=["ord-9"], not_canceled={}, success=True)

    async def _no_sleep(_seconds: float) -> None:
        return None

    clob = _FlakyCLOBClient()
    monitor = TakeProfitMonitor(clob_client=clob, target_pct=10.0)
    monkeypatch.setattr("src.execution.take_profit_monitor.asyncio.sleep", _no_sleep)

    result = asyncio.run(monitor._cancel_all_with_retry())

    assert result.success is True
    assert result.canceled == ["ord-9"]
    assert clob.calls == 3


# ---------------------------------------------------------------------------
# MISSING-2: Partial cancel — not_canceled IDs must appear in GUI logs
# ---------------------------------------------------------------------------

def test_partial_cancel_logs_not_canceled_order_ids() -> None:
    bus = AppEventBus()
    logs: list[dict] = []
    bus.subscribe("LOG_LINE", lambda payload: logs.append(payload))

    class _PartialCLOBClient:
        async def cancel_all(self) -> CancelAllResult:
            return CancelAllResult(
                canceled=["ord-1"],
                not_canceled={"ord-2": "rejected", "ord-3": "timeout"},
                success=True,
            )

    monitor = TakeProfitMonitor(
        clob_client=_PartialCLOBClient(),
        target_pct=10.0,
        event_bus=bus,
    )
    monitor.reset_baseline(100.0)

    asyncio.run(monitor.check_and_execute(115.0))
    bus.drain()

    warning_messages = [
        item.get("message", "")
        for item in logs
        if item.get("level") == "warning"
    ]
    assert any("ord-2" in msg for msg in warning_messages), (
        "Expected not_canceled order ID 'ord-2' in warning logs"
    )
    assert any("ord-3" in msg for msg in warning_messages), (
        "Expected not_canceled order ID 'ord-3' in warning logs"
    )
    # Baseline still resets on partial success
    assert monitor.tp_baseline == pytest.approx(115.0)


# ---------------------------------------------------------------------------
# MISSING-1: Exception path in _monitor_loop — loop must continue after error
# ---------------------------------------------------------------------------

def test_monitor_loop_continues_after_check_and_execute_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """If check_and_execute raises, _monitor_loop catches it and keeps looping."""
    call_count = 0
    done_event = threading.Event()

    from src.execution.take_profit_monitor import TakeProfitResult

    async def _mock_check(self: TakeProfitMonitor, balance: float) -> TakeProfitResult:
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            raise RuntimeError("simulated first-call failure")
        done_event.set()
        return TakeProfitResult(
            triggered=False,
            current_pnl_pct=0.0,
            target_pct=10.0,
            baseline=balance,
            current_balance=balance,
        )

    monkeypatch.setattr(TakeProfitMonitor, "check_and_execute", _mock_check)
    monkeypatch.setattr("src.execution.take_profit_monitor.MONITOR_INTERVAL_SECONDS", 0.01)

    monitor = TakeProfitMonitor(
        dynamo_reader=_StaticDynamoReader(balance=100.0),
        target_pct=10.0,
    )

    monitor.set_enabled(True)
    reached = done_event.wait(timeout=2.0)
    monitor.set_enabled(False)

    assert reached, "Monitor loop did not continue after exception in check_and_execute"
    assert monitor.tp_cancelling_event.is_set() is False


# ---------------------------------------------------------------------------
# Thread lifecycle — FIX MISSING-3: replace time.sleep with deadline polling
# ---------------------------------------------------------------------------

def test_thread_lifecycle_start_stop(monkeypatch: pytest.MonkeyPatch) -> None:
    monitor = TakeProfitMonitor(
        clob_client=_SuccessCLOBClient(),
        dynamo_reader=_StaticDynamoReader(balance=100.0),
        target_pct=50.0,  # high threshold — no cancel fires during test
    )
    monkeypatch.setattr("src.execution.take_profit_monitor.MONITOR_INTERVAL_SECONDS", 0.05)

    monitor.set_enabled(True)

    # Poll instead of fixed sleep — avoids flakiness on slow CI
    thread = monitor._thread
    assert thread is not None
    assert _wait_for(lambda: thread.is_alive(), timeout=2.0), "Thread did not start in time"

    monitor.set_enabled(False)

    assert _wait_for(lambda: monitor._thread is None, timeout=3.0), "Thread did not stop in time"
    assert monitor.tp_cancelling_event.is_set() is False


# ---------------------------------------------------------------------------
# FIX ISSUE-3: First check fires immediately (baseline init within 1 cycle)
# ---------------------------------------------------------------------------

def test_first_balance_check_fires_before_interval_elapses() -> None:
    """Baseline must be initialized before the first 30s sleep completes."""
    first_check = threading.Event()

    class _SignallingDynamoReader:
        def get_account_balance_allowance(self) -> dict[str, float]:
            first_check.set()
            return {"account_balance": 500.0}

    import src.execution.take_profit_monitor as _mod
    original_interval = _mod.MONITOR_INTERVAL_SECONDS
    _mod.MONITOR_INTERVAL_SECONDS = 60.0  # very long — test must not rely on it

    monitor = TakeProfitMonitor(
        clob_client=_SuccessCLOBClient(),
        dynamo_reader=_SignallingDynamoReader(),
        target_pct=50.0,
    )

    try:
        monitor.set_enabled(True)
        fired = first_check.wait(timeout=2.0)
    finally:
        _mod.MONITOR_INTERVAL_SECONDS = original_interval
        monitor.set_enabled(False)

    assert fired, "First balance check did not fire before the 60s interval elapsed"
    assert monitor.tp_baseline == pytest.approx(500.0)
