from __future__ import annotations

from typing import Any

from .models import AgentStatus


class HealthMonitor:
    def __init__(self, agents: list[Any]) -> None:
        self._agents = agents

    @property
    def healthy_count(self) -> int:
        return sum(1 for agent in self._agents if getattr(agent, "status", None) == AgentStatus.HEALTHY)

    @property
    def total_count(self) -> int:
        return len(self._agents)

    def get_health_report(self) -> dict[str, dict[str, Any]]:
        report: dict[str, dict[str, Any]] = {}
        for agent in self._agents:
            name = str(getattr(agent, "name", "unknown"))
            status = getattr(agent, "status", AgentStatus.FAILED)
            if isinstance(status, AgentStatus):
                status_value = status.value
            else:
                status_value = str(status)
            last_evaluated = getattr(agent, "_last_evaluated", None)
            report[name] = {
                "status": status_value,
                "last_evaluated": last_evaluated.isoformat() if last_evaluated else None,
                "consecutive_errors": int(getattr(agent, "_consecutive_errors", 0)),
            }
        return report

