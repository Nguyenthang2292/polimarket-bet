from __future__ import annotations

from rich.console import Console

from src.multi_agent.debug_recorder import DebugFilterState
from src.multi_agent.debug_render import DashboardRenderer


def test_dashboard_renderer_renders_empty_state() -> None:
    renderer = DashboardRenderer()
    renderable = renderer.render(
        config_path="control_config.yaml",
        uptime_seconds=12.0,
        log_level="DEBUG",
        execution_enabled=False,
        status={"agents": {}, "capital": {}, "active_consensuses": [], "recent_consensus": []},
        snapshot={
            "scan_candidates": [],
            "threshold_checks": [],
            "signals": [],
            "decisions": [],
            "execution_attempts": [],
            "errors": [],
            "logs": [],
        },
        filter_state=DebugFilterState(),
        key_map=[],
        last_action=None,
    )
    console = Console(record=True, width=140)
    console.print(renderable)
    output = console.export_text()
    assert "Multi-Agent Local Debug" in output
    assert "Recent Signals" in output
    assert "Live Logs" in output


def test_dashboard_renderer_shows_key_mapping_and_last_action() -> None:
    renderer = DashboardRenderer()
    renderable = renderer.render(
        config_path="cfg.yaml",
        uptime_seconds=1.0,
        log_level="INFO",
        execution_enabled=True,
        status={"agents": {}, "capital": {}, "active_consensuses": [], "recent_consensus": []},
        snapshot={
            "scan_candidates": [],
            "threshold_checks": [],
            "signals": [],
            "decisions": [],
            "execution_attempts": [],
            "errors": [],
            "logs": [],
        },
        filter_state=DebugFilterState(),
        key_map=[(1, "sniper"), (2, "news_reader")],
        last_action="force evaluate sniper: no signal",
    )
    console = Console(record=True, width=140)
    console.print(renderable)
    output = console.export_text()
    assert "last_action=force evaluate sniper: no signal" in output
    assert "1=sniper 2=news_reader" in output


def test_dashboard_renderer_renders_recorded_logs_inside_panel() -> None:
    renderer = DashboardRenderer()
    renderable = renderer.render(
        config_path="cfg.yaml",
        uptime_seconds=1.0,
        log_level="DEBUG",
        execution_enabled=True,
        status={"agents": {}, "capital": {}, "active_consensuses": [], "recent_consensus": []},
        snapshot={
            "scan_candidates": [],
            "threshold_checks": [],
            "signals": [],
            "decisions": [],
            "execution_attempts": [],
            "errors": [],
            "logs": [
                {
                    "level": "WARNING",
                    "logger": "multi_agent.overlap_coordinator",
                    "message": "overlap_provider_candidate_fetch_timeout provider=NewsMarketProvider timeout=10.0s",
                    "rendered_line": "13:39:15 | WARNING | overlap_coordinator | overlap_provider_candidate_fetch_timeout provider=NewsMarketProvider timeout=10.0s",
                    "category": "all",
                }
            ],
        },
        filter_state=DebugFilterState(),
        key_map=[],
        last_action=None,
    )
    console = Console(record=True, width=140)
    console.print(renderable)
    output = console.export_text()
    assert "overlap_provider_candidate_fetch_timeout" in output
