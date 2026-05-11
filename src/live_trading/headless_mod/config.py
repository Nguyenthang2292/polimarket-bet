from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import structlog

logger = structlog.get_logger()

_POLYMARKET_REQUIRED_KEYS: tuple[str, ...] = (
    "POLYMARKET_PRIVATE_KEY",
    "POLYMARKET_API_KEY",
    "POLYMARKET_API_SECRET",
    "POLYMARKET_API_PASSPHRASE",
    "POLYMARKET_FUNDER_ADDRESS",
)
# Backward-compatible alias for older tests/importers.
_REQUIRED_KEYS: tuple[str, ...] = _POLYMARKET_REQUIRED_KEYS
_DEFAULT_PROFILE_DIRS: dict[str, Path] = {
    "grok": Path("browser-profiles") / "grok",
    "gemini": Path("browser-profiles") / "gemini",
    "twitter": Path("browser-profiles") / "twitter",
}
_DEFAULT_COOKIE_PATHS: dict[str, Path] = {
    "grok": Path(".cookies") / "grok.json",
    "gemini": Path(".cookies") / "gemini.json",
    "twitter": Path(".cookies") / "twitter.json",
}
_LIVE_TRADE_CONTROL_KEYS: frozenset[str] = frozenset(
    {
        "risk_profile",
        "dry_run",
        "martingale_enabled",
        "paper_mode",
        "martingale_strategy",
        "sports_max_horizon_hours",
        "live_orders_refresh_sec",
        "maker_repost_timeout_sec",
        "maker_reprice_ticks",
        "scan_interval_sec",
        "scan_market_limit",
        "fast_scan_enabled",
        "order_max_usdc",
        "max_concurrent_live_orders",
        "tp_pos_enabled",
        "tp_pos_target_pct",
        "tp_pos_slippage_pct",
        "tp_pos_scan_interval_sec",
        "tp_pos_retry_max",
        "tp_pos_retry_backoff_sec",
        "tp_pos_fast_scan_interval_ms",
        "tp_pos_degraded_alert_sec",
        "tp_pos_allow_stale_quote_close",
        "tp_tiers",
        "information_gate_enabled",
        "information_min_kl_bits",
        "information_max_kl_bits",
        "information_min_entropy_bits",
        "information_max_entropy_bits",
        "information_require_ev_positive",
        "information_prob_clip_min",
        "information_prob_clip_max",
        "information_ledger_enabled",
        "information_ledger_path",
        "information_settlement_reconcile_interval_sec",
        "information_settlement_max_records_per_cycle",
        "position_revalidation_enabled",
        "position_revalidation_min_age_sec",
        "position_revalidation_scan_interval_sec",
        "position_revalidation_max_per_cycle",
        "position_revalidation_min_recheck_sec",
        "position_revalidation_enrichment_cooldown_sec",
        "position_revalidation_require_tracked_entry",
        "position_revalidation_require_complete_entry_snapshot",
        "position_revalidation_min_pnl_usdc",
        "position_revalidation_min_pnl_pct",
        "position_revalidation_slippage_reserve_pct",
        "position_revalidation_allow_stale_quote_close",
        "position_revalidation_min_remaining_edge_pp",
        "position_revalidation_reversal_buffer_pp",
        "position_revalidation_adverse_move_pp",
        "position_revalidation_min_remaining_ev",
        "position_revalidation_close_reason",
        "position_revalidation_shadow_only",
    }
)
_LIVE_TRADE_GROUP_BY_KEY: dict[str, str] = {
    "risk_profile": "mode",
    "dry_run": "mode",
    "martingale_enabled": "mode",
    "paper_mode": "mode",
    "martingale_strategy": "mode",
    "sports_max_horizon_hours": "execution",
    "live_orders_refresh_sec": "execution",
    "maker_repost_timeout_sec": "execution",
    "maker_reprice_ticks": "execution",
    "scan_interval_sec": "execution",
    "scan_market_limit": "execution",
    "fast_scan_enabled": "execution",
    "order_max_usdc": "execution",
    "max_concurrent_live_orders": "execution",
    "tp_pos_enabled": "take_profit",
    "tp_pos_target_pct": "take_profit",
    "tp_pos_slippage_pct": "take_profit",
    "tp_pos_scan_interval_sec": "take_profit",
    "tp_pos_retry_max": "take_profit",
    "tp_pos_retry_backoff_sec": "take_profit",
    "tp_pos_fast_scan_interval_ms": "take_profit",
    "tp_pos_degraded_alert_sec": "take_profit",
    "tp_pos_allow_stale_quote_close": "take_profit",
    "tp_tiers": "take_profit",
    "information_gate_enabled": "information",
    "information_min_kl_bits": "information",
    "information_max_kl_bits": "information",
    "information_min_entropy_bits": "information",
    "information_max_entropy_bits": "information",
    "information_require_ev_positive": "information",
    "information_prob_clip_min": "information",
    "information_prob_clip_max": "information",
    "information_ledger_enabled": "information",
    "information_ledger_path": "information",
    "information_settlement_reconcile_interval_sec": "information",
    "information_settlement_max_records_per_cycle": "information",
    "position_revalidation_enabled": "revalidation",
    "position_revalidation_min_age_sec": "revalidation",
    "position_revalidation_scan_interval_sec": "revalidation",
    "position_revalidation_max_per_cycle": "revalidation",
    "position_revalidation_min_recheck_sec": "revalidation",
    "position_revalidation_enrichment_cooldown_sec": "revalidation",
    "position_revalidation_require_tracked_entry": "revalidation",
    "position_revalidation_require_complete_entry_snapshot": "revalidation",
    "position_revalidation_min_pnl_usdc": "revalidation",
    "position_revalidation_min_pnl_pct": "revalidation",
    "position_revalidation_slippage_reserve_pct": "revalidation",
    "position_revalidation_allow_stale_quote_close": "revalidation",
    "position_revalidation_min_remaining_edge_pp": "revalidation",
    "position_revalidation_reversal_buffer_pp": "revalidation",
    "position_revalidation_adverse_move_pp": "revalidation",
    "position_revalidation_min_remaining_ev": "revalidation",
    "position_revalidation_close_reason": "revalidation",
    "position_revalidation_shadow_only": "revalidation",
}


