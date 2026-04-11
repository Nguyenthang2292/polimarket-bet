from __future__ import annotations

import asyncio
import inspect
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Literal, cast

from src.btc_auto import BTCAutoConfig, IndicatorKey, SignalResult

_FeatureBuilder: type[Any] | None
_INDICATOR_KEYS: tuple[IndicatorKey, ...] = (
    "rsi",
    "ema_cross",
    "macd",
    "volume",
    "bollinger",
)

try:
    from src.btc_auto.ml.feature_builder import FeatureBuilder as _FeatureBuilder
except Exception:  # pragma: no cover - optional ML stack
    _FeatureBuilder = None


@dataclass(slots=True)
class _IndicatorVote:
    direction: int
    confidence: float
    metric_value: float | None = None


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


class BTCSignalEngine:
    def __init__(
        self,
        config: BTCAutoConfig,
        exchange_factory: Callable[[str], Any] | None = None,
        ml_signal_engine: Any | None = None,
    ) -> None:
        self._config = config
        self._exchange_factory = exchange_factory
        raw_weights = dict(config.signal.weights)
        total = sum(max(0.0, float(raw_weights.get(key, 0.0))) for key in _INDICATOR_KEYS)
        if total <= 0:
            self._weights: dict[IndicatorKey, float] = {
                key: 1.0 / float(len(_INDICATOR_KEYS)) for key in _INDICATOR_KEYS
            }
        else:
            self._weights = {
                key: max(0.0, float(raw_weights.get(key, 0.0))) / total for key in _INDICATOR_KEYS
            }
        self._ml_signal_engine = ml_signal_engine
        self._feature_builder = _FeatureBuilder(config.ml.sequence_length) if _FeatureBuilder is not None else None
        self._latest_feature_vector: Any | None = None
        self._latest_ml_result: Any | None = None

    def update_weights(self, weights: dict[str, float]) -> None:
        merged: dict[IndicatorKey, float] = self._weights.copy()
        for key in _INDICATOR_KEYS:
            if key in weights:
                try:
                    merged[key] = max(0.0, float(weights[key]))
                except (TypeError, ValueError):
                    continue
        total = sum(merged.values())
        if total <= 0:
            return
        self._weights = {name: value / total for name, value in merged.items()}

    async def get_signal(self) -> SignalResult:
        candles = await self._fetch_ohlcv()
        return self.get_signal_from_candles(candles)

    def get_signal_from_candles(self, candles: list[list[float]]) -> SignalResult:
        if len(candles) < 2:
            return SignalResult(
                direction="NEUTRAL",
                score=50,
                breakdown={
                    "raw": 0.0,
                    "reason_insufficient_candles": 1.0,
                    "available_candles": float(len(candles)),
                },
                timestamp=_utc_now(),
            )

        closes = [float(item[4]) for item in candles]
        volumes = [float(item[5]) for item in candles]

        votes = self._build_votes(closes, volumes)
        weighted_sum = 0.0
        breakdown: dict[str, float] = {}
        for indicator, vote in votes.items():
            weight = self._weights.get(indicator, 0.0)
            contribution = float(vote.direction) * float(vote.confidence) * float(weight)
            weighted_sum += contribution
            breakdown[indicator] = round(contribution, 6)
            if vote.metric_value is not None:
                breakdown[f"{indicator}_value"] = round(float(vote.metric_value), 6)

        weighted_sum = _clamp(weighted_sum, -1.0, 1.0)
        normalized_score = int(round(((weighted_sum + 1.0) / 2.0) * 100.0))
        threshold = int(self._config.signal.score_threshold)
        # Fix 7: The DOWN threshold mirrors the UP threshold around the midpoint (50).
        # With threshold=65: UP≥65, DOWN≤35 (= 100−65), NEUTRAL=36..64.
        # This keeps the NEUTRAL zone symmetric relative to 50 regardless of the
        # configured threshold. A high threshold (e.g. 70) produces a wide NEUTRAL
        # band (31..69) by design — only very strong signals trigger a trade.
        inverse_threshold = 100 - threshold
        direction: Literal["UP", "DOWN", "NEUTRAL"]
        if normalized_score >= threshold:
            direction = "UP"
        elif normalized_score <= inverse_threshold:
            direction = "DOWN"
        else:
            direction = "NEUTRAL"

        ml_result = self._predict_ml(candles)
        self._latest_ml_result = ml_result
        if ml_result is not None:
            breakdown["ml_probability"] = float(ml_result.probability)
            breakdown["ml_xgb_prob"] = float(ml_result.xgb_prob)
            breakdown["ml_lstm_prob"] = float(ml_result.lstm_prob)
            breakdown["ml_bayesian_prob"] = float(ml_result.bayesian_prob)
            breakdown["ml_passes_gate"] = 1.0 if bool(ml_result.passes_gate) else 0.0
            breakdown["ml_is_cold_start"] = 1.0 if bool(ml_result.is_cold_start) else 0.0
            if direction != "NEUTRAL" and not bool(ml_result.passes_gate):
                direction = "NEUTRAL"
                breakdown["ml_gate_blocked"] = 1.0

        breakdown["raw"] = round(weighted_sum, 6)
        breakdown["threshold"] = float(threshold)
        return SignalResult(
            direction=direction,
            score=max(0, min(100, normalized_score)),
            breakdown=breakdown,
            timestamp=_utc_now(),
        )

    def latest_feature_vector(self) -> Any | None:
        return self._latest_feature_vector

    def latest_ml_result(self) -> Any | None:
        return self._latest_ml_result

    def on_trade_result(self, won: bool, signal_direction: str) -> None:
        if self._ml_signal_engine is None or self._latest_feature_vector is None:
            return
        try:
            self._ml_signal_engine.on_trade_result(
                feature_vector=self._latest_feature_vector,
                signal_direction=signal_direction,
                won=bool(won),
            )
        except Exception:
            return

    def _predict_ml(self, candles: list[list[float]]) -> Any | None:
        if not bool(getattr(self._config, "ml", None) and self._config.ml.enabled):
            return None
        if self._ml_signal_engine is None or self._feature_builder is None:
            return None
        try:
            feature_vector = self._feature_builder.build(candles)
            self._latest_feature_vector = feature_vector
            return self._ml_signal_engine.predict(feature_vector)
        except Exception:
            self._latest_feature_vector = None
            return None

    async def _fetch_ohlcv(self) -> list[list[float]]:
        exchange_factory = self._exchange_factory or _default_exchange_factory
        exchange = exchange_factory(self._config.signal.ccxt_exchange)
        lookback = max(2, int(self._config.signal.candles_lookback))
        rows_by_ts: dict[int, list[float]] = {}
        last_error: Exception | None = None
        try:
            for _ in range(5):
                try:
                    rows = await asyncio.wait_for(
                        exchange.watch_ohlcv(
                            self._config.signal.symbol,
                            timeframe=self._config.signal.timeframe,
                            limit=lookback,
                        ),
                        timeout=20.0,
                    )
                except Exception as exc:
                    last_error = exc
                    continue
                if not isinstance(rows, list):
                    raise RuntimeError("CCXT websocket watch_ohlcv returned invalid payload")
                payload_rows = cast(list[Any], rows)
                for raw_row in payload_rows:
                    row: list[Any] | tuple[Any, ...]
                    if isinstance(raw_row, list):
                        row = cast(list[Any], raw_row)
                    elif isinstance(raw_row, tuple):
                        row = cast(tuple[Any, ...], raw_row)
                    else:
                        continue
                    if len(row) < 6:
                        continue
                    try:
                        normalized = [
                            float(row[0]),
                            float(row[1]),
                            float(row[2]),
                            float(row[3]),
                            float(row[4]),
                            float(row[5]),
                        ]
                    except (TypeError, ValueError):
                        continue
                    rows_by_ts[int(normalized[0])] = normalized
                if len(rows_by_ts) >= lookback:
                    ordered = [rows_by_ts[key] for key in sorted(rows_by_ts)]
                    return ordered[-lookback:]
            if rows_by_ts:
                ordered = [rows_by_ts[key] for key in sorted(rows_by_ts)]
                return ordered[-lookback:]
            if last_error is not None:
                raise RuntimeError(f"Failed to watch OHLCV over websocket: {last_error}") from last_error
            raise RuntimeError("No candles from CCXT websocket")
        finally:
            await _close_exchange(exchange)

    def _build_votes(self, closes: list[float], volumes: list[float]) -> dict[IndicatorKey, _IndicatorVote]:
        latest = closes[-1]
        prev = closes[-2]

        rsi_val = _rsi(closes, period=14)
        if rsi_val <= 35.0:
            rsi_vote = _IndicatorVote(direction=1, confidence=_clamp((35.0 - rsi_val) / 35.0 + 0.2, 0.0, 1.0), metric_value=rsi_val)
        elif rsi_val >= 65.0:
            rsi_vote = _IndicatorVote(direction=-1, confidence=_clamp((rsi_val - 65.0) / 35.0 + 0.2, 0.0, 1.0), metric_value=rsi_val)
        else:
            rsi_vote = _IndicatorVote(direction=0, confidence=0.0, metric_value=rsi_val)

        ema_short = _ema(closes, period=9)
        ema_long = _ema(closes, period=21)
        ema_delta = (ema_short - ema_long) / max(abs(ema_long), 1e-9)
        ema_vote = _IndicatorVote(
            direction=1 if ema_delta > 0 else (-1 if ema_delta < 0 else 0),
            confidence=_clamp(abs(ema_delta) * 200.0, 0.0, 1.0),
            metric_value=ema_delta,
        )

        macd_line, signal_line = _macd(closes, fast=12, slow=26, signal=9)
        macd_delta = macd_line - signal_line
        macd_vote = _IndicatorVote(
            direction=1 if macd_delta > 0 else (-1 if macd_delta < 0 else 0),
            confidence=_clamp(abs(macd_delta) / max(abs(signal_line), 1e-9) * 3.0, 0.0, 1.0),
            metric_value=macd_delta,
        )

        volume_ma20 = _sma(volumes[-20:])
        volume_ratio = volumes[-1] / max(volume_ma20, 1e-9)
        if volume_ratio >= 1.5:
            if latest > prev:
                volume_vote = _IndicatorVote(
                    direction=1,
                    confidence=_clamp((volume_ratio - 1.5) / 1.5 + 0.3, 0.0, 1.0),
                    metric_value=volume_ratio,
                )
            elif latest < prev:
                volume_vote = _IndicatorVote(
                    direction=-1,
                    confidence=_clamp((volume_ratio - 1.5) / 1.5 + 0.3, 0.0, 1.0),
                    metric_value=volume_ratio,
                )
            else:
                volume_vote = _IndicatorVote(direction=0, confidence=0.0, metric_value=volume_ratio)
        else:
            volume_vote = _IndicatorVote(direction=0, confidence=0.0, metric_value=volume_ratio)

        middle = _sma(closes[-20:])
        std = _stddev(closes[-20:])
        upper = middle + 2.0 * std
        lower = middle - 2.0 * std
        if latest <= lower:
            bollinger_vote = _IndicatorVote(
                direction=1,
                confidence=_clamp((lower - latest) / max(abs(lower), 1e-9) * 8.0 + 0.3, 0.0, 1.0),
                metric_value=latest,
            )
        elif latest >= upper:
            bollinger_vote = _IndicatorVote(
                direction=-1,
                confidence=_clamp((latest - upper) / max(abs(upper), 1e-9) * 8.0 + 0.3, 0.0, 1.0),
                metric_value=latest,
            )
        else:
            bollinger_vote = _IndicatorVote(direction=0, confidence=0.0, metric_value=latest)

        return {
            "rsi": rsi_vote,
            "ema_cross": ema_vote,
            "macd": macd_vote,
            "volume": volume_vote,
            "bollinger": bollinger_vote,
        }


