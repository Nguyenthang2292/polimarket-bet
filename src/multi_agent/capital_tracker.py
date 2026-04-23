from __future__ import annotations

from typing import Any

from .models import CapitalStatus


class CapitalLimitExceeded(Exception):
    def __init__(self, agent_name: str, requested: float, available: float) -> None:
        super().__init__(
            f"[{agent_name}] capital limit exceeded: requested ${requested:.2f}, "
            f"available ${available:.2f}"
        )
        self.agent_name = agent_name
        self.requested = float(requested)
        self.available = float(available)


class CapitalTracker:
    def __init__(self, budgets: dict[str, float]) -> None:
        self._budgets: dict[str, float] = {
            str(name): max(float(limit), 0.0) for name, limit in budgets.items()
        }
        self._deployed: dict[str, float] = {}

    def can_deploy(self, agent_name: str, amount: float) -> bool:
        key = str(agent_name)
        requested = max(float(amount), 0.0)
        limit = self._budgets.get(key, 0.0)
        deployed = self._deployed.get(key, 0.0)
        return deployed + requested <= limit

    def reserve(self, agent_name: str, amount: float) -> None:
        key = str(agent_name)
        requested = max(float(amount), 0.0)
        if not self.can_deploy(key, requested):
            available = self._budgets.get(key, 0.0) - self._deployed.get(key, 0.0)
            raise CapitalLimitExceeded(key, requested, max(available, 0.0))
        self._deployed[key] = self._deployed.get(key, 0.0) + requested

    def release(self, agent_name: str, amount: float) -> None:
        key = str(agent_name)
        released = max(float(amount), 0.0)
        self._deployed[key] = max(0.0, self._deployed.get(key, 0.0) - released)

    def reset(self, agent_name: str | None = None) -> None:
        if agent_name is None:
            for key in self._budgets:
                self._deployed[key] = 0.0
            return
        self._deployed[str(agent_name)] = 0.0

    def update_budget(self, agent_name: str, limit: float) -> None:
        self._budgets[str(agent_name)] = max(float(limit), 0.0)

    def get_status(self) -> dict[str, CapitalStatus]:
        result: dict[str, CapitalStatus] = {}
        for name, limit in self._budgets.items():
            deployed = self._deployed.get(name, 0.0)
            available = max(limit - deployed, 0.0)
            utilization_pct = (deployed / limit * 100.0) if limit > 0.0 else 0.0
            result[name] = CapitalStatus(
                agent_name=name,
                budget_limit=limit,
                deployed=deployed,
                available=available,
                utilization_pct=utilization_pct,
            )
        return result

    def to_plain(self) -> dict[str, dict[str, Any]]:
        return {name: vars(status) for name, status in self.get_status().items()}

