from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any

import pytest

from src.wallet_copy.models import WalletCopyConfig, WalletProfile
from src.wallet_copy.runtime import WalletCopyRuntime


class _FakeRepo:
    def list_all_wallet_profiles(self) -> list[WalletProfile]:
        return [
            WalletProfile(address="0x1", is_tracked="TRUE"),
            WalletProfile(address="0x2", is_tracked="FALSE"),
        ]

    def query_wallets_page(self, query: Any) -> Any:
        _ = query
        raise AssertionError("not used in these tests")

    def query_positions_page(self, query: Any) -> Any:
        _ = query
        raise AssertionError("not used in these tests")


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
    async def next_signal(self) -> Any:
        return None


class _FakeDecision:
    async def decide_and_execute(self, *, event: Any, session: Any) -> Any:
        _ = (event, session)
        return None


class _FakeSessionManager:
    def __init__(self) -> None:
        self.state = SimpleNamespace(status="RUNNING", active_position=None, capital_current=300.0)

    def get_state(self) -> Any:
        return self.state

    def start_session(self, capital: float, tp_pct: float, sl_pct: float) -> None:
        _ = (capital, tp_pct, sl_pct)
        self.state.status = "RUNNING"

    def set_active_position(self, payload: dict[str, Any]) -> None:
        self.state.active_position = payload

    def clear_active_position(self) -> None:
        self.state.active_position = None

    def on_trade_result(self, pnl: float) -> str | None:
        _ = pnl
        return None


class _FakeExecutor:
    async def get_position_result(self, position: Any) -> float | None:
        _ = position
        return None


@dataclass
class _StubNotifier:
    should_raise: bool = False

    def __post_init__(self) -> None:
        self.messages: list[tuple[str, str]] = []
        self.enabled = True
        self.flush_calls = 0
        self.close_calls = 0

    def send_async(self, text: str, *, level: str = "info") -> bool:
        if self.should_raise:
            raise RuntimeError("send failure")
        self.messages.append((str(text), str(level)))
        return True

    def flush(self, *, timeout_sec: float = 5.0) -> None:
        _ = timeout_sec
        self.flush_calls += 1

    def close(self, *, timeout_sec: float = 5.0) -> None:
        _ = timeout_sec
        self.close_calls += 1


def _config() -> WalletCopyConfig:
    return WalletCopyConfig.from_mapping(
        {
            "enabled": True,
            "dynamodb_table_prefix": "copy-trade",
            "monitor": {"poll_interval_sec": 5},
        }
    )


def _runtime(
    *,
    notifier: _StubNotifier | None,
    summary_interval_sec: float = 3600.0,
    multi_agent_status_provider: Any | None = None,
) -> WalletCopyRuntime:
    runtime = WalletCopyRuntime(
        config=_config(),
        repo=_FakeRepo(),
        scanner=_FakeScanner(),
        monitor=_FakeMonitor(),
        signal_generator=_FakeSignalGenerator(),
        decision_engine=_FakeDecision(),
        session_manager=_FakeSessionManager(),
        executor=_FakeExecutor(),
        telegram_notifier=notifier,
        telegram_summary_interval_sec=summary_interval_sec,
        multi_agent_status_provider=multi_agent_status_provider,
    )
    runtime._our_funder_address = ""
    return runtime


def test_publish_runtime_log_forwards_only_signal_trade_error() -> None:
    notifier = _StubNotifier()
    runtime = _runtime(notifier=notifier)

    runtime._publish_runtime_log("info message", level="info")
    runtime._publish_runtime_log("signal message", level="signal")
    runtime._publish_runtime_log("trade message", level="trade")
    runtime._publish_runtime_log("error message", level="error")

    levels = [level for _, level in notifier.messages]
    assert levels == ["signal", "trade", "error"]


def test_publish_runtime_log_ignores_notifier_failure() -> None:
    notifier = _StubNotifier(should_raise=True)
    runtime = _runtime(notifier=notifier)

    runtime._publish_runtime_log("runtime error", level="error")


@pytest.mark.asyncio
async def test_periodic_summary_loop_sends_configured_interval() -> None:
    notifier = _StubNotifier()
    runtime = _runtime(notifier=notifier, summary_interval_sec=0.01)

    # Seed some activity to ensure summary includes non-zero metrics.
    runtime._record_telegram_event(level="signal")
    runtime._record_telegram_event(level="trade")
    runtime._record_trade_pnl(4.2)
    runtime._record_telegram_event(level="error")

    task = asyncio.create_task(runtime._telegram_summary_loop())
    await asyncio.sleep(0.04)
    await runtime.stop()
    await asyncio.wait_for(task, timeout=1.0)

    assert any(level == "info" for _, level in notifier.messages)
    assert any("WCOPY Summary" in text for text, _ in notifier.messages)


@pytest.mark.asyncio
async def test_periodic_summary_loop_stops_when_runtime_stops() -> None:
    notifier = _StubNotifier()
    runtime = _runtime(notifier=notifier, summary_interval_sec=0.01)

    task = asyncio.create_task(runtime._telegram_summary_loop())
    await asyncio.sleep(0.02)
    await runtime.stop()
    await asyncio.wait_for(task, timeout=1.0)

    assert task.done() is True


@pytest.mark.asyncio
async def test_periodic_summary_includes_multi_agent_block() -> None:
    notifier = _StubNotifier()
    now = datetime.now(timezone.utc)

    def _status_provider() -> dict[str, Any]:
        return {
            "agents": {
                "reader": {"status": "HEALTHY"},
                "news_reader": {"status": "DEGRADED"},
                "whale_hunter": {"status": "FAILED"},
            },
            "capital": {"ensemble": {"deployed": 25.0, "budget_limit": 300.0}},
            "active_consensuses": ["market-1"],
            "recent_consensus": [
                {
                    "market_id": "market-1",
                    "direction": "yes",
                    "timestamp": now - timedelta(minutes=6),
                }
            ],
        }

    runtime = _runtime(
        notifier=notifier,
        multi_agent_status_provider=_status_provider,
    )

    await runtime._publish_periodic_summary()

    assert notifier.messages
    text, level = notifier.messages[-1]
    assert level == "info"
    assert "🤖 Multi-agent:" in text
    assert "healthy=1" in text
    assert "degraded=1" in text
    assert "failed=1" in text
    assert "Active consensus: 1 | Ensemble cap: $25/$300" in text


@pytest.mark.asyncio
async def test_help_command_returns_full_command_matrix() -> None:
    runtime = _runtime(notifier=_StubNotifier())

    result = await runtime._handle_command_help([])

    assert isinstance(result, dict)
    assert result["parse_mode"] == "Markdown"
    text = str(result["text"])
    assert "/pause" in text
    assert "/agents pause <name|all>" in text
    assert "/agents performance [24h|7d|30d]" in text
    assert "/ensemble history [limit=20]" in text