def _default_exchange_factory(exchange_name: str) -> Any:
    try:
        import ccxt.pro as ccxtpro  # type: ignore[import-untyped]
    except Exception as exc:  # pragma: no cover - exercised only when dependency missing
        raise RuntimeError("ccxt.pro is required for BTCSignalEngine websocket mode") from exc

    exchange_cls = getattr(ccxtpro, exchange_name, None)
    if exchange_cls is None:
        raise RuntimeError(f"Unsupported CCXT exchange: {exchange_name}")
    exchange = exchange_cls({"enableRateLimit": True, "newUpdates": True})
    try:
        import aiohttp  # type: ignore[import-untyped]

        connector = aiohttp.TCPConnector(resolver=aiohttp.resolver.ThreadedResolver())
        exchange.session = aiohttp.ClientSession(connector=connector)
    except Exception:
        # Fall back to library defaults if custom session wiring is unavailable.
        pass
    return exchange


async def _close_exchange(exchange: Any) -> None:
    close_fn = getattr(exchange, "close", None)
    if not callable(close_fn):
        return
    try:
        result = close_fn()
        if inspect.isawaitable(result):
            await result
    except Exception:
        return


def _sma(values: list[float]) -> float:
    if not values:
        return 0.0
    return sum(values) / float(len(values))


