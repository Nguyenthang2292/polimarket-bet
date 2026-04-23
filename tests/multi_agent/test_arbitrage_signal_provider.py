from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging

import pytest

from src.ingestion.gamma_client import PolymarketGammaClient, RawMarket
from src.multi_agent.providers.arbitrage_signal_provider import (
    ArbitrageSignalProvider,
    ArbitrageSignalProviderConfig,
)


def _market(
    *,
    market_id: str,
    yes_price: float,
    no_price: float,
    best_bid: float = 0.0,
    best_ask: float = 0.0,
    liquidity: float = 10_000.0,
) -> RawMarket:
    return RawMarket(
        market_id=market_id,
        condition_id=f"cond-{market_id}",
        question=f"Question {market_id}",
        yes_price=yes_price,
        liquidity=liquidity,
        volume=5_000.0,
        closes_at=datetime.now(timezone.utc) + timedelta(hours=2),
        token_yes=f"yes-{market_id}",
        token_no=f"no-{market_id}",
        no_price=no_price,
        best_bid=best_bid,
        best_ask=best_ask,
    )


class _FakeGammaClient(PolymarketGammaClient):
    def __init__(self, markets: list[RawMarket]) -> None:
        super().__init__()
        self._markets = markets
        self.fetch_calls = 0
        self.last_kwargs: dict[str, object] = {}

    async def fetch_markets(self, **_kwargs) -> list[RawMarket]:
        self.fetch_calls += 1
        self.last_kwargs = dict(_kwargs)
        return list(self._markets)


def test_arbitrage_signal_provider_default_fetch_limit_is_reduced_for_overlap_refresh() -> None:
    assert ArbitrageSignalProviderConfig().fetch_limit == 50


@pytest.mark.asyncio
async def test_arbitrage_signal_provider_returns_top_market_signal() -> None:
    gamma = _FakeGammaClient(
        [
            _market(market_id="m-low", yes_price=0.46, no_price=0.53, best_bid=0.40, best_ask=0.43),
            _market(market_id="m-top", yes_price=0.30, no_price=0.65, best_bid=0.25, best_ask=0.37),
        ]
    )
    provider = ArbitrageSignalProvider(gamma_client=gamma)

    signal = await provider()

    assert signal is not None
    assert signal["market_id"] == "m-top"
    assert signal["direction"] == "YES"
    assert signal["confidence"] == pytest.approx(1.0)
    assert signal["size"] == 0.0
    assert signal["spread_pct"] == pytest.approx(1.0)
    assert gamma.fetch_calls == 1


@pytest.mark.asyncio
async def test_arbitrage_get_candidates_returns_all_eligible_focus_candidates() -> None:
    gamma = _FakeGammaClient(
        [
            _market(market_id="m-top", yes_price=0.30, no_price=0.65, best_bid=0.25, best_ask=0.37),
            _market(market_id="m-mid", yes_price=0.45, no_price=0.52, best_bid=0.40, best_ask=0.43),
            _market(market_id="m-illiquid", yes_price=0.30, no_price=0.65, liquidity=10.0),
        ]
    )
    provider = ArbitrageSignalProvider(
        gamma_client=gamma,
        config=ArbitrageSignalProviderConfig(min_spread_pct=0.01, min_liquidity=1_000.0),
    )

    candidates = await provider.get_candidates()

    assert [item.market_id for item in candidates] == ["m-top", "m-mid"]
    assert candidates[0].source_agent == "arbitrage"
    assert candidates[0].metadata["direction"] == "YES"
    assert candidates[0].metadata["spread_pct"] == pytest.approx(1.0)


@pytest.mark.asyncio
async def test_arbitrage_signal_provider_returns_none_when_below_threshold_or_liquidity() -> None:
    gamma = _FakeGammaClient(
        [
            _market(market_id="m-illiquid", yes_price=0.30, no_price=0.65, liquidity=500.0),
            _market(market_id="m-weak", yes_price=0.49, no_price=0.50, best_bid=0.49, best_ask=0.50),
        ]
    )
    provider = ArbitrageSignalProvider(
        gamma_client=gamma,
        config=ArbitrageSignalProviderConfig(min_spread_pct=0.20, min_liquidity=1_000.0),
    )

    assert await provider() is None


@pytest.mark.asyncio
async def test_arbitrage_get_candidates_uses_fetch_limit() -> None:
    gamma = _FakeGammaClient(
        [_market(market_id="m-top", yes_price=0.30, no_price=0.65, best_bid=0.25, best_ask=0.37)]
    )
    provider = ArbitrageSignalProvider(
        gamma_client=gamma,
        config=ArbitrageSignalProviderConfig(fetch_limit=321, min_spread_pct=0.01),
    )

    await provider.get_candidates()

    assert gamma.last_kwargs["limit"] == 321


