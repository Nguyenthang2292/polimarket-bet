from __future__ import annotations

import asyncio
from dataclasses import dataclass

import pytest
from rich.console import Console

from src.multi_agent.local_debug import _run_logs_only
from src.multi_agent.debug_runtime import LocalDebugApp

from .mock_orchestrator import MockOrchestrator


@dataclass
class _EnsembleConfig:
    execution_enabled: bool = False


@dataclass
class _Config:
    ensemble: _EnsembleConfig


@pytest.mark.asyncio
async def test_local_debug_app_start_stop_clean(monkeypatch: pytest.MonkeyPatch) -> None:
    orch = MockOrchestrator(["sniper"])
    app = LocalDebugApp(
        orchestrator=orch,
        config=_Config(ensemble=_EnsembleConfig(execution_enabled=False)),
        config_path="cfg.yaml",
        log_level="INFO",
        refresh_ms=250,
    )
    monkeypatch.setattr(app, "_start_keyboard_thread", lambda: None)

    async def _request_quit() -> None:
        await asyncio.sleep(0.1)
        await app._command_queue.put("quit")

    quit_task = asyncio.create_task(_request_quit())
    await app.run()
    await quit_task
    assert orch._started is True
    assert orch._stopped is True


@pytest.mark.asyncio
async def test_logs_only_runner_start_stop_clean() -> None:
    orch = MockOrchestrator(["sniper"])
    stop_event = asyncio.Event()

    async def _request_stop() -> None:
        await asyncio.sleep(0.05)
        stop_event.set()

    stop_task = asyncio.create_task(_request_stop())
    await _run_logs_only(
        orchestrator=orch,
        stop_event=stop_event,
        config_path="cfg.yaml",
        log_level="INFO",
        logs_scope="app",
        logs_detail="summary",
    )
    await stop_task
    assert orch._started is True
    assert orch._stopped is True


@pytest.mark.asyncio
async def test_force_evaluate_updates_signals_snapshot() -> None:
    orch = MockOrchestrator(["sniper"])
    app = LocalDebugApp(
        orchestrator=orch,
        config=_Config(ensemble=_EnsembleConfig(execution_enabled=False)),
        config_path="cfg.yaml",
        log_level="INFO",
    )
    await app._handle_command("force_eval:1")
    app._capture_recent_runtime_events()
    snapshot = app._recorder.snapshot()
    assert snapshot["signals"]


def test_threshold_and_dry_run_visible_in_render_output() -> None:
    orch = MockOrchestrator(["sniper"])
    app = LocalDebugApp(
        orchestrator=orch,
        config=_Config(ensemble=_EnsembleConfig(execution_enabled=False)),
        config_path="cfg.yaml",
        log_level="INFO",
    )
    app._recorder.record_threshold(
        {"market_id": "m1", "check": "consensus_check", "result": "BLOCK", "detail": "votes=2"}
    )
    app._recorder.record_execution({"event": "execution_dry_run", "market_id": "m1"})
    renderable = app._renderer.render(
        config_path="cfg.yaml",
        uptime_seconds=1.0,
        log_level="INFO",
        execution_enabled=False,
        status=orch.get_status(),
        snapshot=app._recorder.snapshot(),
        filter_state=app._filter_state,
        key_map=app._agent_key_map(),
        last_action=None,
    )
    console = Console(record=True, width=140)
    console.print(renderable)
    output = console.export_text()
    assert "BLOCK" in output
    assert "DRY_RUN" in output
