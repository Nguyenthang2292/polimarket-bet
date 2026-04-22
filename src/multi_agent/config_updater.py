from __future__ import annotations

import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

_LIVE_UPDATABLE_PARAMS = {
    "budget_limit",
    "gemini_filter",
    "signal_ttl_seconds",
    "enable_search",
}

_RESTART_REQUIRED_PARAMS = {
    "interval_seconds",
    "enabled",
}


class ConfigUpdater:
    """Persist /agents set updates into control_config.yaml and apply live runtime changes."""

    def __init__(self, config_path: Path, orchestrator: Any) -> None:
        self._path = Path(config_path)
        self._orchestrator = orchestrator

    def update(self, agent_name: str, param: str, value: str) -> str:
        name = str(agent_name or "").strip().lower()
        key = str(param or "").strip()
        if not name:
            return "❌ Usage: /agents set <name> <param> <value>"
        if not key:
            return "❌ Param is required."

        if key in _RESTART_REQUIRED_PARAMS:
            return f"❌ Param `{key}` requires restart."
        if key not in _LIVE_UPDATABLE_PARAMS:
            valid = ", ".join(sorted(_LIVE_UPDATABLE_PARAMS))
            return f"❌ Unknown param `{key}`. Valid: {valid}"

        try:
            raw = self._load_yaml()
        except Exception as exc:
            return f"❌ Failed to load config: {exc}"
        multi = raw.setdefault("multi_agent", {})
        if not isinstance(multi, dict):
            return "❌ Invalid config schema: `multi_agent` must be a mapping."
        agents = multi.setdefault("agents", {})
        if not isinstance(agents, dict):
            return "❌ Invalid config schema: `multi_agent.agents` must be a mapping."
        agent_cfg = agents.get(name)
        if not isinstance(agent_cfg, dict):
            return f"❌ Unknown agent `{name}`."

        try:
            parsed_value = self._parse_value(key, value)
        except ValueError as exc:
            return f"❌ Invalid value for `{key}`: {exc}"

        old_value = agent_cfg.get(key)
        agent_cfg[key] = parsed_value
        backup = self._backup_path()

        try:
            shutil.copy2(self._path, backup)
            self._atomic_write(raw)
        except Exception as exc:
            return f"❌ Persist failed: {exc}"

        try:
            apply_live = getattr(self._orchestrator, "apply_live_config", None)
            if callable(apply_live):
                apply_live(name, key, parsed_value)
        except Exception as exc:
            return f"⚠️ Persisted but apply_live_config failed: {exc}"

        return (
            f"✅ `{name}.{key}` updated: `{old_value}` -> `{parsed_value}` "
            f"(backup: `{backup.name}`)"
        )

    def _load_yaml(self) -> dict[str, Any]:
        if not self._path.exists():
            raise FileNotFoundError(f"Config file not found: {self._path}")
        payload = yaml.safe_load(self._path.read_text(encoding="utf-8")) or {}
        if not isinstance(payload, dict):
            raise ValueError("Config root must be a mapping")
        return payload

    def _atomic_write(self, payload: dict[str, Any]) -> None:
        tmp_path = self._path.with_suffix(self._path.suffix + ".tmp")
        tmp_path.write_text(
            yaml.safe_dump(payload, sort_keys=False, allow_unicode=True),
            encoding="utf-8",
        )
        tmp_path.replace(self._path)

    def _backup_path(self) -> Path:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
        return self._path.with_suffix(f"{self._path.suffix}.bak.{stamp}")

    @staticmethod
    def _parse_value(param: str, raw: str) -> object:
        value = str(raw or "").strip()
        if param in {"gemini_filter", "enable_search"}:
            lowered = value.lower()
            if lowered in {"1", "true", "yes", "on"}:
                return True
            if lowered in {"0", "false", "no", "off"}:
                return False
            raise ValueError("expected on/off or true/false")
        if param == "budget_limit":
            return float(value)
        if param == "signal_ttl_seconds":
            return int(float(value))
        return value
