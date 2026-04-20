from __future__ import annotations

from typing import Awaitable, Callable

from .orchestrator import AgentOrchestrator

CommandHandler = Callable[[list[str]], Awaitable[str | None]]


class MultiAgentTelegramController:
    """
    Minimal command router for multi-agent runtime.
    Full command matrix can be expanded in Phase 3.
    """

    def __init__(self, orchestrator: AgentOrchestrator) -> None:
        self._orchestrator = orchestrator

    def get_handlers(self) -> dict[str, CommandHandler]:
        return {
            "agents": self._handle_agents,
            "ensemble": self._handle_ensemble,
        }

    async def _handle_agents(self, args: list[str]) -> str:
        if not args:
            return self._help_text()
        action = str(args[0]).strip().lower()
        if action == "status":
            return self._status_text()
        if action == "help":
            return self._help_text()
        return f"Unsupported subcommand: {action}. Try `/agents help`."

    async def _handle_ensemble(self, args: list[str]) -> str:
        if args and str(args[0]).strip().lower() == "status":
            return self._status_text()
        return self._help_text()

    def _status_text(self) -> str:
        status = self._orchestrator.get_status()
        return (
            "Multi-agent status\n"
            f"Agents: {status.get('agents', {})}\n"
            f"Capital: {status.get('capital', {})}"
        )

    @staticmethod
    def _help_text() -> str:
        return "\n".join(
            [
                "Commands:",
                "/agents status",
                "/agents help",
                "/ensemble status",
            ]
        )

