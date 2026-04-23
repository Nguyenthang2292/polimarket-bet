from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

from src.ingestion.gamma_client import PolymarketGammaClient, RawMarket
from src.multi_agent.providers.news_market_provider import NewsMarketProvider, NewsMarketProviderConfig


class _FakeGammaClient(PolymarketGammaClient):
    def __init__(self, markets: list[RawMarket]) -> None:
        super().__init__()
        self._markets = markets
        self.last_kwargs: dict[str, object] = {}

    async def fetch_markets(self, **_kwargs) -> list[RawMarket]:
        self.last_kwargs = dict(_kwargs)
        return self._markets


def _market(
    *,
    market_id: str,
    question: str = "Q?",
    yes_price: float = 0.5,
    liquidity: float = 5_000.0,
    volume: float = 1_000.0,
    closes_at: datetime,
) -> RawMarket:
    return RawMarket(
        market_id=market_id,
        condition_id=f"c-{market_id}",
        question=question,
        yes_price=yes_price,
        liquidity=liquidity,
        volume=volume,
        closes_at=closes_at,
        token_yes=f"yes-{market_id}",
        token_no=f"no-{market_id}",
    )


def test_news_market_provider_default_fetch_limit_is_reduced_for_overlap_refresh() -> None:
    assert NewsMarketProviderConfig().fetch_limit == 50


# ---------------------------------------------------------------------------
# Existing tests (unchanged behaviour)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_news_market_provider_filters_and_ranks() -> None:
    now = datetime.now(timezone.utc)

    m_top = RawMarket(
        market_id="top",
        condition_id="c-top",
        question="Top market",
        yes_price=0.50,
        liquidity=80_000,
        volume=1000.0,
        closes_at=now + timedelta(hours=2),
        token_yes="yes-top",
        token_no="no-top",
    )
    m_second = RawMarket(
        market_id="second",
        condition_id="c-second",
        question="Second market",
        yes_price=0.45,
        liquidity=10_000,
        volume=1000.0,
        closes_at=now + timedelta(hours=12),
        token_yes="yes-second",
        token_no="no-second",
    )
    m_expired = RawMarket(
        market_id="expired",
        condition_id="c-expired",
        question="Expired market",
        yes_price=0.50,
        liquidity=100_000,
        volume=1000.0,
        closes_at=now - timedelta(hours=1),
        token_yes="yes-expired",
        token_no="no-expired",
    )
    m_illiquid = RawMarket(
        market_id="illiquid",
        condition_id="c-illiquid",
        question="Illiquid market",
        yes_price=0.50,
        liquidity=200.0,
        volume=1000.0,
        closes_at=now + timedelta(hours=4),
        token_yes="yes-illiquid",
        token_no="no-illiquid",
    )

    provider = NewsMarketProvider(
        gamma_client=_FakeGammaClient([m_second, m_expired, m_top, m_illiquid]),
        config=NewsMarketProviderConfig(top_n=5, min_liquidity=500.0),
    )

    items = await provider()

    assert [item["id"] for item in items] == ["top", "second"]
    assert items[0]["question"] == "Top market"
    assert items[0]["yes_price"] == pytest.approx(0.50)
    assert isinstance(items[0]["end_date"], str)


@pytest.mark.asyncio
async def test_news_market_provider_top_n_limit() -> None:
    now = datetime.now(timezone.utc)
    markets = [
        RawMarket(
            market_id=f"m-{idx}",
            condition_id=f"c-{idx}",
            question=f"Market {idx}",
            yes_price=0.5,
            liquidity=5000.0 + idx,
            volume=100.0,
            closes_at=now + timedelta(hours=idx + 1),
            token_yes=f"yes-{idx}",
            token_no=f"no-{idx}",
        )
        for idx in range(5)
    ]

    provider = NewsMarketProvider(
        gamma_client=_FakeGammaClient(markets),
        config=NewsMarketProviderConfig(top_n=2),
    )

    items = await provider()
    assert len(items) == 2


@pytest.mark.asyncio
async def test_news_market_provider_uses_fetch_limit_when_loading_candidates() -> None:
    now = datetime.now(timezone.utc)
    gamma = _FakeGammaClient(
        [
            _market(
                market_id="m-1",
                closes_at=now + timedelta(hours=1),
            )
        ]
    )
    provider = NewsMarketProvider(
        gamma_client=gamma,
        config=NewsMarketProviderConfig(fetch_limit=123),
    )

    await provider.get_candidates()

    assert gamma.last_kwargs["limit"] == 123
    assert gamma.last_kwargs["order"] == "endDate"