@pytest.mark.asyncio
async def test_arbitrage_signal_provider_uses_p1_only_when_p2_is_zero() -> None:
    gamma = _FakeGammaClient(
        [
            _market(market_id="m1", yes_price=0.30, no_price=0.65, best_bid=0.0, best_ask=0.0),
        ]
    )
    provider = ArbitrageSignalProvider(
        gamma_client=gamma,
        config=ArbitrageSignalProviderConfig(p1_weight=1.0, p2_weight=0.0, min_spread_pct=0.01),
    )

    signal = await provider()

    assert signal is not None
    assert signal["confidence"] == pytest.approx(1.0)
    assert signal["direction"] == "YES"


def test_arbitrage_signal_provider_raises_when_all_weights_are_zero() -> None:
    with pytest.raises(ValueError, match="non-zero weight"):
        ArbitrageSignalProvider(
            gamma_client=_FakeGammaClient([]),
            config=ArbitrageSignalProviderConfig(p1_weight=0.0, p2_weight=0.0),
        )


# ---------------------------------------------------------------------------
# Fix 1: logging — __call__() emits structured log at INFO
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_arbitrage_logs_no_candidates(caplog: pytest.LogCaptureFixture) -> None:
    """When all markets are illiquid, logs arbitrage_provider no_candidates at INFO."""
    gamma = _FakeGammaClient(
        [_market(market_id="illiquid", yes_price=0.40, no_price=0.55, liquidity=100.0)]
    )
    provider = ArbitrageSignalProvider(
        gamma_client=gamma,
        config=ArbitrageSignalProviderConfig(min_liquidity=1_000.0),
    )

    with caplog.at_level(logging.INFO, logger="src.multi_agent.providers.arbitrage_signal_provider"):
        await provider()

    assert any("arbitrage_provider no_candidates" in r.message for r in caplog.records)


@pytest.mark.asyncio
async def test_arbitrage_logs_signal_emitted(caplog: pytest.LogCaptureFixture) -> None:
    """When a signal is emitted, logs arbitrage_provider_signal_emitted at INFO."""
    gamma = _FakeGammaClient(
        [_market(market_id="m1", yes_price=0.30, no_price=0.65)]
    )
    provider = ArbitrageSignalProvider(
        gamma_client=gamma,
        config=ArbitrageSignalProviderConfig(min_spread_pct=0.01),
    )

    with caplog.at_level(logging.INFO, logger="src.multi_agent.providers.arbitrage_signal_provider"):
        await provider()

    assert any("arbitrage_provider_signal_emitted" in r.message for r in caplog.records)


# ---------------------------------------------------------------------------
# Fix 3 & 4: composite normalization and direction tie-break
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_arbitrage_composite_normalizes_with_custom_weights() -> None:
    """Composite score must be in [0, 1] even when p1_weight + p2_weight != 1.0."""
    gamma = _FakeGammaClient(
        [_market(market_id="m1", yes_price=0.30, no_price=0.65, best_bid=0.20, best_ask=0.40)]
    )
    provider = ArbitrageSignalProvider(
        gamma_client=gamma,
        config=ArbitrageSignalProviderConfig(p1_weight=2.0, p2_weight=1.0, min_spread_pct=0.01),
    )

    signal = await provider()

    assert signal is not None
    assert 0.0 <= signal["confidence"] <= 1.0


@pytest.mark.asyncio
async def test_arbitrage_direction_tie_break_yes_when_price_below_half() -> None:
    """When yes_price == implied_yes and yes_price < 0.5, direction must be YES."""
    # yes_price=0.40, no_price=0.60 → implied_yes = 1.0 - 0.60 = 0.40 == yes_price → tie
    # yes_price=0.40 < 0.5 → fallback = YES
    gamma = _FakeGammaClient(
        [_market(market_id="tie-low", yes_price=0.40, no_price=0.60)]
    )
    provider = ArbitrageSignalProvider(
        gamma_client=gamma,
        config=ArbitrageSignalProviderConfig(p1_weight=1.0, p2_weight=0.0, min_spread_pct=0.0),
    )

    signal = await provider()

    assert signal is not None
    assert signal["direction"] == "YES"


@pytest.mark.asyncio
async def test_arbitrage_direction_tie_break_no_when_price_above_half() -> None:
    """When yes_price == implied_yes and yes_price > 0.5, direction must be NO."""
    # yes_price=0.60, no_price=0.40 → implied_yes = 1.0 - 0.40 = 0.60 == yes_price → tie
    # yes_price=0.60 > 0.5 → fallback = NO
    gamma = _FakeGammaClient(
        [_market(market_id="tie-high", yes_price=0.60, no_price=0.40)]
    )
    provider = ArbitrageSignalProvider(
        gamma_client=gamma,
        config=ArbitrageSignalProviderConfig(p1_weight=1.0, p2_weight=0.0, min_spread_pct=0.0),
    )

    signal = await provider()

    assert signal is not None
    assert signal["direction"] == "NO"
