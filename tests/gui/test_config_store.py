from __future__ import annotations

from pathlib import Path

import yaml

from src.gui.models.config_store import ControlConfigStore, DEFAULTS


def test_load_missing_returns_defaults(tmp_path: Path) -> None:
    store = ControlConfigStore(path=tmp_path / "control_config.yaml")

    assert store.load() == DEFAULTS


def test_save_writes_only_control_keys(tmp_path: Path) -> None:
    path = tmp_path / "control_config.yaml"
    store = ControlConfigStore(path=path)

    store.save(
        {
            "risk_profile": "BALANCED",
            "dry_run": False,
            "martingale_enabled": True,
            "paper_mode": True,
            "martingale_strategy": "FIBONACCI",
            "extra_key": "ignored",
        }
    )

    assert yaml.safe_load(path.read_text(encoding="utf-8")) == {
        "risk_profile": "BALANCED",
        "dry_run": False,
        "martingale_enabled": True,
        "paper_mode": True,
        "martingale_strategy": "FIBONACCI",
    }
