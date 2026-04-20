from __future__ import annotations

import asyncio
from datetime import timedelta
from types import SimpleNamespace
from typing import Any

from src.btc_auto.wallet_copy.models import NewPositionEvent, WalletCopyConfig, utc_now
from src.btc_auto.wallet_copy import runtime as runtime_module


class _FakeRepo:
    def list_all_wallet_profiles(self) -> list[Any]:
        return []

    def query_wallets_page(self, query_payload: Any) -> Any:
        _ = query_payload
        return {"items": [], "total": 0}

    def query_positions_page(self, query_payload: Any) -> Any:
        _ = query_payload
        return {"items": [], "total": 0}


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
    def __init__(self, event: NewPositionEvent | None = None) -> None:
        self._event = event

    async def next_signal(self) -> NewPositionEvent | None:
        event = self._event
        self._event = None
        return event


class _FakeSessionManager:
    def __init__(self) -> None:
        self._state = SimpleNamespace(status="IDLE", active_position=None, capital_current=300.0)

    def get_state(self) -> Any:
        return self._state

    def start_session(self, capital: float, tp_pct: float, sl_pct: float, config_snapshot: Any = None) -> None:
        _ = (capital, tp_pct, sl_pct, config_snapshot)
        self._state.status = "RUNNING"

    def set_active_position(self, payload: dict[str, Any]) -> None:
        self._state.active_position = payload

    def clear_active_position(self) -> None:
        self._state.active_position = None

    def on_trade_result(self, pnl: float) -> str | None:
        _ = pnl
        return None


class _FakeExecutor:
    async def get_position_result(self, position: Any) -> float | None:
        _ = position
        return None

    def get_last_skip_info(self) -> None:
        return None


class _MemoryControlRepo:
    def __init__(self) -> None:
        self.saved: list[Any] = []

    def get_or_none(self) -> Any | None:
        return None

    def set(self, state: Any) -> None:
        self.saved.append(state)


class _FailingControlRepo:
    def get_or_none(self) -> Any | None:
        return None

    def set(self, state: Any) -> None:
        _ = state
        raise RuntimeError("ddb unavailable")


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


def _config() -> WalletCopyConfig:
    return WalletCopyConfig.from_mapping(
        {
            "enabled": True,
            "polygon_rpc_url": "https://rpc-1,https://rpc-2",
            "dynamodb_table_prefix": "copy-trade",
            "monitor": {"poll_interval_sec": 5},
        }
    )


def test_runtime_injects_balance_fetcher_into_decision_engine(monkeypatch) -> None:
    captured: dict[str, Any] = {}

    class _StubBalanceFetcher:
        def __init__(self, *, polygon_rpc_url: str) -> None:
            captured["polygon_rpc_url"] = polygon_rpc_url

    class _StubDecisionEngine:
        def __init__(
            self,
            *,
            executor: Any,
            config: WalletCopyConfig,
            balance_fetcher: Any,
            our_funder_address: str,
        ) -> None:
            captured["executor"] = executor
            captured["config"] = config
            captured["balance_fetcher"] = balance_fetcher
            captured["our_funder_address"] = our_funder_address

    monkeypatch.setattr(runtime_module, "BalanceFetcher", _StubBalanceFetcher)
    monkeypatch.setattr(runtime_module, "CopyTradeDecisionEngine", _StubDecisionEngine)

    runtime = runtime_module.WalletCopyRuntime(
        config=_config(),
        repo=_FakeRepo(),
        scanner=_FakeScanner(),
        monitor=_FakeMonitor(),
        signal_generator=_FakeSignalGenerator(None),
        session_manager=_FakeSessionManager(),
        executor=_FakeExecutor(),
    )

    assert runtime is not None
    assert captured["polygon_rpc_url"] == "https://rpc-1,https://rpc-2"
    assert captured["balance_fetcher"] is not None
    assert captured["our_funder_address"] == str(runtime_module.settings.polymarket_funder_address).strip()


def test_process_entry_once_does_not_pass_bankroll_param() -> None:
    seen_kwargs: dict[str, Any] = {}

    class _DecisionNoBankroll:
        async def decide_and_execute(self, **kwargs: Any) -> None:
            seen_kwargs.update(kwargs)
            return None

    runtime = runtime_module.WalletCopyRuntime(
        config=_config(),
        repo=_FakeRepo(),
        scanner=_FakeScanner(),
        monitor=_FakeMonitor(),
        signal_generator=_FakeSignalGenerator(_event()),
        decision_engine=_DecisionNoBankroll(),
        session_manager=_FakeSessionManager(),
        executor=_FakeExecutor(),
    )

    asyncio.run(runtime._process_entry_once())

    assert "event" in seen_kwargs
    assert "session" in seen_kwargs
    assert "bankroll" not in seen_kwargs


def test_process_entry_once_continues_when_decision_skips() -> None:
    class _DecisionAlwaysSkip:
        async def decide_and_execute(self, **kwargs: Any) -> None:
            _ = kwargs
            return None

    runtime = runtime_module.WalletCopyRuntime(
        config=_config(),
        repo=_FakeRepo(),
        scanner=_FakeScanner(),
        monitor=_FakeMonitor(),
        signal_generator=_FakeSignalGenerator(_event()),
        decision_engine=_DecisionAlwaysSkip(),
        session_manager=_FakeSessionManager(),
        executor=_FakeExecutor(),
    )

    asyncio.run(runtime._process_entry_once())
    asyncio.run(runtime._process_entry_once())


