from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

from src.btc_auto.multi_agent.health_monitor import HealthMonitor
from src.btc_auto.multi_agent.models import AgentStatus


def test_healthy_count_is_computed_from_status() -> None:
    agents = [
        SimpleNamespace(name="a1", status=AgentStatus.HEALTHY, _last_evaluated=None, _consecutive_errors=0),
        SimpleNamespace(name="a2", status=AgentStatus.DEGRADED, _last_evaluated=None, _consecutive_errors=1),
        SimpleNamespace(name="a3", status=AgentStatus.HEALTHY, _last_evaluated=None, _consecutive_errors=0),
    ]
    monitor = HealthMonitor(agents)
    assert monitor.healthy_count == 2
    assert monitor.total_count == 3


def test_health_report_contains_expected_fields() -> None:
    now = datetime(2026, 4, 20, 12, 0, 0)
    agents = [
        SimpleNamespace(
            name="news_reader",
            status=AgentStatus.HEALTHY,
            _last_evaluated=now,
            _consecutive_errors=0,
        )
    ]
    monitor = HealthMonitor(agents)
    report = monitor.get_health_report()

    assert "news_reader" in report
    assert report["news_reader"]["status"] == "HEALTHY"
    assert report["news_reader"]["last_evaluated"] == now.isoformat()
    assert report["news_reader"]["consecutive_errors"] == 0

