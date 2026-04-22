from __future__ import annotations

import asyncio
from datetime import timedelta

from src.wallet_copy.models import WalletCopyMonitorConfig, WalletProfile, utc_now
from src.wallet_copy.monitor import WalletActivityMonitor


class _FakeRepo:
    def __init__(self) -> None:
        self.tracked = ["0xwallet"]
        self.profile = WalletProfile(address="0xwallet", score=88.0)
        self.opened_trades: list[dict[str, str]] = []
        self.closed_trades: list[dict[str, str]] = []

    def get_tracked_wallets(self, *, limit: int = 10) -> list[str]:
        return list(self.tracked)[:limit]

    def get_wallet_profile(self, address: str):
        return self.profile if address == self.profile.address else None

    def upsert_wallet_trade(self, trade) -> None:
        self.opened_trades.append({"wallet": trade.wallet_address, "market": trade.market_id})

    def close_wallet_trade(self, wallet_address: str, market_id: str, closed_at) -> None:
        _ = closed_at
        self.closed_trades.append({"wallet": wallet_address, "market": market_id})


class _MonitorStub(WalletActivityMonitor):
    def __init__(self, *args, responses: list[dict[str, dict]], fail_once: bool = False, **kwargs):
        super().__init__(*args, **kwargs)
        self._responses = list(responses)
        self._fail_once = fail_once
        self._calls = 0

    async def _fetch_open_positions(self, address: str):  # type: ignore[override]
        _ = address
        self._calls += 1
        if self._fail_once and self._calls == 1:
            raise RuntimeError("simulated api failure")
        if not self._responses:
            return {}
        return self._responses.pop(0)


class _FakeEventBus:
    def __init__(self) -> None:
        self.events: list[object] = []

    async def publish(self, event: object) -> None:
        self.events.append(event)


async def _drain(queue: asyncio.Queue):
    items = []
    while True:
        try:
            items.append(queue.get_nowait())
        except asyncio.QueueEmpty:
            return items


def test_entry_new_event_and_trade_insert() -> None:
    repo = _FakeRepo()
    queue: asyncio.Queue = asyncio.Queue()
    monitor = _MonitorStub(
        repo=repo,
        signal_queue=queue,
        monitor_config=WalletCopyMonitorConfig(poll_interval_sec=30, min_source_position_usdc=500),
        responses=[
            {
                "m1": {"token_id": "t1", "side": "YES", "size": 10.0, "price": 80.0},
            },
            {
                "m1": {"token_id": "t1", "side": "YES", "size": 10.0, "price": 80.0},
                "m2": {"token_id": "t2", "side": "NO", "size": 12.0, "price": 60.0},
            },
        ],
    )

    asyncio.run(monitor.run_once())
    assert asyncio.run(_drain(queue)) == []

    asyncio.run(monitor.run_once())
    events = asyncio.run(_drain(queue))
    assert len(events) == 1
    assert events[0].market_id == "m2"
    assert len(repo.opened_trades) == 1


def test_exit_closes_trade() -> None:
    repo = _FakeRepo()
    queue: asyncio.Queue = asyncio.Queue()
    monitor = _MonitorStub(
        repo=repo,
        signal_queue=queue,
        monitor_config=WalletCopyMonitorConfig(poll_interval_sec=30, min_source_position_usdc=100),
        responses=[
            {"m1": {"token_id": "t1", "side": "YES", "size": 10.0, "price": 20.0}},
            {},
        ],
    )

    asyncio.run(monitor.run_once())
    asyncio.run(monitor.run_once())

    assert repo.closed_trades == [{"wallet": "0xwallet", "market": "m1"}]


def test_small_position_is_ignored() -> None:
    repo = _FakeRepo()
    queue: asyncio.Queue = asyncio.Queue()
    monitor = _MonitorStub(
        repo=repo,
        signal_queue=queue,
        monitor_config=WalletCopyMonitorConfig(poll_interval_sec=30, min_source_position_usdc=1000),
        responses=[
            {},
            {"m1": {"token_id": "t1", "side": "YES", "size": 10.0, "price": 20.0}},
        ],
    )

    asyncio.run(monitor.run_once())
    asyncio.run(monitor.run_once())

    assert asyncio.run(_drain(queue)) == []
    assert repo.opened_trades == []


def test_api_fail_for_wallet_does_not_crash_cycle() -> None:
    repo = _FakeRepo()
    repo.tracked = ["0xwallet", "0xwallet2"]

    queue: asyncio.Queue = asyncio.Queue()

    class _RepoTwo(_FakeRepo):
        def get_wallet_profile(self, address: str):
            return WalletProfile(address=address, score=70.0, last_active_at=utc_now() - timedelta(days=1))

    repo_two = _RepoTwo()
    repo_two.tracked = ["0xwallet", "0xwallet2"]

    monitor = _MonitorStub(
        repo=repo_two,
        signal_queue=queue,
        monitor_config=WalletCopyMonitorConfig(poll_interval_sec=30, min_source_position_usdc=100),
        responses=[{}, {}],
        fail_once=True,
    )

    asyncio.run(monitor.run_once())
    # no exception means cycle survived


def test_restart_snapshot_sync_no_duplicate_event() -> None:
    repo = _FakeRepo()
    queue: asyncio.Queue = asyncio.Queue()
    positions = {"m1": {"token_id": "t1", "side": "YES", "size": 10.0, "price": 60.0}}

    monitor = _MonitorStub(
        repo=repo,
        signal_queue=queue,
        monitor_config=WalletCopyMonitorConfig(poll_interval_sec=30, min_source_position_usdc=100),
        responses=[positions, positions],
    )

    asyncio.run(monitor.run_once())
    asyncio.run(monitor.run_once())

    assert asyncio.run(_drain(queue)) == []


def test_monitor_fan_outs_event_to_event_bus() -> None:
    repo = _FakeRepo()
    queue: asyncio.Queue = asyncio.Queue()
    bus = _FakeEventBus()
    monitor = _MonitorStub(
        repo=repo,
        signal_queue=queue,
        monitor_config=WalletCopyMonitorConfig(poll_interval_sec=30, min_source_position_usdc=100),
        event_bus=bus,
        responses=[
            {},
            {"m1": {"token_id": "t1", "side": "YES", "size": 10.0, "price": 60.0}},
        ],
    )

    asyncio.run(monitor.run_once())
    asyncio.run(monitor.run_once())

    assert len(bus.events) == 1
