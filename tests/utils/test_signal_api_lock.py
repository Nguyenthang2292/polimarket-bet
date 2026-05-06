from __future__ import annotations

from src.config import settings
from src.utils.signal_api_lock import evaluate_signal_api_lock


def test_signal_api_lock_allows_orders_below_configured_limit(monkeypatch) -> None:
    monkeypatch.setattr(settings, "signal_api_lock_enabled", True)
    monkeypatch.setattr(settings, "max_concurrent_live_orders", 5)

    state = evaluate_signal_api_lock(open_position_count=4)

    assert state.enabled is True
    assert state.locked is False
    assert state.open_positions == 4
    assert state.max_open_positions == 5


def test_signal_api_lock_locks_at_configured_limit(monkeypatch) -> None:
    monkeypatch.setattr(settings, "signal_api_lock_enabled", True)
    monkeypatch.setattr(settings, "max_concurrent_live_orders", 5)

    state = evaluate_signal_api_lock(open_position_count=5)

    assert state.locked is True
    assert state.open_positions == 5
    assert state.max_open_positions == 5


def test_signal_api_lock_uses_explicit_limit_with_counter(monkeypatch) -> None:
    monkeypatch.setattr(settings, "signal_api_lock_enabled", True)
    monkeypatch.setattr(settings, "max_concurrent_live_orders", 5)

    state = evaluate_signal_api_lock(open_position_count=1, counter=lambda: 3, max_open_positions=3)

    assert state.locked is True
    assert state.open_positions == 3
    assert state.max_open_positions == 3
