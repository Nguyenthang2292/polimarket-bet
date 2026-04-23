from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from src.ingestion.gamma_client import PolymarketGammaClient, RawMarket
from src.multi_agent.providers.sniper_signal_provider import (
    SniperSignalProvider,
    SniperSignalProviderConfig,
)


def _market(
    *,
    market_id: str,
    question: str,
    yes_price: float,
    liquidity: float = 10_000.0,
    volume: float = 20_000.0,
) -> RawMarket:
    return RawMarket(
        market_id=market_id,
        condition_id=f"cond-{market_id}",
        question=question,
        yes_price=yes_price,
        liquidity=liquidity,
        volume=volume,
        closes_at=datetime.now(timezone.utc) + timedelta(hours=2),
        token_yes=f"yes-{market_id}",
        token_no=f"no-{market_id}",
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


# ---------------------------------------------------------------------------
# Existing tests (unchanged behaviour)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_sniper_signal_provider_returns_ranked_candidates() -> None:
    gamma = _FakeGammaClient(
        [
            _market(market_id="m-a", question="BTC trend today?", yes_price=0.72),
            _market(market_id="m-b", question="BTC break 100k?", yes_price=0.80),
            _market(market_id="m-c", question="ETH trend today?", yes_price=0.90),
        ]
    )
    provider = SniperSignalProvider(gamma_client=gamma)

    signals = await provider()

    assert [item["market_id"] for item in signals] == ["m-c", "m-b", "m-a"]
    assert signals[0]["direction"] == "YES"
    assert signals[0]["confidence"] == pytest.approx((0.40 - 0.20) / (0.5 - 0.20))
    assert signals[0]["size"] == 0.0
    assert signals[0]["indicators"] == {}
    assert gamma.fetch_calls == 1


@pytest.mark.asyncio
async def test_sniper_signal_provider_returns_empty_list_when_no_candidate_passes() -> None:
    gamma = _FakeGammaClient(
        [
            _market(market_id="m-a", question="BTC trend today?", yes_price=0.60),
            _market(market_id="m-b", question="ETH trend today?", yes_price=0.69),
            _market(
                market_id="m-c",
                question="BTC break soon?",
                yes_price=0.90,
                liquidity=500.0,
                volume=10_000.0,
            ),
        ]
    )
    provider = SniperSignalProvider(gamma_client=gamma)

    assert await provider() == []


@pytest.mark.asyncio
async def test_sniper_get_candidates_uses_fetch_limit() -> None:
    gamma = _FakeGammaClient(
        [_market(market_id="m-a", question="BTC trend today?", yes_price=0.72)]
    )
    provider = SniperSignalProvider(
        gamma_client=gamma,
        config=SniperSignalProviderConfig(fetch_limit=222),
    )

    await provider.get_candidates()

    assert gamma.last_kwargs["limit"] == 222


@pytest.mark.asyncio
async def test_sniper_signal_provider_maps_no_direction_for_price_below_half() -> None:
    gamma = _FakeGammaClient(
        [
            _market(market_id="m-a", question="BTC dip this week?", yes_price=0.28),
        ]
    )
    provider = SniperSignalProvider(gamma_client=gamma)

    signal = (await provider())[0]

    assert signal["direction"] == "NO"
    assert signal["confidence"] == pytest.approx((0.22 - 0.20) / (0.5 - 0.20))


@pytest.mark.asyncio
async def test_sniper_signal_provider_get_candidates_returns_focus_metadata() -> None:
    gamma = _FakeGammaClient(
        [
            _market(market_id="m-a", question="BTC trend today?", yes_price=0.72),
        ]
    )
    provider = SniperSignalProvider(gamma_client=gamma)

    candidates = await provider.get_candidates()

    assert len(candidates) == 1
    assert candidates[0].market_id == "m-a"
    assert candidates[0].source_agent == "sniper"
    assert candidates[0].metadata["direction"] == "YES"


def test_sniper_signal_provider_confidence_clamps_when_min_gap_zero() -> None:
    provider = SniperSignalProvider(
        gamma_client=_FakeGammaClient([]),
        config=SniperSignalProviderConfig(min_gap=0.0),
    )

    assert provider._compute_confidence(1.0) == pytest.approx(1.0)
    assert provider._compute_confidence(0.5) == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# Fix 1: question field present in __call__() output and get_candidates() metadata
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_question_is_included_in_signal_output() -> None:
    """__call__() output must contain question text from the market."""
    gamma = _FakeGammaClient(
        [_market(market_id="m-a", question="Will ETH reach $5k by end of year?", yes_price=0.85)]
    )
    provider = SniperSignalProvider(gamma_client=gamma)

    signals = await provider()

    assert len(signals) == 1
    assert signals[0]["question"] == "Will ETH reach $5k by end of year?"


@pytest.mark.asyncio
async def test_question_is_present_in_candidate_metadata() -> None:
    """get_candidates() metadata must carry question so consumers can access it."""
    gamma = _FakeGammaClient(
        [_market(market_id="m-a", question="BTC dominance above 50%?", yes_price=0.75)]
    )
    provider = SniperSignalProvider(gamma_client=gamma)

    candidates = await provider.get_candidates()

    assert candidates[0].metadata["question"] == "BTC dominance above 50%?"


# ---------------------------------------------------------------------------
# Fix 3: _compute_confidence() single-line clamp — edge cases
# ---------------------------------------------------------------------------

def test_compute_confidence_returns_zero_at_min_gap_boundary() -> None:
    """gap == min_gap is not strictly greater-than — confidence must be 0.0."""
    provider = SniperSignalProvider(
        gamma_client=_FakeGammaClient([]),
        config=SniperSignalProviderConfig(min_gap=0.20),
    )
    # yes_price=0.70 → gap=0.20 == min_gap → not strictly greater → 0.0
    assert provider._compute_confidence(0.70) == pytest.approx(0.0)


def test_compute_confidence_clamps_to_one_at_max_gap() -> None:
    """yes_price=0 or 1 (gap=0.5) must clamp to exactly 1.0."""
    provider = SniperSignalProvider(
        gamma_client=_FakeGammaClient([]),
        config=SniperSignalProviderConfig(min_gap=0.20),
    )
    assert provider._compute_confidence(0.0) == pytest.approx(1.0)
    assert provider._compute_confidence(1.0) == pytest.approx(1.0)


# ---------------------------------------------------------------------------
# Fix 4: top_n cap — output is bounded
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_top_n_caps_returned_candidates() -> None:
    """When more than top_n markets pass the filter, only top_n are returned sorted by gap."""
    markets = [
        _market(market_id=f"m-{i}", question=f"Q{i}", yes_price=0.71 + i * 0.01)
        for i in range(8)
    ]
    gamma = _FakeGammaClient(markets)
    provider = SniperSignalProvider(
        gamma_client=gamma,
        config=SniperSignalProviderConfig(top_n=3),
    )

    signals = await provider()

    assert len(signals) == 3
    # Top-3 by gap should be the 3 markets with highest yes_price
    assert signals[0]["market_id"] == "m-7"
    assert signals[1]["market_id"] == "m-6"
    assert signals[2]["market_id"] == "m-5"


@pytest.mark.asyncio
async def test_get_candidates_is_not_capped_by_top_n_for_overlap() -> None:
    markets = [
        _market(market_id=f"m-{i}", question=f"Q{i}", yes_price=0.71 + i * 0.01)
        for i in range(5)
    ]
    gamma = _FakeGammaClient(markets)
    provider = SniperSignalProvider(
        gamma_client=gamma,
        config=SniperSignalProviderConfig(top_n=2),
    )

    candidates = await provider.get_candidates()

    assert len(candidates) == 5


@pytest.mark.asyncio
async def test_top_n_zero_returns_empty() -> None:
    """top_n=0 means no candidates — provider returns []."""
    gamma = _FakeGammaClient(
        [_market(market_id="m-a", question="Q", yes_price=0.90)]
    )
    provider = SniperSignalProvider(
        gamma_client=gamma,
        config=SniperSignalProviderConfig(top_n=0),
    )

    assert await provider() == []


@pytest.mark.asyncio
async def test_top_n_larger_than_candidates_returns_all() -> None:
    """When top_n > actual passing candidates, all passing candidates are returned."""
    gamma = _FakeGammaClient(
        [
            _market(market_id="m-a", question="Q1", yes_price=0.85),
            _market(market_id="m-b", question="Q2", yes_price=0.90),
        ]
    )
    provider = SniperSignalProvider(
        gamma_client=gamma,
        config=SniperSignalProviderConfig(top_n=100),
    )

    signals = await provider()

    assert len(signals) == 2
