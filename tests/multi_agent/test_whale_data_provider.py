from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Literal, cast

import pytest

from src.ingestion.gamma_client import GammaAPIError, PolymarketGammaClient, RawMarket
from src.multi_agent.providers.whale_data_provider import (
    WhaleDataProvider,
    WhaleDataProviderConfig,
    _CachedMarket,
)
from src.wallet_copy.models import WalletProfile, WalletTrade, utc_now
from src.wallet_copy.repository import WalletCopyRepository


def _wallet(address: str, score: float) -> WalletProfile:
    return WalletProfile(address=address, score=score)


def _trade(wallet: str, market: str, side: Literal["YES", "NO"]) -> WalletTrade:
    now = utc_now()
    return WalletTrade(
        id=f"{wallet}-{market}-{side}",
        wallet_address=wallet,
        market_id=market,
        side=side,
        entry_price=0.5,
        exit_price=None,
        size=10.0,
        stake_usdc=100.0,
        outcome="OPEN",
        pnl_usdc=None,
        opened_at=now,
        closed_at=None,
        data_source="dune",
    )


def _market(market_id: str, question: str, yes_price: float) -> RawMarket:
    return RawMarket(
        market_id=market_id,
        condition_id=f"cond-{market_id}",
        question=question,
        yes_price=yes_price,
        liquidity=5000.0,
        volume=1000.0,
        closes_at=datetime.now(timezone.utc) + timedelta(hours=2),
        token_yes=f"yes-{market_id}",
        token_no=f"no-{market_id}",
    )


class _FakeRepository:
    def __init__(
        self,
        *,
        profiles: list[WalletProfile],
        trades_by_wallet: dict[str, list[WalletTrade]],
        raise_for_wallets: set[str] | None = None,
    ) -> None:
        self._profiles = profiles
        self._trades_by_wallet = trades_by_wallet
        self._raise_for_wallets = raise_for_wallets or set()

    def list_all_wallet_profiles(self) -> list[WalletProfile]:
        return list(self._profiles)

    def get_recent_trades_for_wallet(
        self,
        wallet_address: str,
        *,
        within_minutes: int,
    ) -> list[WalletTrade]:
        _ = within_minutes
        if wallet_address in self._raise_for_wallets:
            raise RuntimeError(f"simulated DynamoDB error for {wallet_address}")
        return list(self._trades_by_wallet.get(wallet_address, []))


class _FakeGammaClient(PolymarketGammaClient):
    def __init__(
        self,
        markets: dict[str, RawMarket | None],
        *,
        raise_for_markets: set[str] | None = None,
    ) -> None:
        super().__init__()
        self._markets = markets
        self._raise_for_markets = raise_for_markets or set()
        self.calls: dict[str, int] = {}

    async def fetch_market_by_id(self, market_id: str) -> RawMarket | None:
        self.calls[market_id] = self.calls.get(market_id, 0) + 1
        if market_id in self._raise_for_markets:
            raise GammaAPIError(f"simulated Gamma error for {market_id}")
        return self._markets.get(market_id)


# ---------------------------------------------------------------------------
# Existing tests (unchanged behaviour)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_whale_data_provider_aggregates_by_market_and_side() -> None:
    repo = _FakeRepository(
        profiles=[
            _wallet("0xw1", 80.0),
            _wallet("0xw2", 75.0),
            _wallet("0xw3", 55.0),
        ],
        trades_by_wallet={
            "0xw1": [_trade("0xw1", "m1", "YES"), _trade("0xw1", "m2", "NO")],
            "0xw2": [_trade("0xw2", "m1", "YES"), _trade("0xw2", "m2", "YES")],
            "0xw3": [_trade("0xw3", "m1", "NO")],
        },
    )
    gamma = _FakeGammaClient(
        {
            "m1": _market("m1", "Question 1", 0.61),
            "m2": _market("m2", "Question 2", 0.48),
        }
    )

    provider = WhaleDataProvider(
        repository=cast(WalletCopyRepository, repo),
        gamma_client=gamma,
        config=WhaleDataProviderConfig(min_wallet_score=60.0),
    )
    rows = await provider()
    rows_by_market = {row["market_id"]: row for row in rows}

    assert set(rows_by_market) == {"m1", "m2"}
    assert rows_by_market["m1"]["dominant_side"] == "YES"
    assert rows_by_market["m1"]["whale_count"] == 2
    assert rows_by_market["m2"]["dominant_side"] == "YES"
    assert rows_by_market["m2"]["whale_count"] == 1
    assert rows_by_market["m1"]["question"] == "Question 1"
    assert rows_by_market["m2"]["yes_price"] == pytest.approx(0.48)


