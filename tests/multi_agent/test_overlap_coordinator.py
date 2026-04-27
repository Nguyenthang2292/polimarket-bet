from __future__ import annotations

import asyncio
from datetime import datetime, timezone

import pytest

from src.ingestion.gamma_client import RawMarket
from src.multi_agent.models import DomainPoolConfig
from src.multi_agent.overlap_coordinator import OverlapCoordinator
from src.multi_agent.overlap_models import MarketCandidate


class _StaticProvider:
    def __init__(self, candidates: list[MarketCandidate]) -> None:
        self._candidates = candidates

    async def get_candidates(self, pool: list[RawMarket] | None = None) -> list[MarketCandidate]:
        _ = pool
        return list(self._candidates)

    async def __call__(self) -> list[dict[str, object]]:
        return []


class _FlakyProvider:
    def __init__(self, candidates: list[MarketCandidate]) -> None:
        self._candidates = candidates
        self._fail = False

    def fail_next(self) -> None:
        self._fail = True

    async def get_candidates(self, pool: list[RawMarket] | None = None) -> list[MarketCandidate]:
        _ = pool
        if self._fail:
            raise RuntimeError("boom")
        return list(self._candidates)

    async def __call__(self) -> list[dict[str, object]]:
        return []


class _SlowProvider:
    async def get_candidates(self, pool: list[RawMarket] | None = None) -> list[MarketCandidate]:
        _ = pool
        await asyncio.sleep(1.2)
        return [_candidate("slow", "news_reader", 1.0)]

    async def __call__(self) -> list[dict[str, object]]:
        return []


class _PoolAwareProvider:
    def __init__(self) -> None:
        self.pool_sizes: list[int] = []

    async def get_candidates(self, pool: list[RawMarket] | None = None) -> list[MarketCandidate]:
        self.pool_sizes.append(len(pool or []))
        return []

    async def __call__(self) -> list[dict[str, object]]:
        return []


class _SharedPool:
    def __init__(self, markets: list[RawMarket]) -> None:
        self._markets = markets
        self.calls = 0

    async def get_markets(self, *, force_refresh: bool = False) -> list[RawMarket]:
        _ = force_refresh
        self.calls += 1
        return list(self._markets)


def _raw_market(market_id: str) -> RawMarket:
    return RawMarket(
        market_id=market_id,
        condition_id=f"c-{market_id}",
        question=f"Q-{market_id}",
        yes_price=0.5,
        liquidity=1000.0,
        volume=1000.0,
        closes_at=datetime.now(timezone.utc),
        token_yes=f"yes-{market_id}",
        token_no=f"no-{market_id}",
    )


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


@pytest.mark.asyncio
async def test_overlap_coordinator_dynamic_focus_applies_threshold_and_limits() -> None:
    provider = _StaticProvider(
        [
            _candidate("m1", "news_reader", 0.95),
            _candidate("m2", "news_reader", 0.70),
            _candidate("m3", "news_reader", 0.52),
        ]
    )
    coordinator = OverlapCoordinator(
        [provider],
        dynamic_focus_enabled=True,
        focus_score_threshold=0.60,
        max_focus_size=2,
        min_focus_size=1,
    )

    await coordinator.refresh()

    assert coordinator.focus_set == frozenset({"m1", "m2"})


@pytest.mark.asyncio
async def test_overlap_coordinator_dynamic_focus_uses_min_focus_fallback() -> None:
    provider = _StaticProvider(
        [
            _candidate("m1", "news_reader", 0.40),
            _candidate("m2", "news_reader", 0.30),
            _candidate("m3", "news_reader", 0.20),
        ]
    )
    coordinator = OverlapCoordinator(
        [provider],
        dynamic_focus_enabled=True,
        focus_score_threshold=0.80,
        max_focus_size=10,
        min_focus_size=2,
    )

    await coordinator.refresh()

    assert coordinator.focus_set == frozenset({"m1", "m2"})


@pytest.mark.asyncio
async def test_overlap_coordinator_passes_shared_pool_to_providers() -> None:
    provider = _PoolAwareProvider()
    shared_pool = _SharedPool([_raw_market("m1"), _raw_market("m2")])
    coordinator = OverlapCoordinator(
        [provider],
        shared_market_pool=shared_pool,  # type: ignore[arg-type]
    )

    await coordinator.refresh()

    assert shared_pool.calls == 1
    assert provider.pool_sizes == [2]


@pytest.mark.asyncio
async def test_overlap_coordinator_no_shared_pool_passes_none_to_provider() -> None:
    """When shared_market_pool is None, providers receive pool=None (no keyword)."""
    provider = _PoolAwareProvider()
    coordinator = OverlapCoordinator(
        [provider],
        shared_market_pool=None,
    )

    await coordinator.refresh()

    # _PoolAwareProvider.get_candidates appends len(pool or []) — None → 0
    assert provider.pool_sizes == [0]
