from __future__ import annotations

from pathlib import Path

import yaml

from src.multi_agent.config_updater import ConfigUpdater


class _StubOrchestrator:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, object]] = []

    def apply_live_config(self, agent_name: str, param: str, value: object) -> None:
        self.calls.append((agent_name, param, value))


def _write_config(path: Path) -> None:
    path.write_text(
        yaml.safe_dump(
            {
                "multi_agent": {
                    "agents": {
                        "sniper": {
                            "budget_limit": 300,
                            "signal_ttl_seconds": 300,
                            "gemini_filter": True,
                            "enable_search": False,
                        }
                    }
                }
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )


def test_reject_unknown_param(tmp_path: Path) -> None:
    config_path = tmp_path / "control_config.yaml"
    _write_config(config_path)
    updater = ConfigUpdater(config_path, _StubOrchestrator())

    message = updater.update("sniper", "unknown_param", "1")

    assert "Unknown param" in message


def test_backup_file_created_and_apply_live_called(tmp_path: Path) -> None:
    config_path = tmp_path / "control_config.yaml"
    _write_config(config_path)
    orchestrator = _StubOrchestrator()
    updater = ConfigUpdater(config_path, orchestrator)

    message = updater.update("sniper", "gemini_filter", "off")

    assert "updated" in message
    backups = list(tmp_path.glob("control_config.yaml.bak.*"))
    assert backups, "backup should be created before write"
    assert orchestrator.calls == [("sniper", "gemini_filter", False)]


def test_atomic_write_updates_yaml_content(tmp_path: Path) -> None:
    config_path = tmp_path / "control_config.yaml"
    _write_config(config_path)
    updater = ConfigUpdater(config_path, _StubOrchestrator())

    updater.update("sniper", "signal_ttl_seconds", "120")

    loaded = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    assert loaded["multi_agent"]["agents"]["sniper"]["signal_ttl_seconds"] == 120
    tmp_path_file = tmp_path / "control_config.yaml.tmp"
    assert not tmp_path_file.exists()