def test_process_entry_once_logs_skip_reason_from_decision_context() -> None:
    published: list[tuple[str, Any]] = []

    class _DecisionWithSkipContext:
        async def decide_and_execute(self, **kwargs: Any) -> None:
            _ = kwargs
            return None

        def consume_last_skip_context(self) -> dict[str, Any]:
            return {"reason": "insufficient_balance", "required_stake_usdc": 1.0}

    runtime = runtime_module.WalletCopyRuntime(
        config=_config(),
        repo=_FakeRepo(),
        scanner=_FakeScanner(),
        monitor=_FakeMonitor(),
        signal_generator=_FakeSignalGenerator(_event()),
        decision_engine=_DecisionWithSkipContext(),
        session_manager=_FakeSessionManager(),
        executor=_FakeExecutor(),
        event_publisher=lambda event, payload: published.append((event, payload)),
    )

    asyncio.run(runtime._process_entry_once())

    log_events = [payload for name, payload in published if name == "LOG_LINE"]
    warning_messages = [str(item.get("message") or "") for item in log_events if item.get("level") == "warning"]
    assert any("reason=insufficient_balance" in message for message in warning_messages)


def test_process_entry_once_skips_when_paused() -> None:
    seen_kwargs: dict[str, Any] = {}

    class _DecisionRecorder:
        async def decide_and_execute(self, **kwargs: Any) -> None:
            seen_kwargs.update(kwargs)
            return None

    runtime = runtime_module.WalletCopyRuntime(
        config=_config(),
        repo=_FakeRepo(),
        scanner=_FakeScanner(),
        monitor=_FakeMonitor(),
        signal_generator=_FakeSignalGenerator(_event()),
        decision_engine=_DecisionRecorder(),
        session_manager=_FakeSessionManager(),
        executor=_FakeExecutor(),
        control_repo=_MemoryControlRepo(),
    )
    runtime._paused = True

    asyncio.run(runtime._process_entry_once())

    assert seen_kwargs == {}


def test_handle_mode_rolls_back_when_state_persist_fails() -> None:
    runtime = runtime_module.WalletCopyRuntime(
        config=_config(),
        repo=_FakeRepo(),
        scanner=_FakeScanner(),
        monitor=_FakeMonitor(),
        signal_generator=_FakeSignalGenerator(None),
        session_manager=_FakeSessionManager(),
        executor=_FakeExecutor(),
        control_repo=_FailingControlRepo(),
    )
    assert runtime._config.mode == "balanced"

    message = asyncio.run(runtime._handle_command_mode(["aggressive"]))

    assert "State persist failed" in message
    assert runtime._config.mode == "balanced"


def test_handle_command_status_includes_balance_when_available() -> None:
    runtime = runtime_module.WalletCopyRuntime(
        config=_config(),
        repo=_FakeRepo(),
        scanner=_FakeScanner(),
        monitor=_FakeMonitor(),
        signal_generator=_FakeSignalGenerator(None),
        session_manager=_FakeSessionManager(),
        executor=_FakeExecutor(),
        control_repo=_MemoryControlRepo(),
    )

    async def _fake_fetch_balance() -> float:
        return 123.45

    runtime._fetch_our_balance = _fake_fetch_balance  # type: ignore[method-assign]

    result = asyncio.run(runtime._handle_command_status([]))

    assert "Balance: $123.45 USDC" in result
    assert "Mode:" in result
    assert "Paused:" in result


def test_handle_command_status_shows_na_when_balance_unavailable() -> None:
    runtime = runtime_module.WalletCopyRuntime(
        config=_config(),
        repo=_FakeRepo(),
        scanner=_FakeScanner(),
        monitor=_FakeMonitor(),
        signal_generator=_FakeSignalGenerator(None),
        session_manager=_FakeSessionManager(),
        executor=_FakeExecutor(),
        control_repo=_MemoryControlRepo(),
    )

    async def _fake_fetch_balance() -> None:
        return None

    runtime._fetch_our_balance = _fake_fetch_balance  # type: ignore[method-assign]

    result = asyncio.run(runtime._handle_command_status([]))

    assert "Balance: N/A" in result


def test_handle_command_status_balance_line_position() -> None:
    """Balance appears between Paused and Tracked wallets."""
    runtime = runtime_module.WalletCopyRuntime(
        config=_config(),
        repo=_FakeRepo(),
        scanner=_FakeScanner(),
        monitor=_FakeMonitor(),
        signal_generator=_FakeSignalGenerator(None),
        session_manager=_FakeSessionManager(),
        executor=_FakeExecutor(),
        control_repo=_MemoryControlRepo(),
    )

    async def _fake_fetch_balance() -> float:
        return 50.0

    runtime._fetch_our_balance = _fake_fetch_balance  # type: ignore[method-assign]

    lines = asyncio.run(runtime._handle_command_status([])).splitlines()
    keys = [line.split(":")[0] for line in lines]

    assert "Balance" in keys
    paused_idx = keys.index("Paused")
    balance_idx = keys.index("Balance")
    tracked_idx = keys.index("Tracked wallets")
    assert paused_idx < balance_idx < tracked_idx
