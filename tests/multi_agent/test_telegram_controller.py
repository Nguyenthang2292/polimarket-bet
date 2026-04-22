from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from src.multi_agent.telegram_controller import MultiAgentTelegramController


class _StubConfigUpdater:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str]] = []

    def update(self, name: str, param: str, value: str) -> str:
        self.calls.append((name, param, value))
        return "updated"


class _StubOrchestrator:
    def __init__(self) -> None:
        self.calls: list[tuple[str, object]] = []
        self.signals_requests: list[tuple[str | None, int]] = []
        self.performance_requests: list[str] = []
        self.consensus_requests: list[int] = []
        self._config = SimpleNamespace(
            agents={
                "sniper": SimpleNamespace(
                    enabled=True,
                    interval_seconds=30,
                    budget_limit=300,
                    signal_ttl_seconds=300,
                    gemini_filter=True,
                    enable_search=False,
                    reuse="signal_engine",
                )
            }
        )
        self._evaluate_result: str | None = "market=m1 direction=YES confidence=0.90 size=15.0000"
        self._evaluate_error: Exception | None = None

    def pause_agent(self, name: str) -> bool:
        self.calls.append(("pause_agent", name))
        return name == "sniper"

    def resume_agent(self, name: str) -> bool:
        self.calls.append(("resume_agent", name))
        return name == "sniper"

    def pause_all(self) -> int:
        self.calls.append(("pause_all", None))
        return 2

    def resume_all(self) -> int:
        self.calls.append(("resume_all", None))
        return 2

    def reset_capital(self, name: str | None = None) -> None:
        self.calls.append(("reset_capital", name))

    async def stop(self) -> None:
        self.calls.append(("stop", None))

    async def start(self) -> None:
        self.calls.append(("start", None))

    async def force_evaluate(self, name: str, *, timeout_sec: float = 30.0) -> str | None:
        self.calls.append(("force_evaluate", name))
        if self._evaluate_error is not None:
            raise self._evaluate_error
        return self._evaluate_result

    def get_status(self) -> dict[str, object]:
        return {
            "agents": {
                "sniper": {
                    "status": "HEALTHY",
                    "last_evaluated": datetime.now(timezone.utc).isoformat(),
                    "consecutive_errors": 0,
                }
            },
            "capital": {
                "sniper": {
                    "deployed": 100.0,
                    "budget_limit": 300.0,
                    "utilization_pct": 33.3,
                },
                "ensemble": {
                    "deployed": 150.0,
                    "budget_limit": 600.0,
                    "utilization_pct": 25.0,
                },
            },
            "active_consensuses": ["m1"],
            "recent_consensus": [
                {
                    "market_id": "m1",
                    "direction": "YES",
                    "ensemble_size": 20.0,
                    "avg_confidence": 0.8,
                    "timestamp": datetime.now(timezone.utc),
                }
            ],
        }

    def get_recent_signals(self, *, name: str | None = None, limit: int = 10) -> list[dict]:
        self.signals_requests.append((name, limit))
        return [
            {
                "agent_name": name or "sniper",
                "direction": "YES",
                "market_id": "m1",
                "confidence": 0.9,
                "size": 10.0,
                "timestamp": datetime.now(timezone.utc),
            }
        ][:limit]

    def get_performance(self, *, window: str = "24h") -> dict[str, dict[str, float]]:
        self.performance_requests.append(window)
        return {"sniper": {"signals": 3.0, "avg_confidence": 0.8, "avg_size": 12.0}}

    def get_recent_consensus(self, *, limit: int = 20) -> list[dict]:
        self.consensus_requests.append(limit)
        return self.get_status()["recent_consensus"][:limit]  # type: ignore[index]

    def get_agent_config(self, name: str) -> object | None:
        return self._config.agents.get(name)


@pytest.mark.asyncio
async def test_usage_validation_for_pause_command() -> None:
    controller = MultiAgentTelegramController(
        _StubOrchestrator(), config_updater=_StubConfigUpdater()
    )

    result = await controller._handle_agents(["pause"])

    assert isinstance(result, str)
    assert "Usage" in result


@pytest.mark.asyncio
async def test_control_commands_call_expected_orchestrator_apis() -> None:
    orchestrator = _StubOrchestrator()
    controller = MultiAgentTelegramController(
        orchestrator, config_updater=_StubConfigUpdater()
    )

    assert await controller._handle_agents(["pause", "sniper"]) == "✅ Paused `sniper`."
    assert await controller._handle_agents(["resume", "all"]) == "✅ Resumed `2` agents."
    assert "Confirm" in str(await controller._handle_agents(["kill"]))
    assert await controller._handle_agents(["kill", "confirm"]) == "✅ Multi-agent runtime stopped."
    assert await controller._handle_agents(["restart", "confirm"]) == "✅ Multi-agent runtime restarted."
    assert await controller._handle_agents(["reset", "capital", "sniper"]) == "✅ Capital reset for `sniper`."

    assert ("pause_agent", "sniper") in orchestrator.calls
    assert ("resume_all", None) in orchestrator.calls
    assert ("stop", None) in orchestrator.calls
    assert ("start", None) in orchestrator.calls
    assert ("reset_capital", "sniper") in orchestrator.calls


