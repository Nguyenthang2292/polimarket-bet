from __future__ import annotations

from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Iterable, Literal

from .overlap_models import AgentMarketCoverage


class CoverageTracker:
    def __init__(self, *, retention_seconds: int = 3_600) -> None:
        self._retention_seconds = max(int(retention_seconds), 60)
        self._events: deque[AgentMarketCoverage] = deque()

    def record(
        self,
        agent_name: str,
        market_id: str,
        verdict: str,
        *,
        evaluated_at: datetime | None = None,
    ) -> None:
        now = evaluated_at or datetime.now(timezone.utc)
        self._events.append(
            AgentMarketCoverage(
                market_id=str(market_id).strip(),
                agent_name=str(agent_name).strip(),
                evaluated_at=now,
                verdict=_normalize_verdict(verdict),
            )
        )
        self._prune(now)

    def covered_agents(self, market_id: str, *, within_seconds: int) -> int:
        market_key = str(market_id).strip()
        if not market_key:
            return 0
        window = max(int(within_seconds), 1)
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=window)
        names = {
            event.agent_name
            for event in self._iter_recent(cutoff)
            if event.market_id == market_key and event.verdict in {"SIGNAL", "SKIP"}
        }
        return len(names)

    def market_coverage_ratio(self, market_ids: Iterable[str], *, within_seconds: int) -> float:
        focus = {str(market_id).strip() for market_id in market_ids if str(market_id).strip()}
        if not focus:
            return 1.0
        covered = sum(
            1 for market_id in focus if self.covered_agents(market_id, within_seconds=within_seconds) > 0
        )
        return covered / len(focus)

    def agent_quota_satisfaction_ratio(
        self,
        *,
        agent_names: Iterable[str],
        focus_market_ids: Iterable[str],
        per_agent_focus_quota: int,
        within_seconds: int,
    ) -> float:
        agents = [str(name).strip() for name in agent_names if str(name).strip()]
        if not agents:
            return 1.0
        focus = {str(market_id).strip() for market_id in focus_market_ids if str(market_id).strip()}
        if not focus:
            return 1.0

        window = max(int(within_seconds), 1)
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=window)
        configured_quota = int(per_agent_focus_quota)
        required = len(focus) if configured_quota <= 0 else min(max(configured_quota, 1), len(focus))
        per_agent_coverage: dict[str, set[str]] = {agent: set() for agent in agents}
        for event in self._iter_recent(cutoff):
            if event.verdict not in {"SIGNAL", "SKIP"}:
                continue
            if event.market_id not in focus:
                continue
            if event.agent_name not in per_agent_coverage:
                continue
            per_agent_coverage[event.agent_name].add(event.market_id)

        satisfied = sum(1 for covered in per_agent_coverage.values() if len(covered) >= required)
        return satisfied / len(agents)

    def _iter_recent(self, cutoff: datetime) -> list[AgentMarketCoverage]:
        self._prune(datetime.now(timezone.utc))
        return [event for event in self._events if event.evaluated_at >= cutoff]

    def _prune(self, now: datetime) -> None:
        cutoff = now - timedelta(seconds=self._retention_seconds)
        while self._events and self._events[0].evaluated_at < cutoff:
            self._events.popleft()


def _normalize_verdict(verdict: str) -> Literal["SIGNAL", "SKIP", "ERROR"]:
    value = str(verdict).strip().upper()
    if value in {"SIGNAL", "SKIP"}:
        return value
    return "ERROR"
