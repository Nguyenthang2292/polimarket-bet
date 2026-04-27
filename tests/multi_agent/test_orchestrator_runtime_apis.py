from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from src.multi_agent import orchestrator as orchestrator_module

from src.multi_agent.base_agent import BaseAgent
from src.multi_agent.models import AgentRuntimeConfig, AgentSignal, MultiAgentConfig, SignalDirection


class _NoopSignalRepo:
    async def save_signal(self, agent_name: str, signal: Any) -> None: ...
    async def save_consensus(self, decision: Any) -> None: ...


class _FakeWalletCopyRepository:
    def list_all_wallet_profiles(self) -> list[Any]:
        return []

    def get_recent_trades_for_wallet(self, wallet_address: str, *, within_minutes: int) -> list[Any]:
        return []


class _SleepyAgent(BaseAgent):
    """Agent that sleeps indefinitely — safe for pause/resume tests."""

    async def evaluate(self) -> AgentSignal | None:
        await asyncio.sleep(3600)
        return None


class _FakeOpenPositionsProvider:
    def __init__(self, rows: list[Any], *, last_sync_error: str | None = None) -> None:
        self._rows = rows
        self.last_sync_error = last_sync_error

    def sync_positions(self) -> list[Any]:
        return list(self._rows)


def _minimal_config(enabled_agent: str = "sniper") -> MultiAgentConfig:
    base = MultiAgentConfig.from_mapping({})
    raw: dict[str, dict[str, object]] = {}
    for name, cfg in base.agents.items():
        raw[name] = {
            "enabled": name == enabled_agent,
            "interval_seconds": cfg.interval_seconds,
            "budget_limit": cfg.budget_limit,
            "signal_ttl_seconds": cfg.signal_ttl_seconds,
            "reuse": cfg.reuse,
        }
    return MultiAgentConfig.from_mapping({"agents": raw})


def _make_orchestrator(monkeypatch, enabled_agent: str = "sniper") -> orchestrator_module.AgentOrchestrator:
    monkeypatch.setattr(orchestrator_module, "WalletCopyRepository", _FakeWalletCopyRepository)

    def _fake_factory(name: str, cfg: AgentRuntimeConfig) -> BaseAgent:
        return _SleepyAgent(name=name, interval=0.01, config=cfg)

    orch = orchestrator_module.AgentOrchestrator(
        _minimal_config(enabled_agent),
        agent_factory=_fake_factory,
        signal_repo=_NoopSignalRepo(),  # type: ignore[arg-type]
    )
    return orch


# ---------------------------------------------------------------------------
# pause_agent / resume_agent
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_pause_agent_cancels_task(monkeypatch) -> None:
    orch = _make_orchestrator(monkeypatch, "sniper")
    await orch.start()
    try:
        assert orch.pause_agent("sniper") is True
        task = orch._agent_tasks.get("sniper")
        assert task is None  # removed from active tasks
        assert "sniper" in orch._paused_agents
    finally:
        await orch.stop()


@pytest.mark.asyncio
async def test_pause_agent_returns_false_for_unknown_name(monkeypatch) -> None:
    orch = _make_orchestrator(monkeypatch, "sniper")
    await orch.start()
    try:
        assert orch.pause_agent("nonexistent") is False
    finally:
        await orch.stop()


@pytest.mark.asyncio
async def test_resume_agent_creates_new_task(monkeypatch) -> None:
    orch = _make_orchestrator(monkeypatch, "sniper")
    await orch.start()
    try:
        orch.pause_agent("sniper")
        assert "sniper" in orch._paused_agents

        result = orch.resume_agent("sniper")
        assert result is True
        assert "sniper" not in orch._paused_agents
        assert "sniper" in orch._agent_tasks
        assert not orch._agent_tasks["sniper"].done()
    finally:
        await orch.stop()


@pytest.mark.asyncio
async def test_pause_all_and_resume_all(monkeypatch) -> None:
    orch = _make_orchestrator(monkeypatch, "sniper")
    await orch.start()
    try:
        paused = orch.pause_all()
        assert paused >= 1
        assert len(orch._paused_agents) == paused

        resumed = orch.resume_all()
        assert resumed == paused
        assert len(orch._paused_agents) == 0
    finally:
        await orch.stop()


# ---------------------------------------------------------------------------
# reset_capital
# ---------------------------------------------------------------------------

def test_reset_capital_single_agent(monkeypatch) -> None:
    orch = _make_orchestrator(monkeypatch)
    orch._capital_tracker.reserve("sniper", 50.0)
    assert orch._capital_tracker.get_status()["sniper"].deployed == pytest.approx(50.0)

    orch.reset_capital("sniper")

    assert orch._capital_tracker.get_status()["sniper"].deployed == pytest.approx(0.0)


