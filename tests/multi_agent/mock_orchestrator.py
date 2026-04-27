from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any


@dataclass
class _MockAgent:
    name: str


class MockOrchestrator:
    def __init__(self, agent_names: list[str] | None = None) -> None:
        names = list(agent_names or ["news_reader", "sniper", "whale_hunter"])
        self._agents = [_MockAgent(name=name) for name in names]
        self._paused_agents: set[str] = set()
        self._stop_event = asyncio.Event()
        self._started = False
        self._stopped = False
        self._recent_signals: list[dict[str, Any]] = []
        self._recent_consensus: list[dict[str, Any]] = []
        self._status: dict[str, Any] = {
            "agents": {
                name: {"status": "HEALTHY", "last_evaluated": None, "consecutive_errors": 0}
                for name in names
            },
            "capital": {
                name: {
                    "budget_limit": 300.0,
                    "deployed": 0.0,
                    "available": 300.0,
                    "utilization_pct": 0.0,
                }
                for name in names
            },
            "active_consensuses": [],
            "recent_consensus": [],
        }
        self._force_evaluate_result: dict[str, str | None] = {}
        self.reset_calls: list[str | None] = []
        self.pause_calls: list[str] = []
        self.resume_calls: list[str] = []
        self.evaluate_calls: list[str] = []

    async def start(self) -> None:
        self._started = True

    async def stop(self) -> None:
        self._stopped = True
        self._stop_event.set()

    def pause_agent(self, name: str) -> bool:
        target = str(name).strip().lower()
        if target not in self._status["agents"]:
            return False
        self._paused_agents.add(target)
        self.pause_calls.append(target)
        return True

    def resume_agent(self, name: str) -> bool:
        target = str(name).strip().lower()
        if target not in self._status["agents"]:
            return False
        self._paused_agents.discard(target)
        self.resume_calls.append(target)
        return True

    def get_paused_agents(self) -> frozenset[str]:
        return frozenset(self._paused_agents)

    def is_stopped(self) -> bool:
        return self._stop_event.is_set()

    def reset_capital(self, name: str | None = None) -> None:
        self.reset_calls.append(name)

    async def force_evaluate(self, name: str, *, timeout_sec: float = 30.0) -> str | None:
        _ = timeout_sec
        target = str(name).strip().lower()
        self.evaluate_calls.append(target)
        if target not in self._status["agents"]:
            raise ValueError(f"Agent not found: {name!r}")
        scripted = self._force_evaluate_result.get(target)
        if scripted is not None:
            return scripted
        signal = {
            "agent_name": target,
            "market_id": f"m-{target}",
            "direction": "YES",
            "confidence": 0.8,
            "size": 10.0,
            "timestamp": datetime.now(timezone.utc),
        }
        self._recent_signals.append(signal)
        return f"market={signal['market_id']} direction=YES confidence=0.80 size=10.0000"

    def get_status(self) -> dict[str, Any]:
        out = dict(self._status)
        out["active_consensuses"] = list(out.get("active_consensuses", []))
        out["recent_consensus"] = list(self._recent_consensus[-5:])
        return out

    def get_recent_signals(self, *, name: str | None = None, limit: int = 10) -> list[dict[str, Any]]:
        target = str(name or "").strip().lower()
        rows = []
        for item in reversed(self._recent_signals):
            if target and str(item.get("agent_name", "")).lower() != target:
                continue
            rows.append(dict(item))
            if len(rows) >= max(int(limit), 1):
                break
        return rows

    def get_recent_consensus(self, *, limit: int = 20) -> list[dict[str, Any]]:
        return [dict(item) for item in self._recent_consensus[-max(int(limit), 1) :]]

    def seed_signal(self, payload: dict[str, Any]) -> None:
        self._recent_signals.append(dict(payload))

    def seed_consensus(self, payload: dict[str, Any]) -> None:
        self._recent_consensus.append(dict(payload))

    def set_force_evaluate_result(self, agent_name: str, result: str | None) -> None:
        self._force_evaluate_result[str(agent_name).strip().lower()] = result
