from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol, cast

import yaml

from src.btc_auto import BTCAutoConfig
from src.btc_auto.executor import Position
from src.gui.panels.btc_auto_parts.btc_auto_constants import DIM_TEXT_COLOR, ERROR_TEXT_COLOR, SUCCESS_TEXT_COLOR


class DPGLike(Protocol):
    def get_value(self, item: str, **kwargs: Any) -> Any:
        ...


def _string_keyed_dict(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    typed_value = cast(dict[object, Any], value)
    return {str(key): item for key, item in typed_value.items()}


def load_config(control_config_path: Path) -> BTCAutoConfig:
    if not control_config_path.exists():
        return BTCAutoConfig()
    try:
        loaded = yaml.safe_load(control_config_path.read_text(encoding="utf-8"))
    except Exception:
        return BTCAutoConfig()
    payload = _string_keyed_dict(loaded)
    btc_raw_obj = payload.get("btc_auto")
    if not isinstance(btc_raw_obj, dict):
        return BTCAutoConfig()
    btc_raw = _string_keyed_dict(btc_raw_obj)
    return BTCAutoConfig.from_mapping(btc_raw)


def save_config(control_config_path: Path, config: BTCAutoConfig) -> None:
    payload: dict[str, Any] = {}
    if control_config_path.exists():
        try:
            loaded = yaml.safe_load(control_config_path.read_text(encoding="utf-8"))
            payload = _string_keyed_dict(loaded)
        except Exception:
            payload = {}
    payload["btc_auto"] = config.as_dict()
    control_config_path.write_text(
        yaml.safe_dump(payload, default_flow_style=False, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )


def read_weight_values(dpg: DPGLike) -> dict[str, float]:
    return {
        "rsi": float(dpg.get_value("btc_auto_weight_rsi") or 0.0),
        "ema_cross": float(dpg.get_value("btc_auto_weight_ema_cross") or 0.0),
        "macd": float(dpg.get_value("btc_auto_weight_macd") or 0.0),
        "volume": float(dpg.get_value("btc_auto_weight_volume") or 0.0),
        "bollinger": float(dpg.get_value("btc_auto_weight_bollinger") or 0.0),
    }


def collect_config_from_ui(dpg: DPGLike, current_config: BTCAutoConfig) -> BTCAutoConfig:
    weights = read_weight_values(dpg)
    profile = str(dpg.get_value("btc_auto_profile") or "momentum").strip().lower()
    fallback_symbol = str(dpg.get_value("btc_auto_fallback_symbol") or current_config.signal.symbol).strip().upper()
    if not fallback_symbol:
        fallback_symbol = str(current_config.signal.symbol)

    try:
        auto_interval_hours_raw = float(dpg.get_value("btc_auto_ml_auto_interval_hours") or 1.0)
    except (TypeError, ValueError):
        auto_interval_hours_raw = 1.0
    auto_interval_hours = max(0.25, min(auto_interval_hours_raw, 24.0))
    raw_vision_threshold = dpg.get_value("btc_auto_vision_threshold")
    if raw_vision_threshold in (None, ""):
        vision_threshold_pct = float(current_config.vision_filter.confidence_threshold) * 100.0
    else:
        vision_threshold_pct = float(raw_vision_threshold)

    raw_vision_timeout = dpg.get_value("btc_auto_vision_timeout_ms")
    if raw_vision_timeout in (None, ""):
        vision_timeout_ms_raw = int(current_config.vision_filter.timeout_ms)
    else:
        vision_timeout_ms_raw = int(raw_vision_timeout)
    vision_timeout_ms = max(1_000, min(vision_timeout_ms_raw, 60_000))

    raw: dict[str, Any] = {
        "enabled": True,
        "signal": {
            "ccxt_exchange": current_config.signal.ccxt_exchange,
            "symbol": fallback_symbol,
            "timeframe": current_config.signal.timeframe,
            "candles_lookback": current_config.signal.candles_lookback,
            "poll_interval_sec": current_config.signal.poll_interval_sec,
            "score_threshold": int(dpg.get_value("btc_auto_score_threshold") or 55),
            "preset_profile": profile,
            "weights": weights,
        },
        "entry": {
            "poly_ratio_min": float(dpg.get_value("btc_auto_ratio_min") or 48.0),
            "poly_ratio_max": float(dpg.get_value("btc_auto_ratio_max") or 85.0),
        },
        "sizing": {
            "mode": str(dpg.get_value("btc_auto_sizing_mode") or "fixed").strip().lower(),
            "fixed_amount_usdc": float(dpg.get_value("btc_auto_fixed_amount") or 1.0),
            "kelly_fraction": float(dpg.get_value("btc_auto_kelly_fraction") or 0.5),
            "max_single_bet_usdc": float(current_config.sizing.max_single_bet_usdc),
        },
        "session": {
            "tp_pct": float(dpg.get_value("btc_auto_tp_pct") or 30.0),
            "sl_pct": float(dpg.get_value("btc_auto_sl_pct") or 50.0),
        },
        "unresolved": {
            "unlock_enabled": bool(current_config.unresolved.unlock_enabled),
            "grace_sec": int(current_config.unresolved.grace_sec),
            "max_queue": int(current_config.unresolved.max_queue),
        },
        "ml": {
            "enabled": str(dpg.get_value("btc_auto_ml_enabled") or "off").strip().lower() == "on",
            "probability_threshold": float(dpg.get_value("btc_auto_ml_threshold") or 45.0) / 100.0,
            "sequence_length": int(dpg.get_value("btc_auto_ml_seq_len") or 20),
            "online_update_batch_size": int(dpg.get_value("btc_auto_ml_update_batch") or 10),
            "ensemble_weights": {
                "xgboost": float(dpg.get_value("btc_auto_ml_w_xgb") or 50.0) / 100.0,
                "lstm": float(dpg.get_value("btc_auto_ml_w_lstm") or 35.0) / 100.0,
                "bayesian": float(dpg.get_value("btc_auto_ml_w_bayes") or 15.0) / 100.0,
            },
            "model_dir": current_config.ml.model_dir,
            "backtester": {
                "months_history": int(dpg.get_value("btc_auto_ml_months") or 6),
                "symbol": current_config.ml.backtester.symbol,
                "timeframe": current_config.ml.backtester.timeframe,
            },
            "auto_pipeline": {
                "enabled": bool(dpg.get_value("btc_auto_ml_auto_enabled") or False),
                "interval_hours": auto_interval_hours,
            },
        },
        "vision_filter": {
            "enabled": str(dpg.get_value("btc_auto_vision_enabled") or "off").strip().lower() == "on",
            "confidence_threshold": float(vision_threshold_pct) / 100.0,
            "timeout_ms": int(vision_timeout_ms),
            "timeframe": str(current_config.vision_filter.timeframe),
            "lookback_candles": int(current_config.vision_filter.lookback_candles),
            "image_dir": str(current_config.vision_filter.image_dir),
            "keep_latest_only": bool(current_config.vision_filter.keep_latest_only),
        },
    }
    return BTCAutoConfig.from_mapping(raw)


def position_to_dict(position: Position, *, symbol: str | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "market_id": position.market_id,
        "outcome": position.outcome,
        "amount_usdc": position.amount_usdc,
        "entry_price": position.entry_price,
        "closes_at": position.closes_at.isoformat(),
        "order_id": position.order_id,
        "status": position.status,
    }
    if symbol:
        payload["symbol"] = str(symbol)
    return payload


def parse_iso(value: Any) -> datetime | None:
    if value is None:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def position_from_state(payload: dict[str, Any]) -> Position:
    closes_at = parse_iso(payload.get("closes_at")) or datetime.now(timezone.utc)
    return Position(
        market_id=str(payload.get("market_id") or ""),
        outcome=str(payload.get("outcome") or "YES").upper(),  # type: ignore[arg-type]
        amount_usdc=float(payload.get("amount_usdc") or 0.0),
        entry_price=float(payload.get("entry_price") or 0.0),
        closes_at=closes_at,
        order_id=str(payload.get("order_id") or ""),
        status=str(payload.get("status") or "MATCHED").upper(),  # type: ignore[arg-type]
    )


def short_breakdown(breakdown: dict[str, Any]) -> str:
    keys = ("rsi", "ema_cross", "macd", "volume", "bollinger")
    chunks: list[str] = []
    for key in keys:
        if key in breakdown:
            try:
                chunks.append(f"{key}:{float(breakdown[key]):+.3f}")
            except (TypeError, ValueError):
                continue
    return " ".join(chunks) if chunks else "-"


def profit_loss_color(value: float) -> tuple[int, int, int]:
    if value > 0:
        return SUCCESS_TEXT_COLOR
    if value < 0:
        return ERROR_TEXT_COLOR
    return DIM_TEXT_COLOR


def direction_color(value: Any) -> tuple[int, int, int]:
    text = str(value or "").upper()
    if text in {"UP", "YES", "BUY"}:
        return SUCCESS_TEXT_COLOR
    if text in {"DOWN", "NO", "SELL"}:
        return ERROR_TEXT_COLOR
    return DIM_TEXT_COLOR
