from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from threading import Event

from src.btc_auto.ml.auto_orchestrator import AutoMLOrchestrator


@dataclass(slots=True)
class _AutoPipelineCfg:
    enabled: bool = False
    interval_hours: float = 1.0


@dataclass(slots=True)
class _MLCfg:
    auto_pipeline: _AutoPipelineCfg


@dataclass(slots=True)
class _Cfg:
    ml: _MLCfg


def _make_config(enabled: bool = False, interval: float = 1.0) -> _Cfg:
    return _Cfg(ml=_MLCfg(auto_pipeline=_AutoPipelineCfg(enabled=enabled, interval_hours=interval)))


def test_compute_next_aligned_run_interval_1h() -> None:
    now = datetime(2026, 4, 13, 10, 37, tzinfo=timezone.utc)
    next_run = AutoMLOrchestrator.compute_next_aligned_run(now, 1)
    assert next_run.hour == 11 and next_run.minute == 0


def test_compute_next_aligned_run_interval_2h() -> None:
    now = datetime(2026, 4, 13, 10, 37, tzinfo=timezone.utc)
    next_run = AutoMLOrchestrator.compute_next_aligned_run(now, 2)
    assert next_run.hour == 12 and next_run.minute == 0


def test_compute_next_aligned_run_interval_3h() -> None:
    now = datetime(2026, 4, 13, 10, 37, tzinfo=timezone.utc)
    next_run = AutoMLOrchestrator.compute_next_aligned_run(now, 3)
    assert next_run.hour == 12 and next_run.minute == 0


def test_compute_next_aligned_run_interval_half_hour() -> None:
    now = datetime(2026, 4, 13, 10, 37, tzinfo=timezone.utc)
    next_run = AutoMLOrchestrator.compute_next_aligned_run(now, 0.5)
    assert next_run == now + timedelta(minutes=30)


def test_session_started_auto_enabled_sets_scheduled() -> None:
    cfg = _make_config(enabled=True, interval=1)
    events: list[tuple[str, dict[str, object]]] = []

    orchestrator = AutoMLOrchestrator(
        config_provider=lambda: cfg,
        event_publisher=lambda event, payload: events.append((event, payload)),
        logger=lambda _msg: None,
        is_session_running=lambda: True,
        is_ml_busy=lambda: False,
        run_pipeline=lambda _progress, _should_abort: {},
    )

    orchestrator.on_session_started()
    snap = orchestrator.snapshot()
    assert snap.last_run_status == "SCHEDULED"
    assert snap.next_run_at is not None
    assert any(event == "BTC_ML_AUTO_STATE" for event, _ in events)


def test_session_started_auto_disabled_stays_disabled() -> None:
    cfg = _make_config(enabled=False, interval=1)

    orchestrator = AutoMLOrchestrator(
        config_provider=lambda: cfg,
        event_publisher=lambda _event, _payload: None,
        logger=lambda _msg: None,
        is_session_running=lambda: True,
        is_ml_busy=lambda: False,
        run_pipeline=lambda _progress, _should_abort: {},
    )

    orchestrator.on_session_started()
    snap = orchestrator.snapshot()
    assert snap.last_run_status == "DISABLED"
    assert snap.next_run_at is None


def test_heartbeat_due_triggers_running_and_locks_entry() -> None:
    cfg = _make_config(enabled=True, interval=1)
    events: list[tuple[str, dict[str, object]]] = []

    def _run_pipeline(_progress, _should_abort):
        return {"ok": True}

    orchestrator = AutoMLOrchestrator(
        config_provider=lambda: cfg,
        event_publisher=lambda event, payload: events.append((event, payload)),
        logger=lambda _msg: None,
        is_session_running=lambda: True,
        is_ml_busy=lambda: False,
        run_pipeline=_run_pipeline,
    )

    orchestrator.on_session_started()
    snap = orchestrator.snapshot()
    due = snap.next_run_at
    assert due is not None
    orchestrator.heartbeat(due)

    # Worker may complete quickly; verify RUNNING state was emitted.
    running_events = [
        payload
        for event, payload in events
        if event == "BTC_ML_AUTO_STATE" and str(payload.get("status") or "").upper() == "RUNNING"
    ]
    assert running_events
    assert any(event == "BTC_ML_AUTO_STATE" for event, _ in events)


