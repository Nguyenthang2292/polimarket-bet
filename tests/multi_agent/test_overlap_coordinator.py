from __future__ import annotations

import asyncio
from datetime import datetime, timezone

import pytest

from src.multi_agent.models import DomainPoolConfig
from src.multi_agent.overlap_coordinator import OverlapCoordinator
from src.multi_agent.overlap_models import MarketCandidate


class _StaticProvider:
    def __init__(self, candidates: list[MarketCandidate]) -> None:
        self._candidates = candidates

    async def get_candidates(self) -> list[MarketCandidate]:
        return list(self._candidates)

    async def __call__(self) -> list[dict[str, object]]:
        return []


class _FlakyProvider:
    def __init__(self, candidates: list[MarketCandidate]) -> None:
        self._candidates = candidates
        self._fail = False

    def fail_next(self) -> None:
        self._fail = True

    async def get_candidates(self) -> list[MarketCandidate]:
        if self._fail:
            raise RuntimeError("boom")
        return list(self._candidates)

    async def __call__(self) -> list[dict[str, object]]:
        return []


class _SlowProvider:
    async def get_candidates(self) -> list[MarketCandidate]:
        await asyncio.sleep(1.2)
        return [_candidate("slow", "news_reader", 1.0)]

    async def __call__(self) -> list[dict[str, object]]:
        return []


def _candidate(
    market_id: str,
    source_agent: str,
    base_score: float,
    *,
    tags: frozenset[str] | None = None,
) -> MarketCandidate:
    return MarketCandidate(
        market_id=market_id,
        source_agent=source_agent,
        base_score=base_score,
        yes_price=0.5,
        tags=tags or frozenset(),
        discovered_at=datetime.now(timezone.utc),
    )


@pytest.mark.asyncio
async def test_overlap_coordinator_refresh_builds_focus_set() -> None:
    provider_a = _StaticProvider(
        [
            _candidate("m1", "news_reader", 1.0),
            _candidate("m2", "news_reader", 0.4),
        ]
    )
    provider_b = _StaticProvider(
        [
            _candidate("m1", "sniper", 0.8),
            _candidate("m3", "sniper", 0.9),
        ]
    )
    coordinator = OverlapCoordinator(
        [provider_a, provider_b],
        focus_size=2,
        min_candidate_sources=1,
    )

    await coordinator.refresh()

    assert coordinator.focus_set == frozenset({"m1", "m3"})
    assert len(coordinator.focus_markets) == 2


@pytest.mark.asyncio
async def test_overlap_coordinator_focus_size_zero_selects_all_candidates() -> None:
    provider = _StaticProvider(
        [
            _candidate("m1", "news_reader", 1.0),
            _candidate("m2", "news_reader", 0.8),
            _candidate("m3", "sniper", 0.7),
        ]
    )
    coordinator = OverlapCoordinator([provider], focus_size=0)

    await coordinator.refresh()

    assert coordinator.focus_set == frozenset({"m1", "m2", "m3"})
    assert len(coordinator.focus_markets) == 3


@pytest.mark.asyncio
async def test_overlap_coordinator_honors_min_candidate_sources() -> None:
    provider_a = _StaticProvider([_candidate("m1", "news_reader", 1.0)])
    provider_b = _StaticProvider([_candidate("m2", "sniper", 1.0)])
    coordinator = OverlapCoordinator(
        [provider_a, provider_b],
        focus_size=4,
        min_candidate_sources=2,
    )

    await coordinator.refresh()

    assert coordinator.focus_set == frozenset()


@pytest.mark.asyncio
async def test_overlap_coordinator_keeps_last_snapshot_on_refresh_failure() -> None:
    provider = _FlakyProvider([_candidate("m1", "news_reader", 1.0)])
    coordinator = OverlapCoordinator([provider], focus_size=4)
    await coordinator.refresh()
    assert coordinator.focus_set == frozenset({"m1"})
    provider.fail_next()
    await coordinator.refresh()
    assert coordinator.focus_set == frozenset({"m1"})


@pytest.mark.asyncio
async def test_overlap_coordinator_skips_timed_out_provider_and_keeps_fast_results() -> None:
    fast = _StaticProvider([_candidate("m1", "news_reader", 1.0)])
    slow = _SlowProvider()
    coordinator = OverlapCoordinator(
        [fast, slow],
        focus_size=4,
        provider_timeout_seconds=1.0,
    )

    await coordinator.refresh()

    assert coordinator.focus_set == frozenset({"m1"})


@pytest.mark.asyncio
async def test_overlap_coordinator_assigns_domain_pool_from_tags() -> None:
    provider = _StaticProvider(
        [_candidate("m1", "news_reader", 1.0, tags=frozenset({"btc"}))]
    )
    coordinator = OverlapCoordinator(
        [provider],
        focus_size=4,
        domain_pools={
            "crypto": DomainPoolConfig(
                keywords=["btc", "eth"],
                agent_allowlist=["news_reader"],
            )
        },
    )

    await coordinator.refresh()

    assert coordinator.focus_markets[0].domain_pool == "crypto"
