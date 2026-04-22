from __future__ import annotations

from src.multi_agent.models import MultiAgentConfig
from src.multi_agent.orchestrator import AgentOrchestrator
from src.multi_agent.telegram_controller import MultiAgentTelegramController


class _NoopSignalRepo:
    async def save_signal(self, agent_name, signal):
        _ = (agent_name, signal)

    async def save_consensus(self, decision):
        _ = decision


def test_telegram_controller_exposes_agents_and_ensemble_handlers() -> None:
    orchestrator = AgentOrchestrator(
        MultiAgentConfig.from_mapping({}),
        signal_repo=_NoopSignalRepo(),  # type: ignore[arg-type]
    )
    controller = MultiAgentTelegramController(orchestrator)
    handlers = controller.get_handlers()
    assert "agents" in handlers
    assert "ensemble" in handlers
    callbacks = controller.get_callback_handlers()
    assert "ma" in callbacks