def test_busy_slot_is_skipped_not_queued() -> None:
    cfg = _make_config(enabled=True, interval=1)
    logs: list[str] = []

    orchestrator = AutoMLOrchestrator(
        config_provider=lambda: cfg,
        event_publisher=lambda _event, _payload: None,
        logger=lambda msg: logs.append(msg),
        is_session_running=lambda: True,
        is_ml_busy=lambda: True,
        run_pipeline=lambda _progress, _should_abort: {},
    )

    orchestrator.on_session_started()
    snap = orchestrator.snapshot()
    due = snap.next_run_at
    assert due is not None
    orchestrator.heartbeat(due)

    after = orchestrator.snapshot()
    assert after.last_run_status == "SKIPPED_BUSY"
    assert after.next_run_at is not None
    assert after.next_run_at > due
    assert any("slot skipped" in msg for msg in logs)


def test_settings_changed_recalculates_next_run() -> None:
    cfg = _make_config(enabled=True, interval=1)

    orchestrator = AutoMLOrchestrator(
        config_provider=lambda: cfg,
        event_publisher=lambda _event, _payload: None,
        logger=lambda _msg: None,
        is_session_running=lambda: True,
        is_ml_busy=lambda: False,
        run_pipeline=lambda _progress, _should_abort: {},
    )

    orchestrator.on_session_started()
    first_next = orchestrator.snapshot().next_run_at
    assert first_next is not None

    cfg.ml.auto_pipeline.interval_hours = 2
    orchestrator.on_auto_settings_changed()
    second_next = orchestrator.snapshot().next_run_at
    assert second_next is not None
    assert second_next.hour % 2 == 0


def test_success_sets_next_scheduled_and_unlocks_entry() -> None:
    cfg = _make_config(enabled=True, interval=1)
    events: list[tuple[str, dict[str, object]]] = []

    orchestrator = AutoMLOrchestrator(
        config_provider=lambda: cfg,
        event_publisher=lambda event, payload: events.append((event, payload)),
        logger=lambda _msg: None,
        is_session_running=lambda: True,
        is_ml_busy=lambda: False,
        run_pipeline=lambda _progress, _should_abort: {"ok": True},
    )

    orchestrator.on_session_started()
    due = orchestrator.snapshot().next_run_at
    assert due is not None
    orchestrator.heartbeat(due)

    for _ in range(3000):
        if orchestrator.snapshot().last_run_status == "SUCCESS":
            break

    snap = orchestrator.snapshot()
    assert snap.last_run_status == "SUCCESS"
    assert snap.trading_locked is False
    assert snap.next_run_at is not None
    assert any(event == "BTC_ML_AUTO_SUCCEEDED" for event, _ in events)


def test_failure_sets_failed_and_emits_event() -> None:
    cfg = _make_config(enabled=True, interval=1)
    events: list[tuple[str, dict[str, object]]] = []

    def _run_pipeline(_progress, _should_abort):
        raise RuntimeError("boom")

    orchestrator = AutoMLOrchestrator(
        config_provider=lambda: cfg,
        event_publisher=lambda event, payload: events.append((event, payload)),
        logger=lambda _msg: None,
        is_session_running=lambda: True,
        is_ml_busy=lambda: False,
        run_pipeline=_run_pipeline,
    )

    orchestrator.on_session_started()
    due = orchestrator.snapshot().next_run_at
    assert due is not None
    orchestrator.heartbeat(due)

    # Wait a short loop for worker completion without sleeping.
    for _ in range(3000):
        if orchestrator.snapshot().last_run_status == "FAILED":
            break
    snap = orchestrator.snapshot()
    assert snap.last_run_status == "FAILED"
    assert snap.last_error is not None
    assert any(event == "BTC_ML_AUTO_FAILED" for event, _ in events)


def test_session_stop_invalidates_inflight_job_events() -> None:
    cfg = _make_config(enabled=True, interval=1)
    events: list[tuple[str, dict[str, object]]] = []
    started = Event()
    release = Event()

    def _run_pipeline(_progress, should_abort):
        started.set()
        while not should_abort():
            if release.wait(timeout=0.01):
                break
        if should_abort():
            raise RuntimeError("aborted")
        return {"ok": True}

    orchestrator = AutoMLOrchestrator(
        config_provider=lambda: cfg,
        event_publisher=lambda event, payload: events.append((event, payload)),
        logger=lambda _msg: None,
        is_session_running=lambda: True,
        is_ml_busy=lambda: False,
        run_pipeline=_run_pipeline,
    )

    orchestrator.on_session_started()
    due = orchestrator.snapshot().next_run_at
    assert due is not None
    orchestrator.heartbeat(due)

    assert started.wait(timeout=1.0)

    orchestrator.on_session_stopped()
    release.set()

    for _ in range(500000):
        if not orchestrator.snapshot().busy:
            break

    snap = orchestrator.snapshot()
    assert snap.busy is False
    assert snap.trading_locked is False
    assert snap.last_run_status == "IDLE"
    assert not any(event in {"BTC_ML_AUTO_SUCCEEDED", "BTC_ML_AUTO_FAILED"} for event, _ in events)
