from __future__ import annotations

import asyncio
from contextlib import suppress
from datetime import datetime, timezone
from typing import Any

import pytest

from src.multi_agent.agents.arbitrage_agent import ArbitrageAgent
from src.multi_agent.agents.copycat_agent import CopycatAgent
from src.multi_agent.base_agent import BaseAgent
from src.multi_agent.coverage_tracker import CoverageTracker
from src.multi_agent.event_bus import EventBus
from src.multi_agent.models import AgentRuntimeConfig, AgentSignal, SignalDirection
from src.multi_agent.overlap_models import MarketCandidate


class _NoFocusAgent(BaseAgent):
    def __init__(self) -> None:
        super().__init__(name="no_focus", interval=0.01)
        self.evaluate_calls = 0

    async def evaluate(self) -> AgentSignal | None:
        self.evaluate_calls += 1
        return None


class _FocusAgent(BaseAgent):
    def __init__(self) -> None:
        super().__init__(name="focus", interval=0.01)
        self.market_calls: list[str] = []

    async def evaluate(self) -> AgentSignal | None:
        return None

    async def evaluate_market(self, market_id: str, *, context: dict[str, Any]) -> AgentSignal | None:
        _ = context
        self.market_calls.append(market_id)
        return None


def _focus_context(_agent_name: str) -> dict[str, object]:
    return {
        "focus_set": frozenset({"m1", "m2"}),
        "focus_markets": ("m1", "m2"),
        "per_agent_focus_quota": 0,
    }


async def _run_briefly(agent: BaseAgent, tracker: CoverageTracker) -> None:
    task = asyncio.create_task(
        agent.run_loop(
            EventBus(),
            focus_context_provider=_focus_context,
            coverage_tracker=tracker,
            fallback_allow_uncoordinated=False,
        )
    )
    await asyncio.sleep(0.03)
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task


@pytest.mark.asyncio
async def test_noop_evaluate_market_is_not_counted_as_overlap_coverage() -> None:
    tracker = CoverageTracker()
    agent = _NoFocusAgent()

    await _run_briefly(agent, tracker)

    assert agent.evaluate_calls == 0
    assert tracker.covered_agents("m1", within_seconds=60) == 0


@pytest.mark.asyncio
async def test_real_evaluate_market_records_skip_coverage() -> None:
    tracker = CoverageTracker()
    agent = _FocusAgent()

    await _run_briefly(agent, tracker)

    assert agent.market_calls[:2] == ["m1", "m2"]
    assert tracker.covered_agents("m1", within_seconds=60) == 1
    assert tracker.covered_agents("m2", within_seconds=60) == 1


class _CandidateProvider:
    def __init__(self, candidates: list[MarketCandidate]) -> None:
        self._candidates = candidates

    async def get_candidates(self) -> list[MarketCandidate]:
        return list(self._candidates)

    async def __call__(self) -> None:
        return None


class _PopProvider:
    def __init__(self, signals: dict[str, dict[str, Any]]) -> None:
        self._signals = dict(signals)

    async def pop_signal_for_market(self, market_id: str) -> dict[str, Any] | None:
        return self._signals.pop(market_id, None)

    async def __call__(self) -> None:
        return None


def _candidate(market_id: str, *, source: str, metadata: dict[str, Any]) -> MarketCandidate:
    return MarketCandidate(
        market_id=market_id,
        source_agent=source,
        base_score=float(metadata.get("confidence", 0.8)),
        yes_price=0.5,
        metadata=metadata,
        discovered_at=datetime.now(timezone.utc),
    )


@pytest.mark.asyncio
async def test_arbitrage_agent_evaluate_market_uses_focus_candidate_metadata() -> None:
    provider = _CandidateProvider(
        [
            _candidate(
                "m1",
                source="arbitrage",
                metadata={
                    "direction": "YES",
                    "confidence": 0.7,
                    "size": 0.0,
                    "spread_pct": 0.07,
                },
            )
        ]
    )
    agent = ArbitrageAgent(
        interval=1.0,
        config=AgentRuntimeConfig(gemini_filter=False),
        gemini_client=None,
        raw_signal_provider=provider,  # type: ignore[arg-type]
    )

    signal = await agent.evaluate_market("m1", context={})

    assert signal is not None
    assert signal.market_id == "m1"
    assert signal.direction == SignalDirection.YES
    assert signal.metadata["spread_pct"] == pytest.approx(0.07)


@pytest.mark.asyncio
async def test_copycat_agent_evaluate_market_pops_target_market_signal() -> None:
    provider = _PopProvider(
        {
            "m1": {
                "market_id": "m1",
                "direction": "NO",
                "confidence": 0.9,
                "size": 12.0,
                "wallet": "0xabc",
            }
        }
    )
    agent = CopycatAgent(
        interval=1.0,
        config=AgentRuntimeConfig(gemini_filter=False),
        gemini_client=None,
        raw_signal_provider=provider,  # type: ignore[arg-type]
    )

    signal = await agent.evaluate_market("m1", context={})
    second = await agent.evaluate_market("m1", context={})

    assert signal is not None
    assert signal.market_id == "m1"
    assert signal.direction == SignalDirection.NO
    assert signal.metadata["wallet"] == "0xabc"
    assert second is None