@pytest.mark.asyncio
async def test_whale_data_provider_reuses_market_cache_within_ttl() -> None:
    repo = _FakeRepository(
        profiles=[_wallet("0xw1", 80.0)],
        trades_by_wallet={"0xw1": [_trade("0xw1", "m1", "YES")]},
    )
    gamma = _FakeGammaClient({"m1": _market("m1", "Cached question", 0.52)})

    provider = WhaleDataProvider(
        repository=cast(WalletCopyRepository, repo),
        gamma_client=gamma,
        config=WhaleDataProviderConfig(market_cache_ttl_seconds=600),
    )

    first = await provider()
    second = await provider()

    assert len(first) == 1
    assert len(second) == 1
    assert gamma.calls.get("m1") == 1


@pytest.mark.asyncio
async def test_whale_data_provider_get_candidates_returns_source_metadata() -> None:
    repo = _FakeRepository(
        profiles=[_wallet("0xw1", 80.0)],
        trades_by_wallet={"0xw1": [_trade("0xw1", "m1", "YES")]},
    )
    gamma = _FakeGammaClient({"m1": _market("m1", "Question 1", 0.61)})
    provider = WhaleDataProvider(
        repository=cast(WalletCopyRepository, repo),
        gamma_client=gamma,
        config=WhaleDataProviderConfig(min_wallet_score=60.0),
    )

    candidates = await provider.get_candidates()

    assert len(candidates) == 1
    assert candidates[0].source_agent == "whale_hunter"
    assert candidates[0].metadata["whale_count"] == 1


# ---------------------------------------------------------------------------
# Fix 1: asyncio.gather — gamma error on one market does not block others
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_gamma_error_on_one_market_does_not_block_others() -> None:
    """GammaAPIError for m_bad must be swallowed; m_good still appears in output."""
    repo = _FakeRepository(
        profiles=[_wallet("0xw1", 80.0)],
        trades_by_wallet={
            "0xw1": [_trade("0xw1", "m_good", "YES"), _trade("0xw1", "m_bad", "YES")],
        },
    )
    gamma = _FakeGammaClient(
        {"m_good": _market("m_good", "Good market", 0.55)},
        raise_for_markets={"m_bad"},
    )

    provider = WhaleDataProvider(
        repository=cast(WalletCopyRepository, repo),
        gamma_client=gamma,
    )
    rows = await provider()
    market_ids = {r["market_id"] for r in rows}

    assert "m_good" in market_ids
    assert "m_bad" not in market_ids


@pytest.mark.asyncio
async def test_all_markets_fetched_in_parallel() -> None:
    """All N markets must be fetched regardless of order; gather issues all calls."""
    n = 5
    repo = _FakeRepository(
        profiles=[_wallet("0xw1", 80.0)],
        trades_by_wallet={
            "0xw1": [_trade("0xw1", f"m{i}", "YES") for i in range(n)],
        },
    )
    gamma = _FakeGammaClient({f"m{i}": _market(f"m{i}", f"Q{i}", 0.5) for i in range(n)})

    provider = WhaleDataProvider(
        repository=cast(WalletCopyRepository, repo),
        gamma_client=gamma,
    )
    rows = await provider()

    assert len(rows) == n
    assert all(gamma.calls.get(f"m{i}", 0) == 1 for i in range(n))


# ---------------------------------------------------------------------------
# Fix 2: total_whale_count includes both sides
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_total_whale_count_includes_both_sides() -> None:
    """2 YES + 1 NO → total=3, dominant_count=2."""
    repo = _FakeRepository(
        profiles=[
            _wallet("0xw1", 80.0),
            _wallet("0xw2", 75.0),
            _wallet("0xw3", 70.0),
        ],
        trades_by_wallet={
            "0xw1": [_trade("0xw1", "m1", "YES")],
            "0xw2": [_trade("0xw2", "m1", "YES")],
            "0xw3": [_trade("0xw3", "m1", "NO")],
        },
    )
    gamma = _FakeGammaClient({"m1": _market("m1", "Q1", 0.6)})

    provider = WhaleDataProvider(
        repository=cast(WalletCopyRepository, repo),
        gamma_client=gamma,
    )
    rows = await provider()

    assert len(rows) == 1
    row = rows[0]
    assert row["dominant_side"] == "YES"
    assert row["whale_count"] == 2
    assert row["dominant_whale_count"] == 2
    assert row["total_whale_count"] == 3


@pytest.mark.asyncio
async def test_dominant_whale_count_matches_larger_side() -> None:
    """1 YES + 2 NO → dominant=NO, dominant_count=2, total=3."""
    repo = _FakeRepository(
        profiles=[
            _wallet("0xw1", 80.0),
            _wallet("0xw2", 75.0),
            _wallet("0xw3", 70.0),
        ],
        trades_by_wallet={
            "0xw1": [_trade("0xw1", "m1", "YES")],
            "0xw2": [_trade("0xw2", "m1", "NO")],
            "0xw3": [_trade("0xw3", "m1", "NO")],
        },
    )
    gamma = _FakeGammaClient({"m1": _market("m1", "Q1", 0.4)})

    provider = WhaleDataProvider(
        repository=cast(WalletCopyRepository, repo),
        gamma_client=gamma,
    )
    rows = await provider()

    assert len(rows) == 1
    row = rows[0]
    assert row["dominant_side"] == "NO"
    assert row["dominant_whale_count"] == 2
    assert row["total_whale_count"] == 3