@pytest.mark.asyncio
async def test_news_market_provider_get_candidates_returns_full_scored_pool() -> None:
    now = datetime.now(timezone.utc)
    markets = [
        RawMarket(
            market_id=f"m-{idx}",
            condition_id=f"c-{idx}",
            question=f"Market {idx}",
            yes_price=0.5,
            liquidity=5_000 + idx,
            volume=500.0,
            closes_at=now + timedelta(hours=idx + 1),
            token_yes=f"yes-{idx}",
            token_no=f"no-{idx}",
        )
        for idx in range(3)
    ]
    provider = NewsMarketProvider(
        gamma_client=_FakeGammaClient(markets),
        config=NewsMarketProviderConfig(top_n=1),
    )

    candidates = await provider.get_candidates()

    assert len(candidates) == 3
    assert all(item.source_agent == "news_reader" for item in candidates)
    assert all("question" in item.metadata for item in candidates)


# ---------------------------------------------------------------------------
# Fix 1: _normalize_market receives shared `now` — filter and score use same instant
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_normalize_market_uses_shared_now_for_filter_and_score() -> None:
    """A market expiring just-in-the-future must not be scored with negative hours."""
    fixed_now = datetime(2026, 4, 22, 12, 0, 0, tzinfo=timezone.utc)
    closes_at = fixed_now + timedelta(seconds=30)  # 30 seconds in the future

    market = _market(market_id="edge", closes_at=closes_at, liquidity=10_000.0)
    provider = NewsMarketProvider(
        gamma_client=_FakeGammaClient([market]),
    )

    # Patch datetime.now so the provider uses our fixed_now everywhere
    with patch(
        "src.multi_agent.providers.news_market_provider.datetime"
    ) as mock_dt:
        mock_dt.now.return_value = fixed_now
        mock_dt.side_effect = lambda *a, **kw: datetime(*a, **kw)
        candidates = await provider.get_candidates()

    # Market is 30 seconds in the future → must pass filter and score horizon ≈ 1.0
    assert len(candidates) == 1
    # hours_to_close = 30/3600 ≈ 0.0083 → horizon_component ≈ 1 - 0.0083/168 ≈ 0.9999
    assert candidates[0].base_score > 0.0


@pytest.mark.asyncio
async def test_expired_market_is_filtered_out_not_scored() -> None:
    """A market whose closes_at == now must be rejected by _normalize_market."""
    fixed_now = datetime(2026, 4, 22, 12, 0, 0, tzinfo=timezone.utc)
    closes_exactly_now = fixed_now  # closes_at <= now → must be filtered

    market = _market(market_id="exact", closes_at=closes_exactly_now, liquidity=10_000.0)
    provider = NewsMarketProvider(
        gamma_client=_FakeGammaClient([market]),
    )

    with patch(
        "src.multi_agent.providers.news_market_provider.datetime"
    ) as mock_dt:
        mock_dt.now.return_value = fixed_now
        mock_dt.side_effect = lambda *a, **kw: datetime(*a, **kw)
        candidates = await provider.get_candidates()

    assert candidates == []


@pytest.mark.asyncio
async def test_naive_datetime_gets_utc_timezone_applied() -> None:
    """A market with naive closes_at (no tzinfo) must be treated as UTC and not crash."""
    now = datetime.now(timezone.utc)
    naive_closes = (now + timedelta(hours=5)).replace(tzinfo=None)  # strip tzinfo

    market = _market(market_id="naive", closes_at=naive_closes, liquidity=10_000.0)
    provider = NewsMarketProvider(
        gamma_client=_FakeGammaClient([market]),
    )

    candidates = await provider.get_candidates()

    assert len(candidates) == 1
    # After normalization, closes_at must be tz-aware
    assert candidates[0].metadata["end_date"].endswith("+00:00")


# ---------------------------------------------------------------------------
# Fix 2: logging — __call__() emits candidates_passed at INFO level
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_call_logs_candidates_passed(caplog: pytest.LogCaptureFixture) -> None:
    now = datetime.now(timezone.utc)
    markets = [
        _market(market_id=f"m-{i}", closes_at=now + timedelta(hours=i + 1))
        for i in range(4)
    ]
    provider = NewsMarketProvider(
        gamma_client=_FakeGammaClient(markets),
        config=NewsMarketProviderConfig(top_n=2),
    )

    with caplog.at_level(logging.INFO, logger="src.multi_agent.providers.news_market_provider"):
        await provider()

    assert any("news_provider_candidates_passed=2" in record.message for record in caplog.records)


@pytest.mark.asyncio
async def test_call_logs_zero_when_no_candidates_pass(caplog: pytest.LogCaptureFixture) -> None:
    now = datetime.now(timezone.utc)
    markets = [
        _market(
            market_id="stale",
            closes_at=now - timedelta(hours=1),  # expired → filtered
        )
    ]
    provider = NewsMarketProvider(gamma_client=_FakeGammaClient(markets))

    with caplog.at_level(logging.INFO, logger="src.multi_agent.providers.news_market_provider"):
        result = await provider()

    assert result == []
    assert any("news_provider_candidates_passed=0" in record.message for record in caplog.records)
