from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Sequence

import pytest

from src.ingestion.gamma_client import PolymarketGammaClient, RawMarket
from src.multi_agent.models import SharedPoolConfig
from src.multi_agent.shared_market_pool import SharedMarketPool


def _raw_market(
    market_id: str,
    *,
    yes_price: float = 0.55,
    liquidity: float = 500.0,
    token_yes: str = "yes-token",
    hours_until_close: float = 24.0,
) -> RawMarket:
    return RawMarket(
        market_id=market_id,
        condition_id=f"cond-{market_id}",
        question=f"Q-{market_id}",
        yes_price=yes_price,
        liquidity=liquidity,
        volume=1000.0,
        closes_at=datetime.now(timezone.utc) + timedelta(hours=hours_until_close),
        token_yes=token_yes,
        token_no=f"no-{market_id}",
    )


class _FakeGammaClient(PolymarketGammaClient):
    def __init__(
        self,
        markets: list[RawMarket],
        *,
        raise_error: Exception | None = None,
        delay: float = 0.0,
    ) -> None:
        super().__init__()
        self._markets = markets
        self._raise_error = raise_error
        self._delay = delay
        self.call_count = 0

    async def fetch_markets(
        self,
        *,
        active_only: bool = True,
        order: str = "endDate",
        end_date_min: datetime | None = None,
        limit: int | None = None,
    ) -> list[RawMarket]:
        self.call_count += 1
        if self._delay > 0.0:
            await asyncio.sleep(self._delay)
        if self._raise_error is not None:
            raise self._raise_error
        return list(self._markets)


def _pool(
    gamma: PolymarketGammaClient,
    *,
    staleness_seconds: float = 30.0,
    min_liquidity: float = 0.0,
    fetch_limit: int = 100,
    timeout_seconds: float = 5.0,
) -> SharedMarketPool:
    return SharedMarketPool(
        gamma_client=gamma,
        config=SharedPoolConfig(
            enabled=True,
            fetch_limit=fetch_limit,
            min_liquidity=min_liquidity,
            staleness_seconds=staleness_seconds,
            order="endDate",
            timeout_seconds=timeout_seconds,
        ),
    )


# ---------------------------------------------------------------------------
# Staleness detection
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_pool_is_stale_when_never_refreshed() -> None:
    gamma = _FakeGammaClient([_raw_market("m1")])
    pool = _pool(gamma)
    assert pool.is_stale() is True


@pytest.mark.asyncio
async def test_pool_is_not_stale_immediately_after_refresh() -> None:
    gamma = _FakeGammaClient([_raw_market("m1")])
    pool = _pool(gamma, staleness_seconds=60.0)
    await pool.get_markets()
    assert pool.is_stale() is False


@pytest.mark.asyncio
async def test_pool_returns_cached_markets_before_staleness() -> None:
    gamma = _FakeGammaClient([_raw_market("m1")])
    pool = _pool(gamma, staleness_seconds=60.0)

    first = await pool.get_markets()
    second = await pool.get_markets()

    assert len(first) == 1
    assert len(second) == 1
    assert gamma.call_count == 1


# ---------------------------------------------------------------------------
# Fetch failure — keep previous cache, log error
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_pool_keeps_last_cache_on_fetch_failure() -> None:
    gamma_ok = _FakeGammaClient([_raw_market("m1")])
    pool = _pool(gamma_ok, staleness_seconds=0.0)
    await pool.get_markets()

    gamma_fail = _FakeGammaClient([], raise_error=RuntimeError("network down"))
    pool._gamma = gamma_fail
    pool._last_refresh_at = None  # force re-fetch

    result = await pool.get_markets()

    assert len(result) == 1
    assert pool.snapshot()["last_error"] is not None


@pytest.mark.asyncio
async def test_pool_times_out_and_keeps_last_cache() -> None:
    gamma_ok = _FakeGammaClient([_raw_market("m1")])
    pool = _pool(gamma_ok, staleness_seconds=0.0, timeout_seconds=5.0)
    await pool.get_markets()

    gamma_slow = _FakeGammaClient([], delay=2.0)
    pool._gamma = gamma_slow
    pool._config = SharedPoolConfig(
        enabled=True,
        fetch_limit=100,
        min_liquidity=0.0,
        staleness_seconds=0.0,
        timeout_seconds=0.05,
    )
    pool._last_refresh_at = None

    result = await pool.get_markets()

    assert len(result) == 1
    assert "TimeoutError" in str(pool.snapshot()["last_error"]) or pool.snapshot()["last_error"] is not None


# ---------------------------------------------------------------------------
# Pre-filters
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_pool_filters_out_yes_price_zero() -> None:
    gamma = _FakeGammaClient([_raw_market("m1", yes_price=0.0)])
    pool = _pool(gamma)
    result = await pool.get_markets()
    assert result == []


@pytest.mark.asyncio
async def test_pool_filters_out_yes_price_one() -> None:
    gamma = _FakeGammaClient([_raw_market("m1", yes_price=1.0)])
    pool = _pool(gamma)
    result = await pool.get_markets()
    assert result == []


@pytest.mark.asyncio
async def test_pool_keeps_yes_price_in_range() -> None:
    gamma = _FakeGammaClient([_raw_market("m1", yes_price=0.01), _raw_market("m2", yes_price=0.99)])
    pool = _pool(gamma)
    result = await pool.get_markets()
    assert len(result) == 2


@pytest.mark.asyncio
async def test_pool_filters_out_empty_token_yes() -> None:
    gamma = _FakeGammaClient([_raw_market("m1", token_yes="")])
    pool = _pool(gamma)
    result = await pool.get_markets()
    assert result == []


@pytest.mark.asyncio
async def test_pool_filters_out_closed_markets() -> None:
    gamma = _FakeGammaClient([_raw_market("m1", hours_until_close=-1.0)])
    pool = _pool(gamma)
    result = await pool.get_markets()
    assert result == []


@pytest.mark.asyncio
async def test_pool_filters_below_min_liquidity() -> None:
    gamma = _FakeGammaClient([_raw_market("m1", liquidity=50.0)])
    pool = _pool(gamma, min_liquidity=200.0)
    result = await pool.get_markets()
    assert result == []


# ---------------------------------------------------------------------------
# Disabled pool
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_disabled_pool_returns_empty_without_fetching() -> None:
    gamma = _FakeGammaClient([_raw_market("m1")])
    pool = SharedMarketPool(
        gamma_client=gamma,
        config=SharedPoolConfig(enabled=False),
    )
    result = await pool.get_markets()
    assert result == []
    assert gamma.call_count == 0


# ---------------------------------------------------------------------------
# Double-check locking (concurrent callers only fetch once)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_concurrent_callers_trigger_single_fetch() -> None:
    gamma = _FakeGammaClient([_raw_market("m1")], delay=0.02)
    pool = _pool(gamma, staleness_seconds=0.0)

    results = await asyncio.gather(*[pool.get_markets() for _ in range(5)])

    assert all(len(r) == 1 for r in results)
    assert gamma.call_count == 1


# ---------------------------------------------------------------------------
# snapshot() reflects state
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_snapshot_age_seconds_increases_after_fetch() -> None:
    gamma = _FakeGammaClient([_raw_market("m1")])
    pool = _pool(gamma, staleness_seconds=60.0)
    await pool.get_markets()
    snap = pool.snapshot()
    assert snap["count"] == 1
    assert snap["age_seconds"] is not None
    assert snap["age_seconds"] >= 0.0
