from __future__ import annotations

import pytest

from src.multi_agent.capital_tracker import CapitalLimitExceeded, CapitalTracker


def test_can_deploy_unknown_agent_does_not_create_deployed_key() -> None:
    tracker = CapitalTracker({"agent_a": 100.0})

    assert tracker.can_deploy("unknown_agent", 10.0) is False
    assert "unknown_agent" not in tracker._deployed


def test_reserve_and_release_updates_balance() -> None:
    tracker = CapitalTracker({"agent": 100.0})

    tracker.reserve("agent", 50.0)
    assert tracker._deployed.get("agent", 0.0) == pytest.approx(50.0)

    tracker.release("agent", 50.0)
    assert tracker._deployed.get("agent", 0.0) == pytest.approx(0.0)


def test_reserve_over_budget_raises_limit_exception() -> None:
    tracker = CapitalTracker({"agent": 100.0})
    tracker.reserve("agent", 80.0)

    with pytest.raises(CapitalLimitExceeded) as exc_info:
        tracker.reserve("agent", 30.0)

    assert exc_info.value.agent_name == "agent"
    assert exc_info.value.available == pytest.approx(20.0)


def test_release_never_goes_negative() -> None:
    tracker = CapitalTracker({"agent": 100.0})
    tracker.reserve("agent", 20.0)

    tracker.release("agent", 50.0)
    assert tracker._deployed.get("agent", 0.0) == pytest.approx(0.0)
