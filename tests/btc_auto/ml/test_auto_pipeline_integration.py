from __future__ import annotations

from dataclasses import dataclass
from src.btc_auto.ml.auto_orchestrator import AutoMLOrchestrator, AutoMLPipelineError


@dataclass(slots=True)
class _AutoPipelineCfg:
    enabled: bool = True
    interval_hours: int = 1


@dataclass(slots=True)
class _MLCfg:
    auto_pipeline: _AutoPipelineCfg


@dataclass(slots=True)
class _Cfg:
    ml: _MLCfg


def _config() -> _Cfg:
    return _Cfg(ml=_MLCfg(auto_pipeline=_AutoPipelineCfg(enabled=True, interval_hours=1)))


def test_pipeline_success_emits_success_event() -> None:
    events: list[tuple[str, dict[str, object]]] = []
    cfg = _config()

    orchestrator = AutoMLOrchestrator(
        config_provider=lambda: cfg,
        event_publisher=lambda event, payload: events.append((event, payload)),
        logger=lambda _msg: None,
        is_session_running=lambda: True,
        is_ml_busy=lambda: False,
        run_pipeline=lambda progress, _should_abort: (progress("backtest", 1.0, "done"), {"ensemble_accuracy": 0.71})[1],
    )

    orchestrator.on_session_started()
    due = orchestrator.snapshot().next_run_at
    assert due is not None
    orchestrator.heartbeat(due)

    for _ in range(3000):
        if orchestrator.snapshot().last_run_status == "SUCCESS":
            break

    assert orchestrator.snapshot().last_run_status == "SUCCESS"
    assert any(event == "BTC_ML_AUTO_PROGRESS" for event, _ in events)
    assert any(event == "BTC_ML_AUTO_SUCCEEDED" for event, _ in events)


def test_pipeline_failure_emits_failed_event() -> None:
    events: list[tuple[str, dict[str, object]]] = []
    cfg = _config()

    orchestrator = AutoMLOrchestrator(
        config_provider=lambda: cfg,
        event_publisher=lambda event, payload: events.append((event, payload)),
        logger=lambda _msg: None,
        is_session_running=lambda: True,
        is_ml_busy=lambda: False,
        run_pipeline=lambda _progress, _should_abort: (_ for _ in ()).throw(RuntimeError("backtest failed")),
    )

    orchestrator.on_session_started()
    due = orchestrator.snapshot().next_run_at
    assert due is not None
    orchestrator.heartbeat(due)

    for _ in range(3000):
        if orchestrator.snapshot().last_run_status == "FAILED":
            break

    assert orchestrator.snapshot().last_run_status == "FAILED"
    assert any(event == "BTC_ML_AUTO_FAILED" for event, _ in events)


def test_backtest_fail_path_emits_phase() -> None:
    events: list[tuple[str, dict[str, object]]] = []
    cfg = _config()

    orchestrator = AutoMLOrchestrator(
        config_provider=lambda: cfg,
        event_publisher=lambda event, payload: events.append((event, payload)),
        logger=lambda _msg: None,
        is_session_running=lambda: True,
        is_ml_busy=lambda: False,
        run_pipeline=lambda _progress, _should_abort: (_ for _ in ()).throw(
            AutoMLPipelineError("backtest", "backtest failed")
        ),
    )

    orchestrator.on_session_started()
    due = orchestrator.snapshot().next_run_at
    assert due is not None
    orchestrator.heartbeat(due)

    for _ in range(3000):
        if orchestrator.snapshot().last_run_status == "FAILED":
            break

    fail_events = [payload for event, payload in events if event == "BTC_ML_AUTO_FAILED"]
    assert fail_events
    assert fail_events[-1].get("phase") == "backtest"


def test_train_fail_path_emits_phase() -> None:
    events: list[tuple[str, dict[str, object]]] = []
    cfg = _config()

    orchestrator = AutoMLOrchestrator(
        config_provider=lambda: cfg,
        event_publisher=lambda event, payload: events.append((event, payload)),
        logger=lambda _msg: None,
        is_session_running=lambda: True,
        is_ml_busy=lambda: False,
        run_pipeline=lambda _progress, _should_abort: (_ for _ in ()).throw(
            AutoMLPipelineError("train", "train failed")
        ),
    )

    orchestrator.on_session_started()
    due = orchestrator.snapshot().next_run_at
    assert due is not None
    orchestrator.heartbeat(due)

    for _ in range(3000):
        if orchestrator.snapshot().last_run_status == "FAILED":
            break

    fail_events = [payload for event, payload in events if event == "BTC_ML_AUTO_FAILED"]
    assert fail_events
    assert fail_events[-1].get("phase") == "train"


def test_reload_fail_path_emits_phase() -> None:
    events: list[tuple[str, dict[str, object]]] = []
    cfg = _config()

    orchestrator = AutoMLOrchestrator(
        config_provider=lambda: cfg,
        event_publisher=lambda event, payload: events.append((event, payload)),
        logger=lambda _msg: None,
        is_session_running=lambda: True,
        is_ml_busy=lambda: False,
        run_pipeline=lambda _progress, _should_abort: (_ for _ in ()).throw(
            AutoMLPipelineError("reload", "reload failed")
        ),
    )

    orchestrator.on_session_started()
    due = orchestrator.snapshot().next_run_at
    assert due is not None
    orchestrator.heartbeat(due)

    for _ in range(3000):
        if orchestrator.snapshot().last_run_status == "FAILED":
            break

    fail_events = [payload for event, payload in events if event == "BTC_ML_AUTO_FAILED"]
    assert fail_events
    assert fail_events[-1].get("phase") == "reload"


def test_busy_slot_skips_when_external_ml_busy() -> None:
    cfg = _config()
    logs: list[str] = []

    orchestrator = AutoMLOrchestrator(
        config_provider=lambda: cfg,
        event_publisher=lambda _event, _payload: None,
        logger=lambda msg: logs.append(msg),
        is_session_running=lambda: True,
        is_ml_busy=lambda: True,
        run_pipeline=lambda _progress, _should_abort: {"ok": True},
    )

    orchestrator.on_session_started()
    due = orchestrator.snapshot().next_run_at
    assert due is not None
    orchestrator.heartbeat(due)

    snap = orchestrator.snapshot()
    assert snap.last_run_status == "SKIPPED_BUSY"
    assert snap.next_run_at is not None
    assert any("slot skipped" in msg for msg in logs)
