from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

LOG_LIMIT = 80
RUNTIME_EVENT = "BTC_AUTO_RUNTIME"
ML_BACKTEST_EVENT = "BTC_ML_BACKTEST_PROGRESS"
ML_TRAIN_COMPLETE_EVENT = "BTC_ML_TRAIN_COMPLETE"
ML_PREDICT_EVENT = "BTC_ML_PREDICT"
ML_UPDATED_EVENT = "BTC_ML_UPDATED"
ML_AUTO_STATE_EVENT = "BTC_ML_AUTO_STATE"
ML_AUTO_PROGRESS_EVENT = "BTC_ML_AUTO_PROGRESS"
ML_AUTO_FAILED_EVENT = "BTC_ML_AUTO_FAILED"
ML_AUTO_SUCCEEDED_EVENT = "BTC_ML_AUTO_SUCCEEDED"
PROFILE_ITEMS = ["momentum", "trend", "volatility", "custom"]

MATRIX_TEXT_COLOR = (0, 255, 65)
WARNING_TEXT_COLOR = (255, 214, 10)
ERROR_TEXT_COLOR = (247, 37, 133)
INFO_TEXT_COLOR = (100, 210, 255)
SUCCESS_TEXT_COLOR = (123, 237, 159)
DIM_TEXT_COLOR = (160, 160, 160)
BTCA_TP_LOG_LIMIT = 400
BTCA_TP_TABLE_COLUMNS = 13
BTCA_TP_LOG_COLORS: dict[str, tuple[int, int, int]] = {
    "debug": (150, 150, 150),
    "info": (0, 255, 65),
    "warning": (255, 214, 10),
    "error": (247, 37, 133),
}
BTCA_TP_INTERACTIVE_TAGS = [
    "btca_tp_enabled",
    "btca_tp_target_pct",
    "btca_tp_slippage_pct",
    "btca_tp_interval_sec",
    "btca_tp_retry_max",
    "btca_tp_retry_backoff",
    "btca_tp_start_btn",
    "btca_tp_stop_btn",
    "btca_tp_apply_btn",
]

RGBA = tuple[int, int, int, int]


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def try_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def safe_int(value: Any, default: int = 0) -> int:
    parsed = try_int(value)
    return default if parsed is None else parsed


def ml_error_label(error: Any, max_len: int = 42) -> str:
    text = str(error or "").strip()
    if not text:
        return "ERROR"
    text = " ".join(text.split())
    if len(text) > max_len:
        text = f"{text[:max_len - 3]}..."
    return f"ERROR: {text}"
