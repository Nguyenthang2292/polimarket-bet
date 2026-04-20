from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import timedelta, datetime, timezone
from types import SimpleNamespace
from typing import Any

from src.btc_auto.wallet_copy.models import NewPositionEvent, WalletCopyConfig, utc_now
from src.btc_auto.wallet_copy.runtime import WalletCopyRuntime
from src.btc_auto.wallet_copy.control_repository import WcopyControlState


class _FakeRepo:
    def list_all_wallet_profiles(self) -> list[Any]:
        return []

    def query_wallets_page(self, query_payload: Any) -> Any:
        _ = query_payload
        return {"items": [], "total": 0}

    def query_positions_page(self, query_payload: Any) -> Any:
        _ = query_payload
        return {"items": [], "total": 0}

    def close_copy_position(self, *, order_id: str, pnl_usdc: float) -> None:
        _ = (order_id, pnl_usdc)

    def has_open_copy_position(self, *, market_id: str, side: str) -> bool:
        _ = (market_id, side)
        return False

    def has_recent_wallet_trade(self, *, wallet_address: str, market_id: str, within_minutes: int) -> bool:
        _ = (wallet_address, market_id, within_minutes)
        return False

    def get_unresolved_positions(self) -> list[dict[str, Any]]:
        return []


class _FakeScanner:
    async def bootstrap(self, *, limit: int = 500) -> int:
        _ = limit
        return 0

    async def daily_rescan(self, *, limit: int = 500) -> list[str]:
        _ = limit
        return []


class _FakeMonitor:
    async def run(self) -> None:
        while True:
            await asyncio.sleep(3600)

    def stop(self) -> None:
        return None


class _FakeSignalGenerator:
    def __init__(self, event: NewPositionEvent | None) -> None:
        self._event = event
        self._config = SimpleNamespace(
            min_liquidity_usdc=5000.0,
            min_hours_to_resolution=4.0,
            max_price_drift_pct=5.0,
            dedup_window_minutes=60,
        )

    async def next_signal(self) -> NewPositionEvent | None:
        event = self._event
        self._event = None
        return event


class _FakeSessionManager:
    def __init__(self) -> None:
        self._state = SimpleNamespace(status="RUNNING", active_position=None, capital_current=300.0)

    def get_state(self) -> Any:
        return self._state

    def start_session(self, capital: float, tp_pct: float, sl_pct: float, config_snapshot: Any = None) -> None:
        _ = (capital, tp_pct, sl_pct, config_snapshot)
        self._state.status = "RUNNING"

    def set_active_position(self, payload: dict[str, Any]) -> None:
        self._state.active_position = payload

    def clear_active_position(self) -> None:
        self._state.active_position = None


class _FakeExecutor:
    def get_last_skip_info(self) -> None:
        return None

    async def get_position_result(self, position: Any) -> float | None:
        _ = position
        return None

    def update_config(self, config: Any) -> None:
        _ = config


class _DecisionRecorder:
    def __init__(self) -> None:
        self.calls = 0
        self._config: WalletCopyConfig | None = None

    async def decide_and_execute(self, **kwargs: Any) -> None:
        _ = kwargs
        self.calls += 1
        return None

    def consume_last_skip_context(self) -> dict[str, Any] | None:
        return None


@dataclass
class _MemoryControlRepo:
    state: WcopyControlState | None = None

    def get_or_none(self) -> WcopyControlState | None:
        return self.state

    def set(self, state: WcopyControlState) -> None:
        self.state = state


def _config() -> WalletCopyConfig:
    return WalletCopyConfig.from_mapping(
        {
            "enabled": True,
            "mode": "balanced",
            "dynamodb_table_prefix": "copy-trade",
            "monitor": {"poll_interval_sec": 5},
        }
    )


def _event() -> NewPositionEvent:
    return NewPositionEvent(
        wallet_address="0xwallet",
        market_id="m1",
        token_id="t1",
        side="YES",
        size_usdc=50.0,
        entry_price=0.6,
        detected_at=utc_now(),
        wallet_score=80.0,
        resolve_time=utc_now() + timedelta(hours=6),
    )


def test_pause_command_causes_entry_skip() -> None:
    decision = _DecisionRecorder()
    runtime = WalletCopyRuntime(
        config=_config(),
        repo=_FakeRepo(),
        control_repo=_MemoryControlRepo(),
        scanner=_FakeScanner(),
        monitor=_FakeMonitor(),
        signal_generator=_FakeSignalGenerator(_event()),
        decision_engine=decision,
        session_manager=_FakeSessionManager(),
        executor=_FakeExecutor(),
    )

    asyncio.run(runtime._handle_command_pause([]))
    asyncio.run(runtime._process_entry_once())

    assert runtime._paused is True
    assert decision.calls == 0


def test_mode_command_applies_aggressive_preset() -> None:
    runtime = WalletCopyRuntime(
        config=_config(),
        repo=_FakeRepo(),
        control_repo=_MemoryControlRepo(),
        scanner=_FakeScanner(),
        monitor=_FakeMonitor(),
        signal_generator=_FakeSignalGenerator(None),
        decision_engine=_DecisionRecorder(),
        session_manager=_FakeSessionManager(),
        executor=_FakeExecutor(),
    )

    asyncio.run(runtime._handle_command_mode(["aggressive"]))

    assert runtime._config.mode == "aggressive"
    assert runtime._config.scanner.min_score_to_track == 55.0
    assert runtime._config.signal.min_liquidity_usdc == 2000.0


def test_bootstrap_loads_state_from_control_repo() -> None:
    control_repo = _MemoryControlRepo(
        state=WcopyControlState(
            mode="aggressive",
            paused=True,
            updated_at=datetime.now(timezone.utc),
        )
    )
    runtime = WalletCopyRuntime(
        config=_config(),
        repo=_FakeRepo(),
        control_repo=control_repo,
        scanner=_FakeScanner(),
        monitor=_FakeMonitor(),
        signal_generator=_FakeSignalGenerator(None),
        decision_engine=_DecisionRecorder(),
        session_manager=_FakeSessionManager(),
        executor=_FakeExecutor(),
    )

    runtime._load_control_state_on_startup()

    assert runtime._config.mode == "aggressive"
    assert runtime._paused is True
