from __future__ import annotations

import asyncio
from datetime import timedelta
from types import SimpleNamespace

from src.btc_auto.executor import Position
from src.btc_auto.wallet_copy.models import NewPositionEvent, WalletCopyConfig, WalletProfile, utc_now
from src.btc_auto.wallet_copy.runtime import WalletCopyRuntime


class _FakeRepo:
    def __init__(self) -> None:
        self.open_calls = 0
        self.close_calls = 0
        self.removed = 0
        self.unresolved: list[dict] = []

    def record_copy_position_open(self, *, event, position) -> None:
        _ = (event, position)
        self.open_calls += 1

    def add_to_unresolved_queue(self, position: dict) -> None:
        self.unresolved.append(position)

    def get_unresolved_positions(self):
        return list(self.unresolved)

    def remove_from_unresolved_queue(self, order_id: str) -> None:
        self.unresolved = [item for item in self.unresolved if str(item.get("order_id")) != order_id]
        self.removed += 1

    def close_copy_position(self, *, order_id: str, pnl_usdc: float) -> None:
        _ = (order_id, pnl_usdc)
        self.close_calls += 1

    def list_all_wallet_profiles(self):
        return [WalletProfile(address="0x1", total_trades=50, win_rate=0.8, roi_90d=0.5, market_diversity=5)]

    def upsert_wallet_profile(self, profile):
        _ = profile


class _FakeScanner:
    async def bootstrap(self, *, limit: int = 500):
        _ = limit
        return 0

    async def daily_rescan(self, *, limit: int = 500):
        _ = limit
        return []


class _FakeSignalGenerator:
    def __init__(self, event: NewPositionEvent | None) -> None:
        self._event = event

    async def next_signal(self):
        event = self._event
        self._event = None
        return event


class _FakeDecision:
    def __init__(self, position: Position | None) -> None:
        self._position = position

    async def decide_and_execute(self, *, event, session, bankroll):
        _ = (event, session, bankroll)
        return self._position


class _FakeSessionManager:
    def __init__(self) -> None:
        self.state = SimpleNamespace(
            status="IDLE",
            active_position=None,
            capital_current=300.0,
        )
        self.trade_results: list[float] = []

    def get_state(self):
        return self.state

    def start_session(self, capital: float, tp_pct: float, sl_pct: float, config_snapshot=None):
        _ = (capital, tp_pct, sl_pct, config_snapshot)
        self.state.status = "RUNNING"

    def set_active_position(self, payload: dict):
        self.state.active_position = payload

    def clear_active_position(self):
        self.state.active_position = None

    def on_trade_result(self, pnl: float):
        self.trade_results.append(float(pnl))


class _FakeMonitor:
    async def run(self):
        while True:
            await asyncio.sleep(3600)

    def stop(self):
        return None


class _FakeExecutor:
    def __init__(self, pnl: float | None) -> None:
        self._pnl = pnl

    async def get_position_result(self, position):
        _ = position
        return self._pnl



def _config() -> WalletCopyConfig:
    return WalletCopyConfig.from_mapping({"enabled": True, "dynamodb_table_prefix": "copy-trade"})


def test_process_entry_once_opens_position_and_records() -> None:
    event = NewPositionEvent(
        wallet_address="0xwallet",
        market_id="m1",
        token_id="t1",
        side="YES",
        size_usdc=1000,
        entry_price=0.6,
        detected_at=utc_now(),
        wallet_score=80,
        resolve_time=utc_now() + timedelta(hours=2),
    )
    position = Position(
        market_id="m1",
        outcome="YES",
        amount_usdc=20.0,
        entry_price=0.61,
        closes_at=utc_now() + timedelta(hours=2),
        order_id="oid-1",
        status="PENDING",
    )

    repo = _FakeRepo()
    runtime = WalletCopyRuntime(
        config=_config(),
        repo=repo,
        scanner=_FakeScanner(),
        monitor=_FakeMonitor(),
        signal_generator=_FakeSignalGenerator(event),
        decision_engine=_FakeDecision(position),
        session_manager=_FakeSessionManager(),
        executor=_FakeExecutor(pnl=None),
    )

    asyncio.run(runtime._process_entry_once())

    state = runtime._session_manager.get_state()
    assert state.active_position is not None
    assert repo.open_calls == 1


def test_reconcile_unresolved_eventually_settles() -> None:
    repo = _FakeRepo()
    repo.unresolved.append(
        {
            "market_id": "m1",
            "outcome": "YES",
            "amount_usdc": 20.0,
            "entry_price": 0.61,
            "closes_at": (utc_now() - timedelta(hours=1)).isoformat(),
            "order_id": "oid-1",
            "status": "PENDING",
        }
    )
    session = _FakeSessionManager()
    session.start_session(300.0, 10.0, 10.0)

    runtime = WalletCopyRuntime(
        config=_config(),
        repo=repo,
        scanner=_FakeScanner(),
        monitor=_FakeMonitor(),
        signal_generator=_FakeSignalGenerator(None),
        decision_engine=_FakeDecision(None),
        session_manager=session,
        executor=_FakeExecutor(pnl=5.0),
    )

    asyncio.run(runtime._reconcile_unresolved_positions())

    assert session.trade_results == [5.0]
    assert repo.close_calls == 1
    assert repo.removed == 1


def test_tp_early_close_settles_once_without_double_settle() -> None:
    repo = _FakeRepo()
    session = _FakeSessionManager()
    session.start_session(300.0, 10.0, 10.0)
    session.set_active_position(
        {
            "market_id": "m1",
            "outcome": "YES",
            "amount_usdc": 20.0,
            "entry_price": 0.61,
            "closes_at": (utc_now() + timedelta(hours=2)).isoformat(),
            "order_id": "oid-1",
            "status": "PENDING",
        }
    )

    runtime = WalletCopyRuntime(
        config=_config(),
        repo=repo,
        scanner=_FakeScanner(),
        monitor=_FakeMonitor(),
        signal_generator=_FakeSignalGenerator(None),
        decision_engine=_FakeDecision(None),
        session_manager=session,
        executor=_FakeExecutor(pnl=None),
    )

    payload = {
        "market_id": "m1",
        "outcome": "YES",
        "order_id": "oid-1",
        "fill_price": 0.7,
        "fill_size": 30.0,
    }

    runtime.enqueue_tp_close_result(payload)
    runtime.enqueue_tp_close_result(payload)
    runtime._drain_tp_close_results()

    assert session.trade_results == [1.0]
    assert repo.close_calls == 1
    assert repo.removed == 1
    assert session.get_state().active_position is None
