from __future__ import annotations

from datetime import datetime, timedelta, timezone

from src.btc_auto.multi_agent.models import AgentSignal, SignalDirection
from src.btc_auto.multi_agent.signal_store import SignalStore


def _signal(
    *,
    market_id: str = "m1",
    direction: SignalDirection = SignalDirection.YES,
    confidence: float = 0.7,
    size: float = 10.0,
    ttl_seconds: int = 60,
) -> AgentSignal:
    return AgentSignal(
        market_id=market_id,
        direction=direction,
        confidence=confidence,
        size=size,
        timestamp=datetime.now(timezone.utc),
        ttl_seconds=ttl_seconds,
    )


def test_upsert_overwrites_previous_signal_for_same_agent_and_market() -> None:
    store = SignalStore(strategy="per_agent_ttl")
    store.upsert("agent_a", _signal(direction=SignalDirection.YES))
    store.upsert("agent_a", _signal(direction=SignalDirection.NO, confidence=0.9))
    valid = store.get_valid_signals("m1")
    assert len(valid) == 1
    assert valid[0].signal.direction == SignalDirection.NO
    assert valid[0].signal.confidence == 0.9


def test_per_agent_ttl_excludes_expired_signals() -> None:
    now = datetime(2026, 4, 20, 10, 0, 0)
    holder = {"now": now}
    store = SignalStore(strategy="per_agent_ttl", now_provider=lambda: holder["now"])
    store.upsert("agent_a", _signal(ttl_seconds=1))
    holder["now"] = now + timedelta(seconds=2)
    valid = store.get_valid_signals("m1")
    assert valid == []


def test_rolling_decay_returns_all_stored_signals() -> None:
    store = SignalStore(strategy="rolling_decay")
    store.upsert("agent_a", _signal(direction=SignalDirection.YES))
    store.upsert("agent_b", _signal(direction=SignalDirection.NO))
    valid = store.get_valid_signals("m1")
    assert len(valid) == 2


def test_decay_weight_decreases_as_signal_gets_older() -> None:
    store = SignalStore(strategy="rolling_decay", decay_factor=0.5)
    store.upsert("agent_a", _signal())
    stored = store.get_valid_signals("m1")[0]
    newer_weight = stored.decay_weight(0.5, now=stored.received_at + timedelta(minutes=1))
    older_weight = stored.decay_weight(0.5, now=stored.received_at + timedelta(minutes=10))
    assert older_weight < newer_weight

