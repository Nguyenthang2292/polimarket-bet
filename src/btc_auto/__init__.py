from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal, cast

IndicatorKey = Literal["rsi", "ema_cross", "macd", "volume", "bollinger"]
INDICATOR_KEYS: tuple[IndicatorKey, ...] = ("rsi", "ema_cross", "macd", "volume", "bollinger")

PRESET_WEIGHTS: dict[str, dict[IndicatorKey, float]] = {
    "momentum": {
        "rsi": 30.0,
        "ema_cross": 25.0,
        "macd": 20.0,
        "volume": 25.0,
        "bollinger": 0.0,
    },
    "trend": {
        "rsi": 15.0,
        "ema_cross": 35.0,
        "macd": 30.0,
        "volume": 5.0,
        "bollinger": 15.0,
    },
    "volatility": {
        "rsi": 20.0,
        "ema_cross": 10.0,
        "macd": 15.0,
        "volume": 20.0,
        "bollinger": 35.0,
    },
}


def _coerce_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def _coerce_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return int(default)


def _coerce_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off"}:
            return False
    return bool(default)


def _as_mapping(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    mapping = cast(dict[Any, Any], value)
    return {str(key): inner for key, inner in mapping.items()}


def _normalize_weights(raw: dict[str, Any] | None, profile: str) -> dict[IndicatorKey, float]:
    base = PRESET_WEIGHTS.get(profile, PRESET_WEIGHTS["momentum"])
    merged: dict[IndicatorKey, float] = dict(base)
    if raw:
        for key in INDICATOR_KEYS:
            if key in raw:
                merged[key] = max(0.0, _coerce_float(raw[key], merged[key]))

    total = sum(merged.values())
    if total <= 0:
        merged = dict(PRESET_WEIGHTS["momentum"])
        total = sum(merged.values())
    normalized: dict[IndicatorKey, float] = {}
    for key in INDICATOR_KEYS:
        normalized[key] = merged[key] / total
    return normalized


@dataclass(slots=True)
class BTCSignalConfig:
    ccxt_exchange: str = "binance"
    symbol: str = "BTC/USDT"
    timeframe: str = "1m"
    candles_lookback: int = 50
    poll_interval_sec: int = 30
    score_threshold: int = 65
    preset_profile: str = "momentum"
    weights: dict[IndicatorKey, float] = field(
        default_factory=lambda: _normalize_weights(None, "momentum")
    )


@dataclass(slots=True)
class BTCEntryConfig:
    poly_ratio_min: float = 52.0
    poly_ratio_max: float = 75.0
    execution_mode: Literal["limit_gtc", "market_like_fok"] = "market_like_fok"
    market_like_best_ask_buffer_ticks: int = 4
    market_like_fok_retry_attempts: int = 5
    market_like_fok_retry_delay_ms: int = 500


@dataclass(slots=True)
class BTCMarketSelectionConfig:
    close_window_min_sec: int = 90
    close_window_max_sec: int = 1020
    min_liquidity: float = 50.0


@dataclass(slots=True)
class BTCSizingConfig:
    mode: Literal["fixed", "kelly"] = "fixed"
    fixed_amount_usdc: float = 10.0
    kelly_fraction: float = 0.5
    max_single_bet_usdc: float = 100.0


@dataclass(slots=True)
class BTCSessionConfig:
    tp_pct: float = 10.0
    sl_pct: float = 15.0


@dataclass(slots=True)
class BTCUnresolvedConfig:
    unlock_enabled: bool = True
    grace_sec: int = 60
    max_queue: int = 100


@dataclass(slots=True)
class EnsembleWeights:
    xgboost: float = 0.50
    lstm: float = 0.35
    bayesian: float = 0.15

    def normalized(self) -> "EnsembleWeights":
        total = float(self.xgboost + self.lstm + self.bayesian)
        if total <= 0.0:
            return EnsembleWeights()
        return EnsembleWeights(
            xgboost=float(self.xgboost) / total,
            lstm=float(self.lstm) / total,
            bayesian=float(self.bayesian) / total,
        )


@dataclass(slots=True)
class MLBacktesterConfig:
    months_history: int = 6
    symbol: str = "BTC/USDT"
    timeframe: str = "1m"


@dataclass(slots=True)
class MLAutoPipelineConfig:
    enabled: bool = False
    interval_hours: int = 1


@dataclass(slots=True)
class MLConfig:
    enabled: bool = False
    probability_threshold: float = 0.60
    sequence_length: int = 20
    online_update_batch_size: int = 10
    ensemble_weights: EnsembleWeights = field(default_factory=EnsembleWeights)
    model_dir: str = "models/btc_ml"
    backtester: MLBacktesterConfig = field(default_factory=MLBacktesterConfig)
    auto_pipeline: MLAutoPipelineConfig = field(default_factory=MLAutoPipelineConfig)


@dataclass(slots=True)
class BTCVisionFilterConfig:
    enabled: bool = True
    confidence_threshold: float = 0.70
    timeout_ms: int = 8_000
    timeframe: str = "1m"
    lookback_candles: int = 60
    image_dir: str = "runtime/btc_auto/vision"
    keep_latest_only: bool = True


@dataclass(slots=True)
class BTCAutoConfig:
    enabled: bool = False
    signal: BTCSignalConfig = field(default_factory=BTCSignalConfig)
    entry: BTCEntryConfig = field(default_factory=BTCEntryConfig)
    market_selection: BTCMarketSelectionConfig = field(default_factory=BTCMarketSelectionConfig)
    sizing: BTCSizingConfig = field(default_factory=BTCSizingConfig)
    session: BTCSessionConfig = field(default_factory=BTCSessionConfig)
    unresolved: BTCUnresolvedConfig = field(default_factory=BTCUnresolvedConfig)
    ml: MLConfig = field(default_factory=MLConfig)
    vision_filter: BTCVisionFilterConfig = field(default_factory=BTCVisionFilterConfig)

    @classmethod
    def from_mapping(cls, raw: dict[str, Any] | None) -> "BTCAutoConfig":
        payload = raw or {}
        signal_raw = _as_mapping(payload.get("signal"))
        entry_raw = _as_mapping(payload.get("entry"))
        market_selection_raw = _as_mapping(payload.get("market_selection"))
        sizing_raw = _as_mapping(payload.get("sizing"))
        session_raw = _as_mapping(payload.get("session"))
        unresolved_raw = _as_mapping(payload.get("unresolved"))
        ml_raw = _as_mapping(payload.get("ml"))
        vision_filter_raw = _as_mapping(payload.get("vision_filter"))

        profile = str(signal_raw.get("preset_profile", "momentum")).strip().lower() or "momentum"
        if profile not in PRESET_WEIGHTS and profile != "custom":
            profile = "momentum"
        if profile == "custom":
            profile_for_default = "momentum"
        else:
            profile_for_default = profile

        score_threshold = _coerce_int(signal_raw.get("score_threshold"), 65)
        score_threshold = min(max(score_threshold, 1), 99)

        signal = BTCSignalConfig(
            ccxt_exchange=str(signal_raw.get("ccxt_exchange", "binance")),
            symbol=str(signal_raw.get("symbol", "BTC/USDT")),
            timeframe=str(signal_raw.get("timeframe", "1m")),
            candles_lookback=max(20, _coerce_int(signal_raw.get("candles_lookback"), 50)),
            poll_interval_sec=max(5, _coerce_int(signal_raw.get("poll_interval_sec"), 30)),
            score_threshold=score_threshold,
            preset_profile=profile,
            weights=_normalize_weights(
                signal_raw.get("weights") if isinstance(signal_raw.get("weights"), dict) else None,
                profile_for_default,
            ),
        )
        entry = BTCEntryConfig(
            poly_ratio_min=max(0.0, min(100.0, _coerce_float(entry_raw.get("poly_ratio_min"), 52.0))),
            poly_ratio_max=max(0.0, min(100.0, _coerce_float(entry_raw.get("poly_ratio_max"), 75.0))),
            execution_mode=(
                "limit_gtc"
                if str(entry_raw.get("execution_mode", "market_like_fok")).strip().lower() == "limit_gtc"
                else "market_like_fok"
            ),
            market_like_best_ask_buffer_ticks=max(
                0,
                _coerce_int(entry_raw.get("market_like_best_ask_buffer_ticks"), 4),
            ),
            market_like_fok_retry_attempts=max(
                1,
                _coerce_int(entry_raw.get("market_like_fok_retry_attempts"), 5),
            ),
            market_like_fok_retry_delay_ms=max(
                0,
                _coerce_int(entry_raw.get("market_like_fok_retry_delay_ms"), 500),
            ),
        )
        if entry.poly_ratio_min > entry.poly_ratio_max:
            entry.poly_ratio_min, entry.poly_ratio_max = entry.poly_ratio_max, entry.poly_ratio_min

        market_selection = BTCMarketSelectionConfig(
            close_window_min_sec=max(30, _coerce_int(market_selection_raw.get("close_window_min_sec"), 90)),
            close_window_max_sec=max(60, _coerce_int(market_selection_raw.get("close_window_max_sec"), 1020)),
            min_liquidity=max(0.0, _coerce_float(market_selection_raw.get("min_liquidity"), 50.0)),
        )
        if market_selection.close_window_max_sec < market_selection.close_window_min_sec:
            market_selection.close_window_max_sec = market_selection.close_window_min_sec

        sizing_mode_raw = str(sizing_raw.get("mode", "fixed")).strip().lower()
        sizing_mode: Literal["fixed", "kelly"] = "kelly" if sizing_mode_raw == "kelly" else "fixed"
        sizing = BTCSizingConfig(
            mode=sizing_mode,
            fixed_amount_usdc=max(1.0, _coerce_float(sizing_raw.get("fixed_amount_usdc"), 10.0)),
            kelly_fraction=max(0.0, min(1.0, _coerce_float(sizing_raw.get("kelly_fraction"), 0.5))),
            max_single_bet_usdc=max(1.0, _coerce_float(sizing_raw.get("max_single_bet_usdc"), 100.0)),
        )
        session = BTCSessionConfig(
            tp_pct=max(0.1, _coerce_float(session_raw.get("tp_pct"), 10.0)),
            sl_pct=max(0.1, _coerce_float(session_raw.get("sl_pct"), 15.0)),
        )
        unresolved = BTCUnresolvedConfig(
            unlock_enabled=_coerce_bool(
                unresolved_raw.get("unlock_enabled", payload.get("btc_auto_unresolved_unlock_enabled", True)),
                True,
            ),
            grace_sec=max(
                0,
                _coerce_int(
                    unresolved_raw.get("grace_sec", payload.get("btc_auto_unresolved_grace_sec", 60)),
                    60,
                ),
            ),
            max_queue=max(
                1,
                _coerce_int(
                    unresolved_raw.get("max_queue", payload.get("btc_auto_unresolved_max_queue", 100)),
                    100,
                ),
            ),
        )

        backtester_raw = _as_mapping(ml_raw.get("backtester"))
        auto_pipeline_raw = _as_mapping(ml_raw.get("auto_pipeline"))
        ensemble_raw = _as_mapping(ml_raw.get("ensemble_weights"))
        ensemble_weights = EnsembleWeights(
            xgboost=max(0.0, _coerce_float(ensemble_raw.get("xgboost"), 0.50)),
            lstm=max(0.0, _coerce_float(ensemble_raw.get("lstm"), 0.35)),
            bayesian=max(0.0, _coerce_float(ensemble_raw.get("bayesian"), 0.15)),
        ).normalized()
        ml = MLConfig(
            enabled=bool(ml_raw.get("enabled", False)),
            probability_threshold=max(
                0.0,
                min(1.0, _coerce_float(ml_raw.get("probability_threshold"), 0.60)),
            ),
            sequence_length=max(5, _coerce_int(ml_raw.get("sequence_length"), 20)),
            online_update_batch_size=max(
                1,
                _coerce_int(ml_raw.get("online_update_batch_size"), 10),
            ),
            ensemble_weights=ensemble_weights,
            model_dir=str(ml_raw.get("model_dir", "models/btc_ml")).strip() or "models/btc_ml",
            backtester=MLBacktesterConfig(
                months_history=max(1, _coerce_int(backtester_raw.get("months_history"), 6)),
                symbol=str(backtester_raw.get("symbol", "BTC/USDT")),
                timeframe=str(backtester_raw.get("timeframe", "1m")),
            ),
            auto_pipeline=MLAutoPipelineConfig(
                enabled=_coerce_bool(auto_pipeline_raw.get("enabled", False), False),
                interval_hours=min(
                    max(1, _coerce_int(auto_pipeline_raw.get("interval_hours"), 1)),
                    24,
                ),
            ),
        )
        vision_filter = BTCVisionFilterConfig(
            enabled=_coerce_bool(vision_filter_raw.get("enabled", True), True),
            confidence_threshold=max(
                0.0,
                min(1.0, _coerce_float(vision_filter_raw.get("confidence_threshold"), 0.70)),
            ),
            timeout_ms=max(1_000, _coerce_int(vision_filter_raw.get("timeout_ms"), 8_000)),
            timeframe=str(vision_filter_raw.get("timeframe", "1m")).strip() or "1m",
            lookback_candles=max(20, _coerce_int(vision_filter_raw.get("lookback_candles"), 60)),
            image_dir=str(vision_filter_raw.get("image_dir", "runtime/btc_auto/vision")).strip()
            or "runtime/btc_auto/vision",
            keep_latest_only=_coerce_bool(vision_filter_raw.get("keep_latest_only", True), True),
        )
        return cls(
            enabled=bool(payload.get("enabled", False)),
            signal=signal,
            entry=entry,
            market_selection=market_selection,
            sizing=sizing,
            session=session,
            unresolved=unresolved,
            ml=ml,
            vision_filter=vision_filter,
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "signal": {
                "ccxt_exchange": self.signal.ccxt_exchange,
                "symbol": self.signal.symbol,
                "timeframe": self.signal.timeframe,
                "candles_lookback": self.signal.candles_lookback,
                "poll_interval_sec": self.signal.poll_interval_sec,
                "score_threshold": self.signal.score_threshold,
                "preset_profile": self.signal.preset_profile,
                "weights": {
                    key: round(value * 100.0, 4) for key, value in self.signal.weights.items()
                },
            },
            "entry": {
                "poly_ratio_min": self.entry.poly_ratio_min,
                "poly_ratio_max": self.entry.poly_ratio_max,
                "execution_mode": self.entry.execution_mode,
                "market_like_best_ask_buffer_ticks": self.entry.market_like_best_ask_buffer_ticks,
                "market_like_fok_retry_attempts": self.entry.market_like_fok_retry_attempts,
                "market_like_fok_retry_delay_ms": self.entry.market_like_fok_retry_delay_ms,
            },
            "market_selection": {
                "close_window_min_sec": self.market_selection.close_window_min_sec,
                "close_window_max_sec": self.market_selection.close_window_max_sec,
                "min_liquidity": self.market_selection.min_liquidity,
            },
            "sizing": {
                "mode": self.sizing.mode,
                "fixed_amount_usdc": self.sizing.fixed_amount_usdc,
                "kelly_fraction": self.sizing.kelly_fraction,
                "max_single_bet_usdc": self.sizing.max_single_bet_usdc,
            },
            "session": {
                "tp_pct": self.session.tp_pct,
                "sl_pct": self.session.sl_pct,
            },
            "unresolved": {
                "unlock_enabled": self.unresolved.unlock_enabled,
                "grace_sec": self.unresolved.grace_sec,
                "max_queue": self.unresolved.max_queue,
            },
            "btc_auto_unresolved_unlock_enabled": self.unresolved.unlock_enabled,
            "btc_auto_unresolved_grace_sec": self.unresolved.grace_sec,
            "btc_auto_unresolved_max_queue": self.unresolved.max_queue,
            "ml": {
                "enabled": self.ml.enabled,
                "probability_threshold": self.ml.probability_threshold,
                "sequence_length": self.ml.sequence_length,
                "online_update_batch_size": self.ml.online_update_batch_size,
                "ensemble_weights": {
                    "xgboost": self.ml.ensemble_weights.xgboost,
                    "lstm": self.ml.ensemble_weights.lstm,
                    "bayesian": self.ml.ensemble_weights.bayesian,
                },
                "model_dir": self.ml.model_dir,
                "backtester": {
                    "months_history": self.ml.backtester.months_history,
                    "symbol": self.ml.backtester.symbol,
                    "timeframe": self.ml.backtester.timeframe,
                },
                "auto_pipeline": {
                    "enabled": self.ml.auto_pipeline.enabled,
                    "interval_hours": self.ml.auto_pipeline.interval_hours,
                },
            },
            "vision_filter": {
                "enabled": self.vision_filter.enabled,
                "confidence_threshold": self.vision_filter.confidence_threshold,
                "timeout_ms": self.vision_filter.timeout_ms,
                "timeframe": self.vision_filter.timeframe,
                "lookback_candles": self.vision_filter.lookback_candles,
                "image_dir": self.vision_filter.image_dir,
                "keep_latest_only": self.vision_filter.keep_latest_only,
            },
        }


@dataclass(slots=True)
class SignalResult:
    direction: Literal["UP", "DOWN", "NEUTRAL"]
    score: int
    breakdown: dict[str, float]
    timestamp: datetime
