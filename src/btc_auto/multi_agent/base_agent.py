from __future__ import annotations

from src.multi_agent.base_agent import BaseAgent as _BaseAgent


class BaseAgent(_BaseAgent):
    """btc_auto compatibility BaseAgent with deterministic backoff."""

    def _compute_backoff(self) -> float:
        if self._consecutive_errors == 0:
            return self.interval
        return min(self.interval * (2 ** self._consecutive_errors), 300.0)


__all__ = ["BaseAgent"]
