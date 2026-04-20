from __future__ import annotations

import pytest

from src.btc_auto.multi_agent.capital_tracker import CapitalLimitExceeded, CapitalTracker


def test_reserve_within_limit_succeeds() -> None:
    tracker = CapitalTracker({"agent_a": 100.0})
    tracker.reserve("agent_a", 25.0)
    assert tracker.can_deploy("agent_a", 75.0) is True


def test_reserve_over_limit_raises_exception() -> None:
    tracker = CapitalTracker({"agent_a": 50.0})
    tracker.reserve("agent_a", 40.0)
    with pytest.raises(CapitalLimitExceeded):
        tracker.reserve("agent_a", 11.0)


def test_release_never_makes_deployed_negative() -> None:
    tracker = CapitalTracker({"agent_a": 100.0})
    tracker.reserve("agent_a", 30.0)
    tracker.release("agent_a", 80.0)
    status = tracker.get_status()["agent_a"]
    assert status.deployed == 0.0
    assert status.available == 100.0


def test_get_status_utilization_is_calculated_correctly() -> None:
    tracker = CapitalTracker({"agent_a": 200.0})
    tracker.reserve("agent_a", 50.0)
    status = tracker.get_status()["agent_a"]
    assert status.utilization_pct == 25.0
    assert status.available == 150.0

