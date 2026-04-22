from __future__ import annotations

from typing import Any

from src.multi_agent import orchestrator as orchestrator_module
from src.multi_agent.agents.arbitrage_agent import ArbitrageAgent
from src.multi_agent.agents.copycat_agent import CopycatAgent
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


def _config_with_only(target_agent: str) -> MultiAgentConfig:
    base = MultiAgentConfig.from_mapping({})
    raw_agents: dict[str, dict[str, object]] = {}
    for name, cfg in base.agents.items():
        raw_agents[name] = {
            "enabled": name == target_agent,
            "interval_seconds": cfg.interval_seconds,
            "budget_limit": cfg.budget_limit,
            "signal_ttl_seconds": cfg.signal_ttl_seconds,
            "reuse": cfg.reuse,
        }
    return MultiAgentConfig.from_mapping({"agents": raw_agents})


def test_orchestrator_wires_copycat_provider_into_copycat_agent(monkeypatch) -> None:
    monkeypatch.setattr(
        orchestrator_module,
        "WalletCopyRepository",
        _FakeWalletCopyRepository,
    )
    orchestrator = orchestrator_module.AgentOrchestrator(
        _config_with_only("copycat"),
        signal_repo=_NoopSignalRepo(),  # type: ignore[arg-type]
    )

    copycat_agent = orchestrator.get_agent("copycat")
    assert isinstance(copycat_agent, CopycatAgent)
    assert copycat_agent._raw_signal_provider is orchestrator._copycat_provider


def test_orchestrator_wires_arbitrage_provider_into_arbitrage_agent(monkeypatch) -> None:
    monkeypatch.setattr(
        orchestrator_module,
        "WalletCopyRepository",
        _FakeWalletCopyRepository,
    )
    orchestrator = orchestrator_module.AgentOrchestrator(
        _config_with_only("arbitrage"),
        signal_repo=_NoopSignalRepo(),  # type: ignore[arg-type]
    )

    arbitrage_agent = orchestrator.get_agent("arbitrage")
    assert isinstance(arbitrage_agent, ArbitrageAgent)
    assert arbitrage_agent._raw_signal_provider is orchestrator._arbitrage_provider


def test_orchestrator_exposes_event_bus(monkeypatch) -> None:
    monkeypatch.setattr(
        orchestrator_module,
        "WalletCopyRepository",
        _FakeWalletCopyRepository,
    )
    orchestrator = orchestrator_module.AgentOrchestrator(
        _config_with_only("copycat"),
        signal_repo=_NoopSignalRepo(),  # type: ignore[arg-type]
    )

    assert orchestrator.event_bus is orchestrator._event_bus


def test_orchestrator_overlap_pool_includes_copycat_and_arbitrage(monkeypatch) -> None:
    monkeypatch.setattr(
        orchestrator_module,
        "WalletCopyRepository",
        _FakeWalletCopyRepository,
    )
    orchestrator = orchestrator_module.AgentOrchestrator(
        MultiAgentConfig.from_mapping({"overlap": {"enabled": True}}),
        signal_repo=_NoopSignalRepo(),  # type: ignore[arg-type]
    )

    providers = orchestrator._overlap_coordinator._providers

    assert orchestrator._copycat_provider in providers
    assert orchestrator._arbitrage_provider in providers
