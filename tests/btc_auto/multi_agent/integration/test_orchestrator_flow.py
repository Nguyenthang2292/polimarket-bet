from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

import pytest

from src.btc_auto.multi_agent.base_agent import BaseAgent
from src.btc_auto.multi_agent.models import (
    AgentRuntimeConfig,
    AgentSignal,
    MultiAgentConfig,
    SignalDirection,
)
from src.btc_auto.multi_agent.orchestrator import AgentOrchestrator


class _RecordingRepo:
    def __init__(self) -> None:
        self.saved_signals: list[tuple[str, AgentSignal]] = []
        self.saved_consensus: list[Any] = []

    async def save_signal(self, agent_name: str, signal: AgentSignal) -> None:
        self.saved_signals.append((agent_name, signal))

    async def save_consensus(self, decision: Any) -> None:
        self.saved_consensus.append(decision)


class _OneShotAgent(BaseAgent):
    def __init__(self, *, name: str, interval: float, config: AgentRuntimeConfig, signal: AgentSignal) -> None:
        super().__init__(name=name, interval=interval, config=config)
        self._signal = signal
        self._sent = False

    async def evaluate(self):  # type: ignore[override]
        if not self._sent:
            self._sent = True
            return self._signal
        return None


def _config() -> MultiAgentConfig:
    return MultiAgentConfig.from_mapping(
        {
            "ensemble": {
                "min_consensus": 2,
                "size_multiplier": 2.0,
                "ensemble_budget": 500.0,
                "signal_window_strategy": "per_agent_ttl",
            },
            "overlap": {"enabled": False},
            "agents": {
                "news_reader": {"enabled": True, "interval_seconds": 0.01},
                "arbitrage": {"enabled": True, "interval_seconds": 0.01},
                "sniper": {"enabled": True, "interval_seconds": 0.01},
                "reader": {"enabled": False},
                "whale_hunter": {"enabled": False},
                "copycat": {"enabled": False},
            },
            "dynamodb": {
                "table_name": "t",
                "region": "ap-southeast-1",
                "signal_ttl_days": 30,
            },
        }
    )


def _agent_factory(name: str, cfg: AgentRuntimeConfig) -> BaseAgent:
    return _OneShotAgent(
        name=name,
        interval=cfg.interval_seconds,
        config=cfg,
        signal=AgentSignal(
            market_id="market-flow-1",
            direction=SignalDirection.YES,
            confidence=0.9,
            size=10.0,
            timestamp=datetime.now(timezone.utc),
            ttl_seconds=cfg.signal_ttl_seconds,
            metadata={"agent": name},
        ),
    )


@pytest.mark.asyncio
async def test_signal_to_consensus_to_reserve_to_persist_pipeline() -> None:
    repo = _RecordingRepo()
    orchestrator = AgentOrchestrator(
        _config(),
        agent_factory=_agent_factory,
        signal_repo=repo,  # type: ignore[arg-type]
    )

    await orchestrator.start()
    try:
        await asyncio.sleep(0.08)
    finally:
        await orchestrator.stop()

    assert len(repo.saved_signals) >= 2
    assert len(repo.saved_consensus) >= 1
    decision = repo.saved_consensus[0]
    assert decision.market_id == "market-flow-1"
    assert decision.direction == SignalDirection.YES

    status = orchestrator.get_status()
    ensemble_capital = status["capital"]["ensemble"]
    assert float(ensemble_capital["deployed"]) > 0.0