def _str_flag(name: str, default: bool = False) -> bool:
    val = str(os.getenv(name, "")).lower().strip()
    if not val:
        return default
    return val in ("true", "1", "yes", "on")


def _use_headless_grok() -> bool:
    return _str_flag("USE_HEADLESS_GROK", False)


def _use_headless_gemini() -> bool:
    return _str_flag("USE_HEADLESS_GEMINI", False)


def _use_headless_twitter() -> bool:
    return _str_flag("USE_HEADLESS_TWITTER", False)


def _sentiment_pipeline_enabled() -> bool:
    return _str_flag("SENTIMENT_PIPELINE_ENABLED", False)


def _grok_api_fallback_enabled() -> bool:
    return _str_flag("GROK_API_FALLBACK_ENABLED", False)


def _gemini_api_fallback_enabled() -> bool:
    return _str_flag("GEMINI_API_FALLBACK_ENABLED", False)


def _resolve_gemini_key_string() -> str:
    for var in ("GEMINI_API_KEYS", "GEMINI_TEXT_API_KEYS", "GEMINI_TEXT_API_KEY"):
        value = str(os.getenv(var, "")).strip()
        if value:
            return value
    return ""


def _resolve_deepseek_key_string() -> str:
    for var in ("DEEPSEEK_API_KEYS", "DEEPSEEK_API_KEY"):
        value = str(os.getenv(var, "")).strip()
        if value:
            return value
    return ""


def _float_env(name: str, default: float) -> float:
    val = str(os.getenv(name, "")).strip()
    if not val:
        return default
    try:
        return float(val)
    except ValueError:
        return default


def _int_env(name: str, default: int) -> int:
    val = str(os.getenv(name, "")).strip()
    if not val:
        return default
    try:
        return int(val)
    except ValueError:
        return default


def _normalize_int(
    value: Any,
    *,
    default: int,
    minimum: int,
    maximum: int,
) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        parsed = int(default)
    if parsed < minimum:
        return minimum
    if parsed > maximum:
        return maximum
    return parsed


def _normalize_float(
    value: Any,
    *,
    default: float,
    minimum: float,
    maximum: float,
) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        parsed = float(default)
    if parsed < minimum:
        return minimum
    if parsed > maximum:
        return maximum
    return parsed


def _load_control_config_payload() -> dict[str, Any]:
    import yaml

    candidates = [
        Path(str(os.getenv("CONTROL_CONFIG_PATH", "")).strip()) if str(os.getenv("CONTROL_CONFIG_PATH", "")).strip() else None,
        Path("control_config.yaml"),
        Path(__file__).resolve().parents[2] / "control_config.yaml",
    ]
    for candidate in candidates:
        if candidate is None:
            continue
        try:
            if not candidate.exists():
                continue
            raw = yaml.safe_load(candidate.read_text(encoding="utf-8")) or {}
            if isinstance(raw, dict):
                return raw
        except Exception as exc:
            logger.warning("headless.tp_config_load_failed", path=str(candidate), error=str(exc))
    return {}


