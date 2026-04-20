from __future__ import annotations

import asyncio
from datetime import datetime
from decimal import Decimal
from typing import Any

import src.btc_auto.multi_agent.signal_history_repo as repo_module
from src.btc_auto.multi_agent.models import (
    AgentSignal,
    ConsensusDecision,
    SignalDirection,
)
from src.btc_auto.multi_agent.signal_history_repo import SignalHistoryRepository


class _FakeTable:
    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []

    def put_item(self, *, Item: dict[str, Any]) -> None:
        self.items.append(Item)


def _signal() -> AgentSignal:
    return AgentSignal(
        market_id="market_1",
        direction=SignalDirection.YES,
        confidence=0.73,
        size=15.25,
        timestamp=datetime(2026, 4, 20, 12, 0, 0),
        ttl_seconds=300,
        metadata={"reason": "test"},
    )


def _decision() -> ConsensusDecision:
    return ConsensusDecision(
        market_id="market_1",
        direction=SignalDirection.NO,
        contributing_agents=["a1", "a2"],
        avg_confidence=0.88,
        ensemble_size=20.5,
        timestamp=datetime(2026, 4, 20, 12, 5, 0),
    )


def test_save_signal_writes_expected_schema() -> None:
    table = _FakeTable()
    repo = SignalHistoryRepository(
        table_name="t",
        region="ap-southeast-1",
        table=table,
        now_provider=lambda: datetime(2026, 4, 20, 12, 0, 0),
    )

    asyncio.run(repo.save_signal("agent_a", _signal()))

    assert len(table.items) == 1
    item = table.items[0]
    assert item["pk"] == "SIGNAL#market_1"
    assert item["agent_name"] == "agent_a"
    assert item["consensus_reached"] is False


def test_save_consensus_writes_expected_schema() -> None:
    table = _FakeTable()
    repo = SignalHistoryRepository(
        table_name="t",
        region="ap-southeast-1",
        table=table,
        now_provider=lambda: datetime(2026, 4, 20, 12, 0, 0),
    )

    asyncio.run(repo.save_consensus(_decision()))

    assert len(table.items) == 1
    item = table.items[0]
    assert item["pk"] == "CONSENSUS#market_1"
    assert item["consensus_reached"] is True
    assert item["agent_name"] == "ensemble"
    assert item["sk"] == "2026-04-20T12:05:00"


def test_ttl_field_is_set() -> None:
    table = _FakeTable()
    now = datetime(2026, 4, 20, 12, 0, 0)
    repo = SignalHistoryRepository(
        table_name="t",
        region="ap-southeast-1",
        signal_ttl_days=30,
        table=table,
        now_provider=lambda: now,
    )

    asyncio.run(repo.save_signal("agent_a", _signal()))

    expected_ttl = int(datetime(2026, 5, 20, 12, 0, 0).timestamp())
    assert table.items[0]["ttl"] == expected_ttl


def test_decimal_conversion_preserves_confidence_and_size() -> None:
    table = _FakeTable()
    repo = SignalHistoryRepository(
        table_name="t",
        region="ap-southeast-1",
        table=table,
    )

    asyncio.run(repo.save_signal("agent_a", _signal()))

    item = table.items[0]
    assert item["confidence"] == Decimal("0.73")
    assert item["size"] == Decimal("15.25")


def test_save_signal_uses_to_thread_for_dynamodb_call(monkeypatch: Any) -> None:
    table = _FakeTable()
    calls: list[tuple[Any, tuple[Any, ...], dict[str, Any]]] = []

    async def fake_to_thread(func: Any, /, *args: Any, **kwargs: Any) -> Any:
        calls.append((func, args, kwargs))
        return func(*args, **kwargs)

    monkeypatch.setattr(repo_module.asyncio, "to_thread", fake_to_thread)
    repo = SignalHistoryRepository(table_name="t", region="ap-southeast-1", table=table)
    asyncio.run(repo.save_signal("agent_a", _signal()))

    assert len(calls) == 1
    assert calls[0][0].__name__ == "put_item"


def test_save_consensus_uses_to_thread_for_dynamodb_call(monkeypatch: Any) -> None:
    table = _FakeTable()
    calls: list[tuple[Any, tuple[Any, ...], dict[str, Any]]] = []

    async def fake_to_thread(func: Any, /, *args: Any, **kwargs: Any) -> Any:
        calls.append((func, args, kwargs))
        return func(*args, **kwargs)

    monkeypatch.setattr(repo_module.asyncio, "to_thread", fake_to_thread)
    repo = SignalHistoryRepository(table_name="t", region="ap-southeast-1", table=table)
    asyncio.run(repo.save_consensus(_decision()))

    assert len(calls) == 1
    assert calls[0][0].__name__ == "put_item"
