from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
import sys
from types import SimpleNamespace
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.btc_auto.executor import Position
from src.btc_auto.wallet_copy.decision import CopyTradeDecisionEngine
from src.btc_auto.wallet_copy.models import NewPositionEvent, WalletCopyConfig, utc_now
from src.btc_auto.wallet_copy.runtime import WalletCopyRuntime


def _make_config() -> WalletCopyConfig:
    return WalletCopyConfig.from_mapping(
        {
            "enabled": True,
            "polygon_rpc_url": "https://polygon-bor-rpc.publicnode.com",
            "dynamodb_table_prefix": "copy-trade",
            "monitor": {"poll_interval_sec": 5},
            "sizing": {
                "max_single_bet_usdc": 30,
                "min_bet_usdc": 1,
            },
        }
    )


def _make_event(*, source_stake: float = 200.0, wallet_score: float = 85.0) -> NewPositionEvent:
    return NewPositionEvent(
        wallet_address="0xsource",
        market_id="market-phase7",
        token_id="token-phase7",
        side="YES",
        size_usdc=source_stake,
        entry_price=0.61,
        detected_at=utc_now(),
        wallet_score=wallet_score,
        resolve_time=utc_now() + timedelta(hours=6),
    )


class _FakeBalanceFetcher:
    def __init__(self, balances: dict[str, float | None]) -> None:
        self._balances = {str(k).strip(): v for k, v in balances.items()}

    async def get_usdc_balance(self, wallet_address: str) -> float | None:
        return self._balances.get(str(wallet_address).strip())


class _FakeExecutor:
    def __init__(self) -> None:
        self._config = SimpleNamespace(
            sizing=SimpleNamespace(
                fixed_amount_usdc=1.0,
                max_single_bet_usdc=30.0,
            )
        )
        self.place_calls = 0

    async def place_order(self, market: Any, signal: Any, sizing_mode: str, session: Any) -> Position:
        _ = (market, signal, sizing_mode, session)
        self.place_calls += 1
        return Position(
            market_id="market-phase7",
            outcome="YES",
            amount_usdc=float(self._config.sizing.fixed_amount_usdc),
            entry_price=0.61,
            closes_at=utc_now() + timedelta(hours=2),
            order_id=f"oid-{self.place_calls}",
            status="PENDING",
        )

    def update_config(self, cfg: Any) -> None:
        self._config = cfg

    def get_last_skip_info(self) -> None:
        return None

    async def get_position_result(self, position: Any) -> float | None:
        _ = position
        return None


class _ListLogHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


class _FakeRepo:
    def __init__(self) -> None:
        self.opened: list[dict[str, Any]] = []

    def list_all_wallet_profiles(self) -> list[Any]:
        return []

    def query_wallets_page(self, query: Any) -> Any:
        _ = query
        raise AssertionError("not needed")

    def query_positions_page(self, query: Any) -> Any:
        _ = query
        raise AssertionError("not needed")

    def record_copy_position_open(self, event: Any, position: Any) -> None:
        self.opened.append({"event": event, "position": position})

    def get_unresolved_positions(self) -> list[dict[str, Any]]:
        return []

    def close_copy_position(self, order_id: str, pnl_usdc: float) -> None:
        _ = (order_id, pnl_usdc)

    def add_to_unresolved_queue(self, payload: dict[str, Any]) -> None:
        _ = payload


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


class _OneShotSignalGenerator:
    def __init__(self, event: NewPositionEvent | None) -> None:
        self._event = event

    async def next_signal(self) -> NewPositionEvent | None:
        current = self._event
        self._event = None
        return current

    def consume_last_reject_reason(self) -> None:
        return None


class _FakeSessionManager:
    def __init__(self) -> None:
        self._state = SimpleNamespace(status="RUNNING", active_position=None, capital_current=300.0)

    def get_state(self) -> Any:
        return self._state

    def start_session(self, capital: float, tp_pct: float, sl_pct: float) -> None:
        _ = (capital, tp_pct, sl_pct)
        self._state.status = "RUNNING"

    def set_active_position(self, payload: dict[str, Any]) -> None:
        self._state.active_position = payload

    def clear_active_position(self) -> None:
        self._state.active_position = None

    def on_trade_result(self, pnl: float) -> str | None:
        _ = pnl
        return None


