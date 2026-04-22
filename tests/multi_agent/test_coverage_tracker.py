from __future__ import annotations

from datetime import datetime, timedelta, timezone

from src.multi_agent.coverage_tracker import CoverageTracker


def test_coverage_tracker_counts_unique_agents_per_market() -> None:
    tracker = CoverageTracker(retention_seconds=600)
    now = datetime.now(timezone.utc)
    tracker.record("news_reader", "m1", "SIGNAL", evaluated_at=now)
    tracker.record("sniper", "m1", "SKIP", evaluated_at=now)
    tracker.record("sniper", "m1", "SIGNAL", evaluated_at=now)

    assert tracker.covered_agents("m1", within_seconds=120) == 2


def test_coverage_tracker_ignores_expired_records() -> None:
    tracker = CoverageTracker(retention_seconds=600)
    now = datetime.now(timezone.utc)
    tracker.record("news_reader", "m1", "SIGNAL", evaluated_at=now - timedelta(seconds=500))
    tracker.record("sniper", "m1", "SIGNAL", evaluated_at=now - timedelta(seconds=10))

    assert tracker.covered_agents("m1", within_seconds=60) == 1


def test_coverage_tracker_quota_ratio() -> None:
    tracker = CoverageTracker(retention_seconds=600)
    now = datetime.now(timezone.utc)
    tracker.record("news_reader", "m1", "SIGNAL", evaluated_at=now)
    tracker.record("news_reader", "m2", "SKIP", evaluated_at=now)
    tracker.record("sniper", "m1", "SIGNAL", evaluated_at=now)

    ratio = tracker.agent_quota_satisfaction_ratio(
        agent_names=["news_reader", "sniper"],
        focus_market_ids=["m1", "m2"],
        per_agent_focus_quota=2,
        within_seconds=120,
    )

    assert ratio == 0.5


def test_coverage_tracker_zero_quota_requires_all_focus_markets() -> None:
    tracker = CoverageTracker(retention_seconds=600)
    now = datetime.now(timezone.utc)
    tracker.record("news_reader", "m1", "SIGNAL", evaluated_at=now)
    tracker.record("news_reader", "m2", "SKIP", evaluated_at=now)
    tracker.record("sniper", "m1", "SIGNAL", evaluated_at=now)

    ratio = tracker.agent_quota_satisfaction_ratio(
        agent_names=["news_reader", "sniper"],
        focus_market_ids=["m1", "m2"],
        per_agent_focus_quota=0,
        within_seconds=120,
    )

    assert ratio == 0.5