# ---------------------------------------------------------------------------
# Fix 3: per-wallet error isolation
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_wallet_dynamo_error_is_isolated() -> None:
    """If one wallet raises during trade fetch, remaining wallets still contribute."""
    repo = _FakeRepository(
        profiles=[
            _wallet("0xgood", 80.0),
            _wallet("0xbad", 75.0),
        ],
        trades_by_wallet={
            "0xgood": [_trade("0xgood", "m1", "YES")],
        },
        raise_for_wallets={"0xbad"},
    )
    gamma = _FakeGammaClient({"m1": _market("m1", "Q1", 0.55)})

    provider = WhaleDataProvider(
        repository=cast(WalletCopyRepository, repo),
        gamma_client=gamma,
    )
    rows = await provider()

    # 0xgood's trade must still appear despite 0xbad failing
    assert len(rows) == 1
    assert rows[0]["market_id"] == "m1"
    assert rows[0]["whale_count"] == 1


@pytest.mark.asyncio
async def test_all_wallets_raising_returns_empty() -> None:
    """If every wallet raises, provider returns [] without propagating exceptions."""
    repo = _FakeRepository(
        profiles=[_wallet("0xbad", 80.0)],
        trades_by_wallet={},
        raise_for_wallets={"0xbad"},
    )
    gamma = _FakeGammaClient({})

    provider = WhaleDataProvider(
        repository=cast(WalletCopyRepository, repo),
        gamma_client=gamma,
    )
    rows = await provider()

    assert rows == []


# ---------------------------------------------------------------------------
# Fix 8: cache eviction removes stale entries
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_stale_cache_entries_are_evicted() -> None:
    """Entries older than TTL must be removed from _market_cache on next access."""
    repo = _FakeRepository(
        profiles=[_wallet("0xw1", 80.0)],
        trades_by_wallet={"0xw1": [_trade("0xw1", "m1", "YES")]},
    )
    gamma = _FakeGammaClient({"m1": _market("m1", "Q1", 0.5)})

    provider = WhaleDataProvider(
        repository=cast(WalletCopyRepository, repo),
        gamma_client=gamma,
        config=WhaleDataProviderConfig(market_cache_ttl_seconds=300),
    )

    # Seed the cache with a stale entry
    stale_time = datetime.now(timezone.utc) - timedelta(seconds=400)
    provider._market_cache["m1"] = _CachedMarket(
        raw=_market("m1", "stale", 0.1),
        fetched_at=stale_time,
    )

    await provider()

    # After the call, stale entry is gone and fresh one was written
    assert "m1" in provider._market_cache
    assert provider._market_cache["m1"].raw.question == "Q1"
    # Gamma was called once to replace the stale entry
    assert gamma.calls.get("m1") == 1


@pytest.mark.asyncio
async def test_fresh_cache_entry_is_not_evicted() -> None:
    """Entries within TTL must not be removed and must not trigger a new fetch."""
    repo = _FakeRepository(
        profiles=[_wallet("0xw1", 80.0)],
        trades_by_wallet={"0xw1": [_trade("0xw1", "m1", "YES")]},
    )
    gamma = _FakeGammaClient({"m1": _market("m1", "Q1", 0.5)})

    provider = WhaleDataProvider(
        repository=cast(WalletCopyRepository, repo),
        gamma_client=gamma,
        config=WhaleDataProviderConfig(market_cache_ttl_seconds=300),
    )

    fresh_time = datetime.now(timezone.utc) - timedelta(seconds=10)
    provider._market_cache["m1"] = _CachedMarket(
        raw=_market("m1", "fresh_question", 0.7),
        fetched_at=fresh_time,
    )

    rows = await provider()

    assert rows[0]["question"] == "fresh_question"
    assert gamma.calls.get("m1", 0) == 0


# ---------------------------------------------------------------------------
# Shared pool pool=None branch (provider called with no pool argument)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_candidates_accepts_none_pool() -> None:
    """get_candidates(pool=None) must behave the same as get_candidates()."""
    repo = _FakeRepository(
        profiles=[_wallet("0xw1", 80.0)],
        trades_by_wallet={"0xw1": [_trade("0xw1", "m1", "YES")]},
    )
    gamma = _FakeGammaClient({"m1": _market("m1", "Q1", 0.6)})
    provider = WhaleDataProvider(
        repository=cast(WalletCopyRepository, repo),
        gamma_client=gamma,
    )

    candidates = await provider.get_candidates(pool=None)

    assert len(candidates) == 1
    assert candidates[0].market_id == "m1"