def _flatten_live_trade_values(live_trade: dict[str, Any]) -> dict[str, Any]:
    flat: dict[str, Any] = {}

    for item_key, item_value in live_trade.items():
        if item_key in _LIVE_TRADE_CONTROL_KEYS and not isinstance(item_value, dict):
            flat[item_key] = item_value

    stack: list[dict[str, Any]] = [live_trade]
    while stack:
        current = stack.pop()
        for item_key, item_value in current.items():
            if isinstance(item_value, dict):
                stack.append(item_value)
                continue
            if item_key in _LIVE_TRADE_CONTROL_KEYS and item_key not in flat:
                flat[item_key] = item_value
    return flat


def _remove_live_trade_key(node: dict[str, Any], key: str) -> None:
    node.pop(key, None)
    for child in node.values():
        if isinstance(child, dict):
            _remove_live_trade_key(child, key)


def _control_config_value(payload: dict[str, Any], key: str, default: Any = None) -> Any:
    live_trade = payload.get("live_trade")
    if isinstance(live_trade, dict):
        flattened = _flatten_live_trade_values(live_trade)
        if key in flattened:
            return flattened.get(key)
    return payload.get(key, default)


def _control_config_has(payload: dict[str, Any], key: str) -> bool:
    live_trade = payload.get("live_trade")
    if isinstance(live_trade, dict):
        return key in _flatten_live_trade_values(live_trade)
    return key in payload