def test_reset_capital_all(monkeypatch) -> None:
    orch = _make_orchestrator(monkeypatch)
    orch._capital_tracker.reserve("ensemble", 100.0)

    orch.reset_capital("all")

    assert orch._capital_tracker.get_status()["ensemble"].deployed == pytest.approx(0.0)


def test_reset_capital_none_resets_all(monkeypatch) -> None:
    orch = _make_orchestrator(monkeypatch)
    orch._capital_tracker.reserve("ensemble", 80.0)

    orch.reset_capital(None)

    assert orch._capital_tracker.get_status()["ensemble"].deployed == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# force_evaluate
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_force_evaluate_publishes_signal_when_agent_returns_one(monkeypatch) -> None:
    orch = _make_orchestrator(monkeypatch, "sniper")
    published: list[Any] = []

    async def _capture(event: Any) -> None:
        published.append(event)

    orch._event_bus.subscribe("agent_signal", _capture)

    fake_signal = AgentSignal(
        market_id="m1",
        direction=SignalDirection.YES,
        confidence=0.9,
        size=50.0,
        timestamp=datetime.now(timezone.utc),
        ttl_seconds=3600,
    )

    agent = orch.get_agent("sniper")
    assert agent is not None

    async def _returns_signal() -> AgentSignal:
        return fake_signal

    monkeypatch.setattr(agent, "evaluate", _returns_signal)

    summary = await orch.force_evaluate("sniper")

    assert summary is not None
    assert "m1" in summary
    assert "YES" in summary
    assert len(published) == 1


@pytest.mark.asyncio
async def test_force_evaluate_returns_none_when_no_signal(monkeypatch) -> None:
    orch = _make_orchestrator(monkeypatch, "sniper")
    agent = orch.get_agent("sniper")
    assert agent is not None

    async def _no_signal() -> AgentSignal | None:
        return None

    monkeypatch.setattr(agent, "evaluate", _no_signal)

    summary = await orch.force_evaluate("sniper")

    assert summary is None


@pytest.mark.asyncio
async def test_force_evaluate_raises_for_unknown_agent(monkeypatch) -> None:
    orch = _make_orchestrator(monkeypatch, "sniper")

    with pytest.raises(ValueError, match="Agent not found"):
        await orch.force_evaluate("does_not_exist")


@pytest.mark.asyncio
async def test_force_evaluate_raises_timeout(monkeypatch) -> None:
    orch = _make_orchestrator(monkeypatch, "sniper")
    agent = orch.get_agent("sniper")
    assert agent is not None

    async def _slow_evaluate() -> None:
        await asyncio.sleep(10)

    monkeypatch.setattr(agent, "evaluate", _slow_evaluate)

    with pytest.raises(asyncio.TimeoutError):
        await orch.force_evaluate("sniper", timeout_sec=0.01)


@pytest.mark.asyncio
async def test_reconcile_active_positions_releases_market_after_missing_threshold(monkeypatch) -> None:
    provider = _FakeOpenPositionsProvider(rows=[])
    orch = _make_orchestrator(monkeypatch, "sniper")
    orch._open_positions_provider = provider
    orch.POSITION_MISSING_POLLS_THRESHOLD = 1
    orch.POSITION_MIN_OPEN_SECONDS = 0.0

    orch._capital_tracker.reserve("ensemble", 25.0)
    orch._ensemble._active_consensuses.add("m-closed")
    orch._ensemble._reserved_by_market["m-closed"] = 25.0
    orch._ensemble._market_opened_at["m-closed"] = datetime.now(timezone.utc) - timedelta(minutes=10)

    await orch._reconcile_active_positions_once()

    assert "m-closed" not in orch._ensemble.active_markets
    assert orch._capital_tracker.get_status()["ensemble"].deployed == pytest.approx(0.0)


@pytest.mark.asyncio
async def test_reconcile_active_positions_skips_release_when_provider_reports_error(monkeypatch) -> None:
    provider = _FakeOpenPositionsProvider(rows=[], last_sync_error="timeout")
    orch = _make_orchestrator(monkeypatch, "sniper")
    orch._open_positions_provider = provider
    orch.POSITION_MISSING_POLLS_THRESHOLD = 1
    orch.POSITION_MIN_OPEN_SECONDS = 0.0

    orch._capital_tracker.reserve("ensemble", 25.0)
    orch._ensemble._active_consensuses.add("m-still-open")
    orch._ensemble._reserved_by_market["m-still-open"] = 25.0
    orch._ensemble._market_opened_at["m-still-open"] = datetime.now(timezone.utc) - timedelta(minutes=10)

    await orch._reconcile_active_positions_once()

    assert "m-still-open" in orch._ensemble.active_markets
    assert orch._capital_tracker.get_status()["ensemble"].deployed == pytest.approx(25.0)
