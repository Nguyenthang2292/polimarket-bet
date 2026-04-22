from __future__ import annotations

import asyncio
from contextlib import suppress
from datetime import datetime
from typing import Any

import pytest

from src.btc_auto.multi_agent.base_agent import BaseAgent
from src.btc_auto.multi_agent.models import (
    AgentRuntimeConfig,
    MultiAgentConfig,
)
from src.btc_auto.multi_agent.orchestrator import AgentOrchestrator


class _NoopSignalRepo:
    async def save_signal(self, agent_name: str, signal: Any) -> None:
        _ = (agent_name, signal)

    async def save_consensus(self, decision: Any) -> None:
        _ = decision


class _IdleAgent(BaseAgent):
    async def evaluate(self):  # type: ignore[override]
        return None


def _agent_factory(name: str, cfg: AgentRuntimeConfig) -> BaseAgent:
    return _IdleAgent(name=name, interval=cfg.interval_seconds, config=cfg)


def _config_with_enabled(enabled_names: set[str]) -> MultiAgentConfig:
    base = MultiAgentConfig.from_mapping({})
    raw_agents: dict[str, dict[str, object]] = {}
    for name, cfg in base.agents.items():
        raw_agents[name] = {
            "enabled": name in enabled_names,
            "interval_seconds": cfg.interval_seconds,
            "budget_limit": cfg.budget_limit,
            "signal_ttl_seconds": cfg.signal_ttl_seconds,
            "reuse": cfg.reuse,
        }
    return MultiAgentConfig.from_mapping({"overlap": {"enabled": False}, "agents": raw_agents})


@pytest.mark.asyncio
async def test_start_creates_tasks_for_enabled_agents_only() -> None:
    config = _config_with_enabled({"news_reader", "sniper"})
    orchestrator = AgentOrchestrator(
        config,
        agent_factory=_agent_factory,
        signal_repo=_NoopSignalRepo(),  # type: ignore[arg-type]
    )
    await orchestrator.start()
    try:
        assert len(orchestrator._tasks) == 2
    finally:
        await orchestrator.stop()


@pytest.mark.asyncio
async def test_stop_cancels_tasks_and_clears_registry() -> None:
    config = _config_with_enabled({"news_reader", "sniper"})
    orchestrator = AgentOrchestrator(
        config,
        agent_factory=_agent_factory,
        signal_repo=_NoopSignalRepo(),  # type: ignore[arg-type]
    )
    await orchestrator.start()
    await orchestrator.stop()
    assert orchestrator._tasks == []


def test_get_status_contains_agents_and_capital_keys() -> None:
    config = _config_with_enabled({"news_reader"})
    orchestrator = AgentOrchestrator(
        config,
        agent_factory=_agent_factory,
        signal_repo=_NoopSignalRepo(),  # type: ignore[arg-type]
    )
    status = orchestrator.get_status()
    assert "agents" in status
    assert "capital" in status


def test_get_agent_accessor_returns_agent_or_none() -> None:
    config = _config_with_enabled({"news_reader"})
    orchestrator = AgentOrchestrator(
        config,
        agent_factory=_agent_factory,
        signal_repo=_NoopSignalRepo(),  # type: ignore[arg-type]
    )
    assert orchestrator.get_agent("news_reader") is not None
    assert orchestrator.get_agent("NEWS_READER") is not None
    assert orchestrator.get_agent("missing") is None


def test_multi_agent_config_optional_fields_fallback() -> None:
    config = MultiAgentConfig.from_mapping(
        {
            "agents": {
                "news_reader": {"enabled": True},
            }
        }
    )
    assert config.agents["news_reader"].interval_seconds == 300.0
    assert config.ensemble.min_consensus == 3
    assert config.dynamodb.signal_ttl_days == 30
