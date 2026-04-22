from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pytest

from src.multi_agent import orchestrator as orchestrator_module
from src.multi_agent.base_agent import BaseAgent
from src.multi_agent.models import AgentRuntimeConfig, AgentSignal, MultiAgentConfig, SignalDirection


class _RecordingRepo:
    def __init__(self) -> None:
        self.saved_signals: list[tuple[str, AgentSignal]] = []
        self.saved_consensus: list[Any] = []

    async def save_signal(self, agent_name: str, signal: AgentSignal) -> None:
        self.saved_signals.append((agent_name, signal))

    async def save_consensus(self, decision: Any) -> None:
        self.saved_consensus.append(decision)


class _StubNotifier:
    def __init__(self) -> None:
        self.messages: list[tuple[str, str]] = []

    def send_async(self, text: str, *, level: str = "info") -> bool:
        self.messages.append((str(text), str(level)))
        return True


class _FakeWalletCopyRepository:
    def list_all_wallet_profiles(self) -> list[Any]:
        return []

    def get_recent_trades_for_wallet(self, wallet_address: str, *, within_minutes: int) -> list[Any]:
        return []


class _OneShotAgent(BaseAgent):
    def __init__(self, *, name: str, interval: float, config: AgentRuntimeConfig) -> None:
        super().__init__(name=name, interval=interval, config=config)
        self._sent = False

    async def evaluate(self) -> AgentSignal | None:
        if self._sent:
            return None
        self._sent = True
        return AgentSignal(
            market_id="m-consensus",
            direction=SignalDirection.YES,
            confidence=0.91,
            size=20.0,
            timestamp=datetime.now(timezone.utc),
            ttl_seconds=300,
        )


def _config() -> MultiAgentConfig:
    return MultiAgentConfig.from_mapping(
        {
            "ensemble": {
                "min_consensus": 1,
                "execution_enabled": False,
                "ensemble_budget": 600.0,
            },
            "overlap": {"enabled": False},
            "agents": {
                "sniper": {"enabled": True, "interval_seconds": 30},
                "news_reader": {"enabled": False},
                "arbitrage": {"enabled": False},
                "reader": {"enabled": False},
                "whale_hunter": {"enabled": False},
                "copycat": {"enabled": False},
            },
        }
    )


@pytest.mark.asyncio
async def test_force_evaluate_triggers_consensus_and_critical_alert(monkeypatch) -> None:
    monkeypatch.setattr(orchestrator_module, "WalletCopyRepository", _FakeWalletCopyRepository)
    notifier = _StubNotifier()
    repo = _RecordingRepo()

    orchestrator = orchestrator_module.AgentOrchestrator(
        _config(),
        signal_repo=repo,  # type: ignore[arg-type]
        telegram_notifier=notifier,
        agent_factory=lambda name, cfg: _OneShotAgent(name=name, interval=cfg.interval_seconds, config=cfg),
    )

    summary = await orchestrator.force_evaluate("sniper")

    assert summary is not None
    assert repo.saved_consensus, "force evaluate should publish and trigger consensus"
    assert any("Consensus reached" in text for text, _ in notifier.messages)