@dataclass
class _StubNotifier:
    def __post_init__(self) -> None:
        self.messages: list[tuple[str, str]] = []
        self.enabled = True

    def send_async(self, text: str, *, level: str = "info") -> bool:
        self.messages.append((str(text), str(level)))
        return True

    def flush(self, *, timeout_sec: float = 5.0) -> None:
        _ = timeout_sec

    def close(self, *, timeout_sec: float = 5.0) -> None:
        _ = timeout_sec


async def _verify_proportional_stake() -> tuple[bool, str]:
    cfg = _make_config()
    executor = _FakeExecutor()
    balance_fetcher = _FakeBalanceFetcher({"0xsource": 1000.0, "0xfunder": 300.0})
    engine = CopyTradeDecisionEngine(
        executor=executor,
        config=cfg,
        balance_fetcher=balance_fetcher,
        our_funder_address="0xfunder",
    )
    event = _make_event(source_stake=200.0)
    result = await engine.decide_and_execute(event=event, session=SimpleNamespace(capital_current=300.0))
    if result is None:
        return False, "proportional scenario returned None"
    expected_stake = 30.0  # 200/1000*300=60 -> capped by max_single_bet_usdc=30
    if float(result.amount_usdc) != expected_stake:
        return False, f"stake mismatch expected={expected_stake} got={float(result.amount_usdc)}"
    return True, f"stake={float(result.amount_usdc):.2f} (proportional + cap ok)"


async def _verify_insufficient_balance_warning() -> tuple[bool, str]:
    cfg = _make_config()
    executor = _FakeExecutor()
    balance_fetcher = _FakeBalanceFetcher({"0xsource": 1000.0, "0xfunder": 0.5})
    engine = CopyTradeDecisionEngine(
        executor=executor,
        config=cfg,
        balance_fetcher=balance_fetcher,
        our_funder_address="0xfunder",
    )
    handler = _ListLogHandler()
    logger = logging.getLogger("src.btc_auto.wallet_copy.decision")
    logger.addHandler(handler)
    previous_level = logger.level
    logger.setLevel(logging.INFO)
    try:
        result = await engine.decide_and_execute(event=_make_event(source_stake=100.0), session=SimpleNamespace())
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous_level)
    if result is not None:
        return False, "insufficient scenario unexpectedly placed order"
    if not any(record.msg == "wallet_copy_insufficient_balance_skip" for record in handler.records):
        return False, "missing wallet_copy_insufficient_balance_skip warning"
    return True, "insufficient balance skip warning emitted"


async def _verify_telegram_signal_trade_error_flow() -> tuple[bool, str]:
    notifier = _StubNotifier()
    repo = _FakeRepo()
    runtime = WalletCopyRuntime(
        config=_make_config(),
        repo=repo,
        scanner=_FakeScanner(),
        monitor=_FakeMonitor(),
        signal_generator=_OneShotSignalGenerator(_make_event(source_stake=50.0)),
        decision_engine=SimpleNamespace(
            decide_and_execute=lambda **kwargs: asyncio.sleep(
                0,
                result=Position(
                    market_id="market-phase7",
                    outcome="YES",
                    amount_usdc=5.0,
                    entry_price=0.61,
                    closes_at=utc_now() + timedelta(hours=2),
                    order_id="oid-telegram",
                    status="PENDING",
                ),
            )
        ),
        session_manager=_FakeSessionManager(),
        executor=_FakeExecutor(),
        telegram_notifier=notifier,
        telegram_summary_interval_sec=3600.0,
    )
    await runtime._process_entry_once()
    runtime._publish_runtime_log("synthetic runtime error", level="error")
    levels = [level for _, level in notifier.messages]
    required = {"signal", "trade", "error"}
    if not required.issubset(set(levels)):
        return False, f"missing telegram levels. expected={required} got={levels}"
    return True, f"telegram levels observed={levels}"


async def _main() -> int:
    checks = [
        ("synthetic_signal_proportional_stake", _verify_proportional_stake),
        ("synthetic_signal_insufficient_balance_skip", _verify_insufficient_balance_warning),
        ("telegram_signal_trade_error_flow", _verify_telegram_signal_trade_error_flow),
    ]
    failures: list[str] = []
    for name, fn in checks:
        ok, detail = await fn()
        status = "PASS" if ok else "FAIL"
        print(f"[{status}] {name}: {detail}")
        if not ok:
            failures.append(name)
    if failures:
        print(f"PHASE7_ACCEPTANCE_FAILED: {', '.join(failures)}")
        return 1
    print("PHASE7_ACCEPTANCE_OK")
    return 0


def main() -> int:
    return asyncio.run(_main())


if __name__ == "__main__":
    raise SystemExit(main())
