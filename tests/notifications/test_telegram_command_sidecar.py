from __future__ import annotations

import json

import yaml

from src.notifications.telegram_command_sidecar import (
    _format_agents_status,
    _format_ensemble_status,
)


def test_agents_status_uses_runtime_snapshot(tmp_path):
    snapshot_path = tmp_path / "status.json"
    config_path = tmp_path / "control_config.yaml"
    snapshot_path.write_text(
        json.dumps(
            {
                "generated_at": "2026-04-23T04:00:00+00:00",
                "status": {
                    "agents": {
                        "sniper": {
                            "status": "RUNNING",
                            "last_evaluated": "2026-04-23T03:59:00+00:00",
                            "consecutive_errors": 0,
                        }
                    },
                    "capital": {
                        "sniper": {
                            "deployed": 12.0,
                            "budget_limit": 300.0,
                            "utilization_pct": 4.0,
                        },
                        "ensemble": {
                            "deployed": 20.0,
                            "budget_limit": 600.0,
                        },
                    },
                    "active_consensuses": [{"id": "c1"}],
                },
            }
        ),
        encoding="utf-8",
    )
    config_path.write_text("multi_agent: {}\n", encoding="utf-8")

    result = _format_agents_status(config_path=config_path, snapshot_path=snapshot_path)

    assert "Multi-Agent Status" in result
    assert "`sniper`" in result
    assert "cap:$12/$300" in result
    assert "Ensemble: 1 active" in result


def test_agents_status_falls_back_to_config(tmp_path):
    snapshot_path = tmp_path / "missing.json"
    config_path = tmp_path / "control_config.yaml"
    config_path.write_text(
        yaml.safe_dump(
            {
                "multi_agent": {
                    "agents": {
                        "news_reader": {
                            "enabled": True,
                            "interval_seconds": 300,
                            "budget_limit": 300,
                        }
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    result = _format_agents_status(config_path=config_path, snapshot_path=snapshot_path)

    assert "Snapshot not available" in result
    assert "`news_reader`" in result
    assert "enabled=true" in result


def test_ensemble_status_uses_config_thresholds_without_snapshot(tmp_path):
    snapshot_path = tmp_path / "missing.json"
    config_path = tmp_path / "control_config.yaml"
    config_path.write_text(
        yaml.safe_dump(
            {
                "multi_agent": {
                    "ensemble": {
                        "min_consensus": 3,
                        "ensemble_budget": 600,
                        "execution_enabled": True,
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    result = _format_ensemble_status(config_path=config_path, snapshot_path=snapshot_path)

    assert "Ensemble Status" in result
    assert "min_consensus: `3`" in result
    assert "execution_enabled: `True`" in result
    assert "Snapshot not available" in result
