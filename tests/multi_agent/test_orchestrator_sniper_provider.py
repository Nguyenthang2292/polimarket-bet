from __future__ import annotations

from typing import Any

from src.multi_agent import orchestrator as orchestrator_module
from src.multi_agent.agents.sniper_agent import SniperAgent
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


def _config_only_sniper() -> MultiAgentConfig:
    base = MultiAgentConfig.from_mapping({})
    raw_agents: dict[str, dict[str, object]] = {}
    for name, cfg in base.agents.items():
        raw_agents[name] = {
            "enabled": name == "sniper",
            "interval_seconds": cfg.interval_seconds,
            "budget_limit": cfg.budget_limit,
            "signal_ttl_seconds": cfg.signal_ttl_seconds,
            "reuse": cfg.reuse,
        }
    return MultiAgentConfig.from_mapping({"agents": raw_agents})


def test_orchestrator_wires_sniper_provider_into_sniper_agent(monkeypatch) -> None:
    monkeypatch.setattr(
        orchestrator_module,
        "WalletCopyRepository",
        _FakeWalletCopyRepository,
    )
    orchestrator = orchestrator_module.AgentOrchestrator(
        _config_only_sniper(),
        signal_repo=_NoopSignalRepo(),  # type: ignore[arg-type]
    )

    sniper_agent = orchestrator.get_agent("sniper")
    assert isinstance(sniper_agent, SniperAgent)
    assert sniper_agent._raw_signal_provider is orchestrator._sniper_provider
