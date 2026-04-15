from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import timedelta

from src.btc_auto.wallet_copy.models import NewPositionEvent, WalletCopySignalConfig, utc_now
from src.btc_auto.wallet_copy.signal_generator import CopySignalGenerator, MarketSnapshot


@dataclass
class _FakeMarketClient:
    snapshot: MarketSnapshot | None

    async def get_market_snapshot(self, market_id: str):
        _ = market_id
        return self.snapshot


class _FakeRepo:
    def __init__(self) -> None:
        self.has_open = False
        self.has_recent = False

    def has_open_copy_position(self, *, market_id: str, side: str) -> bool:
        _ = (market_id, side)
        return self.has_open

    def has_recent_wallet_trade(self, *, wallet_address: str, market_id: str, within_minutes: int) -> bool:
        _ = (wallet_address, market_id, within_minutes)
        return self.has_recent


def _event() -> NewPositionEvent:
    return NewPositionEvent(
        wallet_address="0xwallet",
        market_id="m1",
        token_id="t1",
        side="YES",
        size_usdc=1000.0,
        entry_price=0.60,
        detected_at=utc_now(),
        wallet_score=80.0,
    )


def _market() -> MarketSnapshot:
    return MarketSnapshot(
        market_id="m1",
        resolve_time=utc_now() + timedelta(hours=12),
        liquidity=10000.0,
        implied_prob_yes=0.62,
        is_active=True,
    )


def test_queue_empty_returns_none() -> None:
    queue: asyncio.Queue = asyncio.Queue()
    generator = CopySignalGenerator(
        repo=_FakeRepo(),
        market_client=_FakeMarketClient(snapshot=_market()),
        signal_queue=queue,
        config=WalletCopySignalConfig(),
    )

    assert asyncio.run(generator.next_signal()) is None


def test_market_not_found_returns_none() -> None:
    queue: asyncio.Queue = asyncio.Queue()
    queue.put_nowait(_event())
    generator = CopySignalGenerator(
        repo=_FakeRepo(),
        market_client=_FakeMarketClient(snapshot=None),
        signal_queue=queue,
        config=WalletCopySignalConfig(),
    )

    assert asyncio.run(generator.next_signal()) is None


def test_fail_rule_not_active() -> None:
    queue: asyncio.Queue = asyncio.Queue()
    queue.put_nowait(_event())
    repo = _FakeRepo()
    market = _market()
    market.is_active = False

    generator = CopySignalGenerator(
        repo=repo,
        market_client=_FakeMarketClient(snapshot=market),
        signal_queue=queue,
        config=WalletCopySignalConfig(),
    )

    assert asyncio.run(generator.next_signal()) is None


def test_fail_rule_duplicate_open_position() -> None:
    queue: asyncio.Queue = asyncio.Queue()
    queue.put_nowait(_event())
    repo = _FakeRepo()
    repo.has_open = True

    generator = CopySignalGenerator(
        repo=repo,
        market_client=_FakeMarketClient(snapshot=_market()),
        signal_queue=queue,
        config=WalletCopySignalConfig(),
    )

    assert asyncio.run(generator.next_signal()) is None


def test_pass_full_pipeline_returns_event() -> None:
    queue: asyncio.Queue = asyncio.Queue()
    event = _event()
    queue.put_nowait(event)

    generator = CopySignalGenerator(
        repo=_FakeRepo(),
        market_client=_FakeMarketClient(snapshot=_market()),
        signal_queue=queue,
        config=WalletCopySignalConfig(),
    )

    result = asyncio.run(generator.next_signal())
    assert result is not None
    assert result.market_id == event.market_id
    assert result.resolve_time is not None