@pytest.mark.asyncio
async def test_help_command_returns_inline_keyboard_payload() -> None:
    controller = MultiAgentTelegramController(
        _StubOrchestrator(), config_updater=_StubConfigUpdater()
    )

    result = await controller._handle_agents(["help"])

    assert isinstance(result, dict)
    assert "reply_markup" in result
    assert "inline_keyboard" in result["reply_markup"]


@pytest.mark.asyncio
async def test_callback_routes_help_sections() -> None:
    controller = MultiAgentTelegramController(
        _StubOrchestrator(), config_updater=_StubConfigUpdater()
    )

    result = await controller._handle_callback("ma:help:control", {})

    assert isinstance(result, dict)
    assert "Control Commands" in str(result.get("text"))
    assert result.get("reply_markup") is not None


@pytest.mark.asyncio
async def test_evaluate_timeout_returns_warning() -> None:
    orchestrator = _StubOrchestrator()
    orchestrator._evaluate_error = asyncio.TimeoutError()
    controller = MultiAgentTelegramController(
        orchestrator, config_updater=_StubConfigUpdater()
    )

    result = await controller._handle_agents(["evaluate", "sniper"])

    assert isinstance(result, str)
    assert "timeout" in result.lower()


@pytest.mark.asyncio
async def test_evaluate_success_returns_signal_summary() -> None:
    orchestrator = _StubOrchestrator()
    controller = MultiAgentTelegramController(
        orchestrator, config_updater=_StubConfigUpdater()
    )

    result = await controller._handle_agents(["evaluate", "sniper"])

    assert isinstance(result, str)
    assert "published signal" in result.lower()
    assert ("force_evaluate", "sniper") in orchestrator.calls


@pytest.mark.asyncio
async def test_signals_command_routes_name_and_limit() -> None:
    orchestrator = _StubOrchestrator()
    controller = MultiAgentTelegramController(
        orchestrator, config_updater=_StubConfigUpdater()
    )

    result = await controller._handle_agents(["signals", "sniper", "5"])

    assert isinstance(result, str)
    assert "Recent Signals" in result
    assert ("sniper", 5) in orchestrator.signals_requests


@pytest.mark.asyncio
async def test_performance_command_validates_and_formats() -> None:
    orchestrator = _StubOrchestrator()
    controller = MultiAgentTelegramController(
        orchestrator, config_updater=_StubConfigUpdater()
    )

    bad = await controller._handle_agents(["performance", "1h"])
    good = await controller._handle_agents(["performance", "7d"])

    assert isinstance(bad, str) and "Usage" in bad
    assert isinstance(good, str) and "Performance" in good
    assert "7d" in orchestrator.performance_requests


@pytest.mark.asyncio
async def test_config_command_formats_and_handles_unknown() -> None:
    orchestrator = _StubOrchestrator()
    controller = MultiAgentTelegramController(
        orchestrator, config_updater=_StubConfigUpdater()
    )

    ok = await controller._handle_agents(["config", "sniper"])
    missing = await controller._handle_agents(["config", "unknown"])

    assert isinstance(ok, str) and "Config" in ok and "sniper" in ok
    assert isinstance(missing, str) and "Unknown agent" in missing


@pytest.mark.asyncio
async def test_filter_command_routes_to_config_updater() -> None:
    updater = _StubConfigUpdater()
    controller = MultiAgentTelegramController(
        _StubOrchestrator(), config_updater=updater
    )

    bad = await controller._handle_agents(["filter", "sniper", "maybe"])
    ok = await controller._handle_agents(["filter", "sniper", "on"])

    assert isinstance(bad, str) and "Usage" in bad
    assert ok == "updated"
    assert updater.calls[-1] == ("sniper", "gemini_filter", "on")


@pytest.mark.asyncio
async def test_ensemble_history_command_formats_and_validates_limit() -> None:
    orchestrator = _StubOrchestrator()
    controller = MultiAgentTelegramController(
        orchestrator, config_updater=_StubConfigUpdater()
    )

    bad = await controller._handle_ensemble(["history", "abc"])
    ok = await controller._handle_ensemble(["history", "7"])

    assert isinstance(bad, str) and "Usage" in bad
    assert isinstance(ok, str) and "Ensemble History" in ok
    assert 7 in orchestrator.consensus_requests