def _merge_control_config_patch(existing: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    merged: dict[str, Any] = dict(existing)
    live_trade = merged.get("live_trade")
    route_live_keys = isinstance(live_trade, dict) or any(key in _LIVE_TRADE_CONTROL_KEYS for key in patch)

    for key, value in patch.items():
        if route_live_keys and key in _LIVE_TRADE_CONTROL_KEYS:
            current_live_trade = merged.get("live_trade")
            if not isinstance(current_live_trade, dict):
                current_live_trade = {}
                merged["live_trade"] = current_live_trade
            _remove_live_trade_key(current_live_trade, key)
            group_name = _LIVE_TRADE_GROUP_BY_KEY.get(key)
            if group_name:
                group = current_live_trade.get(group_name)
                if not isinstance(group, dict):
                    group = {}
                    current_live_trade[group_name] = group
                group[key] = value
            else:
                current_live_trade[key] = value
            merged.pop(key, None)
        else:
            merged[key] = value
    return merged


def _write_control_config_patch(patch: dict[str, Any]) -> bool:
    import shutil
    import yaml

    candidates = [
        Path(str(os.getenv("CONTROL_CONFIG_PATH", "")).strip()) if str(os.getenv("CONTROL_CONFIG_PATH", "")).strip() else None,
        Path("control_config.yaml"),
        Path(__file__).resolve().parents[2] / "control_config.yaml",
    ]
    target: Path | None = None
    existing: dict[str, Any] = {}
    first_existing: Path | None = None

    for candidate in candidates:
        if candidate is None:
            continue
        if candidate.exists():
            if first_existing is None:
                first_existing = candidate
            try:
                raw = yaml.safe_load(candidate.read_text(encoding="utf-8")) or {}
                if isinstance(raw, dict):
                    existing = raw
                    target = candidate
                    break
            except Exception as exc:
                logger.warning("headless.control_config_load_failed", path=str(candidate), error=str(exc))
        elif target is None:
            target = candidate

    if target is None:
        target = first_existing or Path("control_config.yaml")

    merged = _merge_control_config_patch(existing, patch)
    tmp = target.with_suffix(".yaml.tmp")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(yaml.safe_dump(merged, allow_unicode=True, sort_keys=False), encoding="utf-8")
        shutil.move(str(tmp), str(target))
        return True
    except Exception as exc:
        logger.warning("headless.control_config_write_failed", path=str(target), error=str(exc))
        try:
            tmp.unlink(missing_ok=True)
        except Exception:
            pass
        return False


def _resolve_take_profit_runtime_config() -> dict[str, bool | float | int]:
    from src.config import settings

    config: dict[str, bool | float | int] = {
        "enabled": bool(settings.tp_pos_enabled),
        "target_pct": float(settings.tp_pos_target_pct),
        "slippage_pct": float(settings.tp_pos_slippage_pct),
        "scan_interval_sec": int(settings.tp_pos_scan_interval_sec),
        "retry_max": int(settings.tp_pos_retry_max),
        "retry_backoff_sec": float(settings.tp_pos_retry_backoff_sec),
        "fast_scan_interval_ms": int(settings.tp_pos_fast_scan_interval_ms),
        "degraded_alert_sec": float(settings.tp_pos_degraded_alert_sec),
        "allow_stale_quote_close": bool(settings.tp_pos_allow_stale_quote_close),
    }
    payload = _load_control_config_payload()

    if not isinstance(payload, dict):
        payload = {}

    config["enabled"] = bool(_control_config_value(payload, "tp_pos_enabled", config["enabled"]))
    config["target_pct"] = _normalize_float(
        _control_config_value(payload, "tp_pos_target_pct", config["target_pct"]),
        default=float(config["target_pct"]),
        minimum=0.1,
        maximum=1000.0,
    )
    config["slippage_pct"] = _normalize_float(
        _control_config_value(payload, "tp_pos_slippage_pct", config["slippage_pct"]),
        default=float(config["slippage_pct"]),
        minimum=0.0,
        maximum=100.0,
    )
    config["scan_interval_sec"] = _normalize_int(
        _control_config_value(payload, "tp_pos_scan_interval_sec", config["scan_interval_sec"]),
        default=int(config["scan_interval_sec"]),
        minimum=1,
        maximum=300,
    )
    config["retry_max"] = _normalize_int(
        _control_config_value(payload, "tp_pos_retry_max", config["retry_max"]),
        default=int(config["retry_max"]),
        minimum=1,
        maximum=20,
    )
    config["retry_backoff_sec"] = _normalize_float(
        _control_config_value(payload, "tp_pos_retry_backoff_sec", config["retry_backoff_sec"]),
        default=float(config["retry_backoff_sec"]),
        minimum=0.1,
        maximum=60.0,
    )
    config["fast_scan_interval_ms"] = _normalize_int(
        _control_config_value(payload, "tp_pos_fast_scan_interval_ms", config["fast_scan_interval_ms"]),
        default=int(config["fast_scan_interval_ms"]),
        minimum=100,
        maximum=3000,
    )
    config["degraded_alert_sec"] = _normalize_float(
        _control_config_value(payload, "tp_pos_degraded_alert_sec", config["degraded_alert_sec"]),
        default=float(config["degraded_alert_sec"]),
        minimum=5.0,
        maximum=3600.0,
    )
    config["allow_stale_quote_close"] = bool(
        _control_config_value(payload, "tp_pos_allow_stale_quote_close", config["allow_stale_quote_close"])
    )

    if _control_config_has(payload, "tp_tiers"):
        config["tp_tiers"] = _control_config_value(payload, "tp_tiers")

    settings.tp_pos_enabled = bool(config["enabled"])
    settings.tp_pos_target_pct = float(config["target_pct"])
    settings.tp_pos_slippage_pct = float(config["slippage_pct"])
    settings.tp_pos_scan_interval_sec = int(config["scan_interval_sec"])
    settings.tp_pos_retry_max = int(config["retry_max"])
    settings.tp_pos_retry_backoff_sec = float(config["retry_backoff_sec"])
    settings.tp_pos_fast_scan_interval_ms = int(config["fast_scan_interval_ms"])
    settings.tp_pos_degraded_alert_sec = float(config["degraded_alert_sec"])
    settings.tp_pos_allow_stale_quote_close = bool(config["allow_stale_quote_close"])

    return config


def _coerce_bool(value: Any, *, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    if isinstance(value, (int, float)):
        return value != 0
    text = str(value).strip().lower()
    if not text:
        return default
    if text in {"true", "1", "yes", "on"}:
        return True
    if text in {"false", "0", "no", "off"}:
        return False
    return default


def _resolve_fast_scan_enabled(default_enabled: bool) -> tuple[bool, bool]:
    payload = _load_control_config_payload()
    if isinstance(payload, dict) and _control_config_has(payload, "fast_scan_enabled"):
        return _coerce_bool(_control_config_value(payload, "fast_scan_enabled"), default=bool(default_enabled)), True
    return bool(default_enabled), False


def _resolve_order_cap_from_control_config(default: float) -> tuple[float, bool]:
    payload = _load_control_config_payload()
    if isinstance(payload, dict) and _control_config_has(payload, "order_max_usdc"):
        cap = _normalize_float(
            _control_config_value(payload, "order_max_usdc"),
            default=default,
            minimum=0.0,
            maximum=1_000_000.0,
        )
        return cap, True
    return default, False


def _apply_control_config_runtime_overrides() -> None:
    from src.config import settings

    payload = _load_control_config_payload()
    if not isinstance(payload, dict):
        return

    risk_profile = _control_config_value(payload, "risk_profile")
    if risk_profile is not None:
        normalized_profile = str(risk_profile).strip().lower()
        if normalized_profile in {"light", "balanced", "aggressive"}:
            settings.risk_profile = normalized_profile  # type: ignore[assignment]

    if _control_config_has(payload, "max_concurrent_live_orders"):
        settings.max_concurrent_live_orders = _normalize_int(
            _control_config_value(payload, "max_concurrent_live_orders"),
            default=int(getattr(settings, "max_concurrent_live_orders", 5)),
            minimum=1,
            maximum=20,
        )

    if _control_config_has(payload, "order_max_usdc"):
        settings.order_max_usdc = _normalize_float(
            _control_config_value(payload, "order_max_usdc"),
            default=float(getattr(settings, "order_max_usdc", 500.0)),
            minimum=0.0,
            maximum=1_000_000.0,
        )

    if _control_config_has(payload, "fast_scan_enabled"):
        settings.fast_scan_enabled = _coerce_bool(
            _control_config_value(payload, "fast_scan_enabled"),
            default=bool(getattr(settings, "fast_scan_enabled", False)),
        )

    if _control_config_has(payload, "scan_interval_sec"):
        settings.scan_interval_sec = _normalize_int(
            _control_config_value(payload, "scan_interval_sec"),
            default=int(getattr(settings, "scan_interval_sec", 30)),
            minimum=1,
            maximum=86_400,
        )

    if _control_config_has(payload, "scan_market_limit"):
        settings.scan_market_limit = _normalize_int(
            _control_config_value(payload, "scan_market_limit"),
            default=int(getattr(settings, "scan_market_limit", 30)),
            minimum=1,
            maximum=500,
        )

    if _control_config_has(payload, "information_gate_enabled"):
        settings.information_gate_enabled = _coerce_bool(
            _control_config_value(payload, "information_gate_enabled"),
            default=bool(getattr(settings, "information_gate_enabled", False)),
        )

    if _control_config_has(payload, "information_min_kl_bits"):
        settings.information_min_kl_bits = _normalize_float(
            _control_config_value(payload, "information_min_kl_bits"),
            default=float(getattr(settings, "information_min_kl_bits", 0.05)),
            minimum=0.0,
            maximum=10.0,
        )

    if _control_config_has(payload, "information_max_kl_bits"):
        settings.information_max_kl_bits = _normalize_float(
            _control_config_value(payload, "information_max_kl_bits"),
            default=float(getattr(settings, "information_max_kl_bits", 0.30)),
            minimum=0.0,
            maximum=10.0,
        )

    if _control_config_has(payload, "information_min_entropy_bits"):
        settings.information_min_entropy_bits = _normalize_float(
            _control_config_value(payload, "information_min_entropy_bits"),
            default=float(getattr(settings, "information_min_entropy_bits", 0.20)),
            minimum=0.0,
            maximum=1.0,
        )

    if _control_config_has(payload, "information_max_entropy_bits"):
        settings.information_max_entropy_bits = _normalize_float(
            _control_config_value(payload, "information_max_entropy_bits"),
            default=float(getattr(settings, "information_max_entropy_bits", 0.98)),
            minimum=0.0,
            maximum=1.0,
        )

    if _control_config_has(payload, "information_require_ev_positive"):
        settings.information_require_ev_positive = _coerce_bool(
            _control_config_value(payload, "information_require_ev_positive"),
            default=bool(getattr(settings, "information_require_ev_positive", True)),
        )

    if _control_config_has(payload, "information_prob_clip_min"):
        settings.information_prob_clip_min = _normalize_float(
            _control_config_value(payload, "information_prob_clip_min"),
            default=float(getattr(settings, "information_prob_clip_min", 0.01)),
            minimum=0.0,
            maximum=1.0,
        )

    if _control_config_has(payload, "information_prob_clip_max"):
        settings.information_prob_clip_max = _normalize_float(
            _control_config_value(payload, "information_prob_clip_max"),
            default=float(getattr(settings, "information_prob_clip_max", 0.99)),
            minimum=0.0,
            maximum=1.0,
        )

    if _control_config_has(payload, "information_ledger_enabled"):
        settings.information_ledger_enabled = _coerce_bool(
            _control_config_value(payload, "information_ledger_enabled"),
            default=bool(getattr(settings, "information_ledger_enabled", False)),
        )

    if _control_config_has(payload, "information_ledger_path"):
        ledger_path = str(
            _control_config_value(payload, "information_ledger_path", getattr(settings, "information_ledger_path", ""))
        ).strip()
        if ledger_path:
            settings.information_ledger_path = ledger_path

    if _control_config_has(payload, "information_settlement_reconcile_interval_sec"):
        settings.information_settlement_reconcile_interval_sec = _normalize_int(
            _control_config_value(payload, "information_settlement_reconcile_interval_sec"),
            default=int(getattr(settings, "information_settlement_reconcile_interval_sec", 300)),
            minimum=1,
            maximum=86_400,
        )

    if _control_config_has(payload, "information_settlement_max_records_per_cycle"):
        settings.information_settlement_max_records_per_cycle = _normalize_int(
            _control_config_value(payload, "information_settlement_max_records_per_cycle"),
            default=int(getattr(settings, "information_settlement_max_records_per_cycle", 100)),
            minimum=1,
            maximum=10_000,
        )

    if _control_config_has(payload, "position_revalidation_enabled"):
        settings.position_revalidation_enabled = _coerce_bool(
            _control_config_value(payload, "position_revalidation_enabled"),
            default=bool(getattr(settings, "position_revalidation_enabled", False)),
        )

    if _control_config_has(payload, "position_revalidation_min_age_sec"):
        settings.position_revalidation_min_age_sec = _normalize_int(
            _control_config_value(payload, "position_revalidation_min_age_sec"),
            default=int(getattr(settings, "position_revalidation_min_age_sec", 1800)),
            minimum=60,
            maximum=604_800,
        )

    if _control_config_has(payload, "position_revalidation_scan_interval_sec"):
        settings.position_revalidation_scan_interval_sec = _normalize_int(
            _control_config_value(payload, "position_revalidation_scan_interval_sec"),
            default=int(getattr(settings, "position_revalidation_scan_interval_sec", 60)),
            minimum=1,
            maximum=86_400,
        )

    if _control_config_has(payload, "position_revalidation_max_per_cycle"):
        settings.position_revalidation_max_per_cycle = _normalize_int(
            _control_config_value(payload, "position_revalidation_max_per_cycle"),
            default=int(getattr(settings, "position_revalidation_max_per_cycle", 5)),
            minimum=1,
            maximum=100,
        )

    if _control_config_has(payload, "position_revalidation_min_recheck_sec"):
        settings.position_revalidation_min_recheck_sec = _normalize_int(
            _control_config_value(payload, "position_revalidation_min_recheck_sec"),
            default=int(
                getattr(
                    settings,
                    "position_revalidation_min_recheck_sec",
                    getattr(settings, "position_revalidation_enrichment_cooldown_sec", 900),
                )
            ),
            minimum=0,
            maximum=86_400,
        )

    if _control_config_has(payload, "position_revalidation_enrichment_cooldown_sec"):
        settings.position_revalidation_enrichment_cooldown_sec = _normalize_int(
            _control_config_value(payload, "position_revalidation_enrichment_cooldown_sec"),
            default=int(getattr(settings, "position_revalidation_enrichment_cooldown_sec", 900)),
            minimum=0,
            maximum=86_400,
        )
        settings.position_revalidation_min_recheck_sec = int(settings.position_revalidation_enrichment_cooldown_sec)

    if _control_config_has(payload, "position_revalidation_require_tracked_entry"):
        settings.position_revalidation_require_tracked_entry = _coerce_bool(
            _control_config_value(payload, "position_revalidation_require_tracked_entry"),
            default=bool(getattr(settings, "position_revalidation_require_tracked_entry", True)),
        )

    if _control_config_has(payload, "position_revalidation_require_complete_entry_snapshot"):
        settings.position_revalidation_require_complete_entry_snapshot = _coerce_bool(
            _control_config_value(payload, "position_revalidation_require_complete_entry_snapshot"),
            default=bool(getattr(settings, "position_revalidation_require_complete_entry_snapshot", True)),
        )

    if _control_config_has(payload, "position_revalidation_min_pnl_usdc"):
        settings.position_revalidation_min_pnl_usdc = _normalize_float(
            _control_config_value(payload, "position_revalidation_min_pnl_usdc"),
            default=float(getattr(settings, "position_revalidation_min_pnl_usdc", 0.05)),
            minimum=0.0,
            maximum=1_000_000.0,
        )

    if _control_config_has(payload, "position_revalidation_min_pnl_pct"):
        settings.position_revalidation_min_pnl_pct = _normalize_float(
            _control_config_value(payload, "position_revalidation_min_pnl_pct"),
            default=float(getattr(settings, "position_revalidation_min_pnl_pct", 0.25)),
            minimum=0.0,
            maximum=10_000.0,
        )

    if _control_config_has(payload, "position_revalidation_slippage_reserve_pct"):
        settings.position_revalidation_slippage_reserve_pct = _normalize_float(
            _control_config_value(payload, "position_revalidation_slippage_reserve_pct"),
            default=float(getattr(settings, "position_revalidation_slippage_reserve_pct", 2.0)),
            minimum=0.0,
            maximum=100.0,
        )

    if _control_config_has(payload, "position_revalidation_allow_stale_quote_close"):
        settings.position_revalidation_allow_stale_quote_close = _coerce_bool(
            _control_config_value(payload, "position_revalidation_allow_stale_quote_close"),
            default=bool(getattr(settings, "position_revalidation_allow_stale_quote_close", False)),
        )

    if _control_config_has(payload, "position_revalidation_min_remaining_edge_pp"):
        settings.position_revalidation_min_remaining_edge_pp = _normalize_float(
            _control_config_value(payload, "position_revalidation_min_remaining_edge_pp"),
            default=float(getattr(settings, "position_revalidation_min_remaining_edge_pp", 0.01)),
            minimum=-1.0,
            maximum=1.0,
        )

    if _control_config_has(payload, "position_revalidation_reversal_buffer_pp"):
        settings.position_revalidation_reversal_buffer_pp = _normalize_float(
            _control_config_value(payload, "position_revalidation_reversal_buffer_pp"),
            default=float(getattr(settings, "position_revalidation_reversal_buffer_pp", 0.01)),
            minimum=0.0,
            maximum=1.0,
        )

    if _control_config_has(payload, "position_revalidation_adverse_move_pp"):
        settings.position_revalidation_adverse_move_pp = _normalize_float(
            _control_config_value(payload, "position_revalidation_adverse_move_pp"),
            default=float(getattr(settings, "position_revalidation_adverse_move_pp", 0.05)),
            minimum=0.0,
            maximum=1.0,
        )

    if _control_config_has(payload, "position_revalidation_min_remaining_ev"):
        settings.position_revalidation_min_remaining_ev = _normalize_float(
            _control_config_value(payload, "position_revalidation_min_remaining_ev"),
            default=float(getattr(settings, "position_revalidation_min_remaining_ev", 0.0)),
            minimum=-1.0,
            maximum=1.0,
        )

    if _control_config_has(payload, "position_revalidation_close_reason"):
        close_reason = str(
            _control_config_value(
                payload,
                "position_revalidation_close_reason",
                getattr(settings, "position_revalidation_close_reason", "thesis_revalidation_failed_profit_exit"),
            )
        ).strip()
        if close_reason:
            settings.position_revalidation_close_reason = close_reason

    if _control_config_has(payload, "position_revalidation_shadow_only"):
        settings.position_revalidation_shadow_only = _coerce_bool(
            _control_config_value(payload, "position_revalidation_shadow_only"),
            default=bool(getattr(settings, "position_revalidation_shadow_only", False)),
        )


def _resolve_web_client_headless() -> bool:
    # Browser mode defaults to headed Chrome so EC2/container runs through the
    # Xvfb virtual display path unless explicitly overridden.
    return _str_flag("WEB_CLIENT_HEADLESS", False)


def _resolve_profile_dir(provider: str) -> Path | None:
    env_name = "GROK_PROFILE_DIR" if provider == "grok" else "GEMINI_PROFILE_DIR"
    raw = str(os.getenv(env_name, "")).strip()
    if raw:
        return Path(raw)
    return _DEFAULT_PROFILE_DIRS[provider]


def _resolve_cookie_path(provider: str) -> Path:
    env_name = "GROK_COOKIE_PATH" if provider == "grok" else "GEMINI_COOKIE_PATH"
    raw = str(os.getenv(env_name, "")).strip()
    if raw:
        return Path(raw)
    return _DEFAULT_COOKIE_PATHS[provider]


def _resolve_scan_interval() -> float:
    from src.config import settings
    if _use_headless_grok() or _use_headless_gemini():
        return max(_float_env("HEADLESS_SCAN_INTERVAL_SEC", 600.0), 300.0)
    return float(settings.scan_interval_sec)


def _telegram_command_listener_enabled() -> bool:
    explicit = str(os.getenv("TELEGRAM_COMMAND_LISTENER_ENABLED", "")).strip()
    if explicit:
        return _str_flag("TELEGRAM_COMMAND_LISTENER_ENABLED", True)
    router_enabled = str(os.getenv("TELEGRAM_COMMAND_ROUTER_ENABLED", "")).strip()
    if router_enabled:
        # When command router is enabled (sidecar mode), this runtime should not poll getUpdates.
        return not _str_flag("TELEGRAM_COMMAND_ROUTER_ENABLED", False)
    return True


def _resolve_grok_extract_timeout_sec() -> float | None:
    raw = str(os.getenv("GROK_EXTRACT_TIMEOUT_SEC", "")).strip()
    if raw:
        try:
            value = float(raw)
        except ValueError:
            value = 0.0
        return value if value > 0 else None
    if _use_headless_grok():
        # Browser-backed Grok extraction performs a search-grounded request and
        # then a JSON extraction request; the API default timeout is too tight.
        return max(_float_env("WEB_CLIENT_TIMEOUT_SEC", 90.0) * 2.0 + 30.0, 180.0)
    return 45.0


def _resolve_gemini_search_timeout_sec() -> float | None:
    raw = str(os.getenv("GEMINI_SEARCH_TIMEOUT_SEC", "")).strip()
    if raw:
        try:
            value = float(raw)
        except ValueError:
            value = 0.0
        return value if value > 0 else None
    if _use_headless_gemini():
        # Browser-backed Gemini has separate navigation, composer, response, and
        # cleanup stages. Keep the outer DataGatherer budget larger than the
        # web-client response timeout so the client can emit stage-specific
        # failures instead of being cancelled at exactly 150s.
        return max(_float_env("WEB_CLIENT_TIMEOUT_SEC", 90.0) + 120.0, 210.0)
    return None


def _validate_env() -> None:
    # 1. Polymarket keys are always required
    missing_poly = [key for key in _POLYMARKET_REQUIRED_KEYS if not str(os.getenv(key, "")).strip()]
    if missing_poly:
        raise RuntimeError(f"Missing required Polymarket env keys: {', '.join(missing_poly)}")

    from src.config import settings

    if bool(settings.paper_mode):
        raise RuntimeError(
            "PAPER_MODE must be false for live headless trading. "
            "When PAPER_MODE=true the runtime stays up but skips every scan cycle."
        )

    # 2. Grok mode validation
    use_grok_web = _use_headless_grok()
    grok_fallback = _grok_api_fallback_enabled()
    grok_api_key = str(os.getenv("GROK_API_KEY", "")).strip()

    if not use_grok_web:
        # API-only mode
        if not grok_api_key:
            raise RuntimeError("GROK_API_KEY is required for API-only mode (USE_HEADLESS_GROK=false)")
    else:
        # Browser mode
        if grok_fallback:
            raise RuntimeError(
                "GROK_API_FALLBACK_ENABLED is disabled for live headless web-client mode. "
                "Refresh Grok login through EC2 noVNC, or set USE_HEADLESS_GROK=false and redeploy intentionally."
            )

    # 3. DeepSeek primary + Gemini fallback validation
    use_gemini_web = _use_headless_gemini()
    gemini_fallback = _gemini_api_fallback_enabled()
    deepseek_key_string = _resolve_deepseek_key_string()
    gemini_key_string = _resolve_gemini_key_string()

    if not use_gemini_web:
        # API-only mode: DeepSeek is primary, Gemini remains optional fallback.
        if not deepseek_key_string:
            raise RuntimeError(
                "DeepSeek key is required for API-only mode (USE_HEADLESS_GEMINI=false). "
                "Set DEEPSEEK_API_KEYS or DEEPSEEK_API_KEY. "
                "Gemini can remain configured as fallback via GEMINI_API_KEYS, "
                "GEMINI_TEXT_API_KEYS, or GEMINI_TEXT_API_KEY"
            )
    else:
        # Browser mode
        if gemini_fallback:
            raise RuntimeError(
                "GEMINI_API_FALLBACK_ENABLED is disabled for live headless web-client mode. "
                "Refresh Gemini login through EC2 noVNC, or set USE_HEADLESS_GEMINI=false and redeploy intentionally."
            )


def _resolve_telegram_chat_id() -> int | None:
    raw = str(os.getenv("TELEGRAM_CHAT_ID") or "").strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        return None
