from __future__ import annotations

import logging
import os
import tempfile
from pathlib import Path
from typing import Any, Literal

import yaml

_LOGGER = logging.getLogger(__name__)
_LIVE_TRADING_PATCH_KEYS = frozenset(
    {
        "risk_profile",
        "fast_scan_enabled",
        "tp_pos_enabled",
        "order_max_usdc",
        "max_concurrent_live_orders",
    }
)
_LIVE_TRADE_GROUP_BY_KEY = {
    "risk_profile": "mode",
    "fast_scan_enabled": "execution",
    "order_max_usdc": "execution",
    "max_concurrent_live_orders": "execution",
    "tp_pos_enabled": "take_profit",
}


class ConfigWriter:
    def __init__(
        self,
        config_path: str,
        *,
        target: Literal["multi_agent", "btc_auto", "live_trading"] = "multi_agent",
    ) -> None:
        self._path = Path(config_path)
        self._target = target

    def read(self) -> dict[str, Any]:
        if not self._path.exists():
            return {}
        try:
            payload = yaml.safe_load(self._path.read_text(encoding="utf-8")) or {}
        except Exception:
            _LOGGER.exception("config_writer.read_failed path=%s", self._path)
            return {}
        return payload if isinstance(payload, dict) else {}

    def apply_patch(self, patch: dict[str, Any]) -> bool:
        current = self.read()
        merged = self._deep_merge(current, patch)
        if self._target == "live_trading":
            merged = _canonicalize_live_trading_config(merged)
        self._path.parent.mkdir(parents=True, exist_ok=True)

        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                "w",
                encoding="utf-8",
                dir=str(self._path.parent),
                prefix=f".{self._path.name}.",
                suffix=".tmp",
                delete=False,
            ) as fh:
                tmp_path = Path(fh.name)
                yaml.safe_dump(merged, fh, default_flow_style=False, allow_unicode=True, sort_keys=False)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_path, self._path)
            _LOGGER.info("config_writer.applied patch=%s", list(patch.keys()))
            return True
        except Exception:
            _LOGGER.exception("config_writer.write_failed")
            if tmp_path is not None:
                tmp_path.unlink(missing_ok=True)
            return False

    def _deep_merge(self, base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
        result: dict[str, Any] = dict(base)
        for key, value in patch.items():
            if isinstance(value, dict) and isinstance(result.get(key), dict):
                result[key] = self._deep_merge(result[key], value)  # type: ignore[arg-type]
            else:
                result[key] = value
        return result


def _canonicalize_live_trading_config(payload: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = dict(payload)
    live_trade = result.get("live_trade")
    live_trade = dict(live_trade) if isinstance(live_trade, dict) else {}

    values: dict[str, Any] = {}
    for key in _LIVE_TRADING_PATCH_KEYS:
        found, value = _find_nested_key(live_trade, key)
        if found:
            values[key] = value

    for key in _LIVE_TRADING_PATCH_KEYS:
        if key in result:
            values[key] = result.pop(key)

    for key, value in values.items():
        _remove_nested_key(live_trade, key)
        group_name = _LIVE_TRADE_GROUP_BY_KEY.get(key)
        if group_name:
            group = live_trade.get(group_name)
            if not isinstance(group, dict):
                group = {}
                live_trade[group_name] = group
            group[key] = value
        else:
            live_trade[key] = value

    if live_trade:
        result["live_trade"] = live_trade
    return result


def _find_nested_key(node: dict[str, Any], key: str) -> tuple[bool, Any]:
    if key in node:
        return True, node[key]
    for value in node.values():
        if isinstance(value, dict):
            found, nested = _find_nested_key(value, key)
            if found:
                return True, nested
    return False, None


def _remove_nested_key(node: dict[str, Any], key: str) -> None:
    node.pop(key, None)
    for value in node.values():
        if isinstance(value, dict):
            _remove_nested_key(value, key)
