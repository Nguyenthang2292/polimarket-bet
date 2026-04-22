from __future__ import annotations

from typing import Any

from src.multi_agent import orchestrator as orchestrator_module
from src.multi_agent.agents.whale_agent import WhaleAgent
from src.multi_agent.models import MultiAgentConfig


class _NoopSignalRepo:
    async def save_signal(self, agent_name: str, signal: Any) -> None:
        _ = (agent_name, signal)

    async def save_consensus(self, decision: Any) -> None:
        _ = decision


class _FakeWalletCopyRepository:
    def list_all_wallet_profiles(self) -> list[Any]:
        return []

    def get_recent_trades_for_wallet(self, wallet_address: str, *, within_minutes: int) -> list[Any]:
        _ = (wallet_address, within_minutes)
        return []


def _config_only_whale_hunter() -> MultiAgentConfig:
    base = MultiAgentConfig.from_mapping({})
    raw_agents: dict[str, dict[str, object]] = {}
    for name, cfg in base.agents.items():
        raw_agents[name] = {
            "enabled": name == "whale_hunter",
            "interval_seconds": cfg.interval_seconds,
            "budget_limit": cfg.budget_limit,
            "signal_ttl_seconds": cfg.signal_ttl_seconds,
            "reuse": cfg.reuse,
        }
    return MultiAgentConfig.from_mapping({"agents": raw_agents})


def test_orchestrator_wires_whale_provider_into_whale_agent(monkeypatch) -> None:
    monkeypatch.setattr(
        orchestrator_module,
        "WalletCopyRepository",
        _FakeWalletCopyRepository,
    )
    orchestrator = orchestrator_module.AgentOrchestrator(
        _config_only_whale_hunter(),
        signal_repo=_NoopSignalRepo(),  # type: ignore[arg-type]
    )

    whale_agent = orchestrator.get_agent("whale_hunter")
    assert isinstance(whale_agent, WhaleAgent)
    assert whale_agent._whale_data_provider is orchestrator._whale_provider