def _ema(values: list[float], period: int) -> float:
    if not values:
        return 0.0
    alpha = 2.0 / (float(period) + 1.0)
    ema_value = float(values[0])
    for value in values[1:]:
        ema_value = alpha * float(value) + (1.0 - alpha) * ema_value
    return ema_value


def _rsi(values: list[float], period: int = 14) -> float:
    if len(values) <= period:
        return 50.0
    gains = 0.0
    losses = 0.0
    for idx in range(len(values) - period, len(values)):
        delta = float(values[idx]) - float(values[idx - 1])
        if delta >= 0:
            gains += delta
        else:
            losses -= delta
    avg_gain = gains / period
    avg_loss = losses / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))


def _macd(values: list[float], fast: int, slow: int, signal: int) -> tuple[float, float]:
    if len(values) < slow + signal:
        ema_fast = _ema(values, fast)
        ema_slow = _ema(values, slow)
        macd_line = ema_fast - ema_slow
        return macd_line, macd_line

    fast_alpha = 2.0 / (fast + 1.0)
    slow_alpha = 2.0 / (slow + 1.0)
    signal_alpha = 2.0 / (signal + 1.0)

    ema_fast = float(values[0])
    ema_slow = float(values[0])
    signal_line = 0.0
    macd_line = ema_fast - ema_slow
    first = True
    for close in values:
        close_f = float(close)
        ema_fast = fast_alpha * close_f + (1.0 - fast_alpha) * ema_fast
        ema_slow = slow_alpha * close_f + (1.0 - slow_alpha) * ema_slow
        macd_line = ema_fast - ema_slow
        if first:
            signal_line = macd_line
            first = False
        else:
            signal_line = signal_alpha * macd_line + (1.0 - signal_alpha) * signal_line
    return macd_line, signal_line


def _stddev(values: list[float]) -> float:
    if len(values) < 2:
        return 0.0
    mean = _sma(values)
    variance = sum((float(value) - mean) ** 2 for value in values) / float(len(values))
    return variance ** 0.5
