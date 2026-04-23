from __future__ import annotations

from src.multi_agent.base_agent import BaseAgent


class _DummyAgent(BaseAgent):
    async def evaluate(self):  # type: ignore[override]
        return None


def test_backoff_increases_with_errors() -> None:
    agent = _DummyAgent("test", interval=10.0)

    agent._consecutive_errors = 0
    assert agent._compute_backoff() == 10.0

    agent._consecutive_errors = 1
    assert agent._compute_backoff() >= 20.0

    agent._consecutive_errors = 3
    assert agent._compute_backoff() >= 80.0


def test_backoff_has_jitter() -> None:
    agent = _DummyAgent("test", interval=10.0)
    agent._consecutive_errors = 2

    samples = {agent._compute_backoff() for _ in range(12)}
    assert len(samples) > 1


def test_backoff_cap_is_300_plus_jitter_cap() -> None:
    agent = _DummyAgent("test", interval=300.0)
    agent._consecutive_errors = 10

    assert agent._compute_backoff() <= 330.0
