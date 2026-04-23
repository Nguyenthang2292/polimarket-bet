from __future__ import annotations

from datetime import datetime, timedelta, timezone

from src.multi_agent.models import AgentSignal, SignalDirection
from src.multi_agent.signal_store import SignalStore


def _signal(market: str, *, ttl_seconds: int = 300, confidence: float = 0.8) -> AgentSignal:
    return AgentSignal(
        market_id=market,
        direction=SignalDirection.YES,
        confidence=confidence,
        size=10.0,
        timestamp=datetime.now(timezone.utc),
        ttl_seconds=ttl_seconds,
    )


def test_prunes_ttl_expired_signals() -> None:
    now = datetime.now(timezone.utc)
    clock = {"now": now}
    store = SignalStore(now_provider=lambda: clock["now"])
    store.upsert("agent_a", _signal("mkt", ttl_seconds=60))

    clock["now"] = now + timedelta(seconds=120)
    assert store.get_valid_signals("mkt") == []


def test_rolling_decay_prunes_stale_signals() -> None:
    now = datetime.now(timezone.utc)
    clock = {"now": now}
    store = SignalStore(
        strategy="rolling_decay",
        decay_factor=0.5,
        now_provider=lambda: clock["now"],
    )
    store.upsert("agent_a", _signal("mkt", ttl_seconds=9999))

    clock["now"] = now + timedelta(minutes=20)
    assert store.get_valid_signals("mkt") == []


def test_upsert_overwrites_signal_for_same_agent() -> None:
    store = SignalStore()
    store.upsert("agent_a", _signal("mkt", confidence=0.4))
    store.upsert("agent_a", _signal("mkt", confidence=0.9))

    results = store.get_valid_signals("mkt")
    assert len(results) == 1
    assert results[0].signal.confidence == 0.9
