from __future__ import annotations

import asyncio
import inspect
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Literal, cast

from src.btc_auto import BTCAutoConfig, IndicatorKey, SignalResult

_LOGGER = logging.getLogger(__name__)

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
    _ROUTE_CACHE: dict[tuple[str, str], tuple[str, str]] = {}

    def __init__(
        self,
        config: BTCAutoConfig,
        exchange_factory: Callable[[str], Any] | None = None,
        ml_signal_engine: Any | None = None,
        symbol_override: str | None = None,
    ) -> None:
        self._config = config
        self._exchange_factory = exchange_factory
        self._symbol = str(symbol_override or config.signal.symbol).strip() or str(config.signal.symbol)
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
        self._latest_candles: list[list[float]] = []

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
        self._latest_candles = [list(row) for row in candles]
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
        pre_ml_direction = direction

        ml_result = self._predict_ml(candles)
        self._latest_ml_result = ml_result
        if ml_result is not None:
            ml_threshold = float(self._config.ml.probability_threshold)
            breakdown["ml_probability"] = float(ml_result.probability)
            breakdown["ml_xgb_prob"] = float(ml_result.xgb_prob)
            breakdown["ml_lstm_prob"] = float(ml_result.lstm_prob)
            breakdown["ml_bayesian_prob"] = float(ml_result.bayesian_prob)
            breakdown["ml_threshold"] = ml_threshold
            breakdown["ml_passes_gate"] = 1.0 if bool(ml_result.passes_gate) else 0.0
            breakdown["ml_is_cold_start"] = 1.0 if bool(ml_result.is_cold_start) else 0.0
            if pre_ml_direction == "NEUTRAL":
                _LOGGER.debug(
                    "[BTCA][ML] symbol=%s ml_gate=SKIP pre_ml_direction=%s reason=base_signal_neutral ml_score=%.4f ml_threshold=%.4f cold_start=%s",
                    self._symbol,
                    pre_ml_direction,
                    float(ml_result.probability),
                    ml_threshold,
                    bool(ml_result.is_cold_start),
                )
            elif not bool(ml_result.passes_gate):
                direction = "NEUTRAL"
                breakdown["ml_gate_blocked"] = 1.0
                _LOGGER.info(
                    "[BTCA][ML] symbol=%s ml_gate=BLOCK pre_ml_direction=%s final_direction=%s ml_score=%.4f ml_threshold=%.4f cold_start=%s",
                    self._symbol,
                    pre_ml_direction,
                    direction,
                    float(ml_result.probability),
                    ml_threshold,
                    bool(ml_result.is_cold_start),
                )
            else:
                _LOGGER.info(
                    "[BTCA][ML] symbol=%s ml_gate=PASS  pre_ml_direction=%s final_direction=%s ml_score=%.4f ml_threshold=%.4f cold_start=%s",
                    self._symbol,
                    pre_ml_direction,
                    direction,
                    float(ml_result.probability),
                    ml_threshold,
                    bool(ml_result.is_cold_start),
                )
        elif bool(getattr(self._config, "ml", None) and self._config.ml.enabled):
            # ML enabled but predict returned None (model not ready / cold start)
            _LOGGER.debug(
                "[BTCA][ML] symbol=%s ml_gate=SKIP ml_enabled=true reason=predict_returned_none",
                self._symbol,
            )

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

    def latest_candles(self) -> list[list[float]]:
        return [list(row) for row in self._latest_candles]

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
        primary_exchange = str(self._config.signal.ccxt_exchange).strip().lower() or "binance"
        primary_symbol = self._symbol
        lookback = max(2, int(self._config.signal.candles_lookback))

        try:
            rows = await self._fetch_ohlcv_on_route(primary_exchange, primary_symbol, lookback)
            self._ROUTE_CACHE[(primary_exchange, primary_symbol)] = (primary_exchange, primary_symbol)
            return rows
        except Exception as primary_exc:
            if not _is_symbol_missing_error(primary_exc):
                raise RuntimeError(f"Failed to fetch OHLCV via REST: {primary_exc}") from primary_exc

            fallback_routes = self._build_fallback_routes(primary_exchange, primary_symbol)
            cache_key = (primary_exchange, primary_symbol)
            cached_route = self._ROUTE_CACHE.get(cache_key)
            if cached_route is not None and cached_route in fallback_routes:
                fallback_routes.remove(cached_route)
                fallback_routes.insert(0, cached_route)

            errors: list[str] = [f"{primary_exchange}:{primary_symbol} => {primary_exc}"]
            for exchange_name, symbol in fallback_routes:
                try:
                    rows = await self._fetch_ohlcv_on_route(exchange_name, symbol, lookback)
                    self._ROUTE_CACHE[cache_key] = (exchange_name, symbol)
                    _LOGGER.warning(
                        "[BTCA] OHLCV fallback route selected primary=%s:%s fallback=%s:%s",
                        primary_exchange,
                        primary_symbol,
                        exchange_name,
                        symbol,
                    )
                    return rows
                except Exception as exc:
                    errors.append(f"{exchange_name}:{symbol} => {exc}")

            summary = "; ".join(errors[:6])
            if len(errors) > 6:
                summary = f"{summary}; ... ({len(errors)} attempts total)"
            raise RuntimeError(f"Failed to fetch OHLCV via REST: {summary}") from primary_exc

    async def _fetch_ohlcv_on_route(
        self,
        exchange_name: str,
        symbol: str,
        lookback: int,
    ) -> list[list[float]]:
        exchange_factory = self._exchange_factory or _default_exchange_factory
        exchange = exchange_factory(exchange_name)
        last_error: Exception | None = None
        try:
            for _ in range(3):
                try:
                    coro_or_value = exchange.fetch_ohlcv(
                        symbol,
                        timeframe=self._config.signal.timeframe,
                        limit=lookback,
                    )
                    if inspect.isawaitable(coro_or_value):
                        rows = await asyncio.wait_for(coro_or_value, timeout=30.0)
                    else:
                        rows = coro_or_value
                except Exception as exc:
                    last_error = exc
                    if _is_symbol_missing_error(exc):
                        break
                    await asyncio.sleep(1.0)
                    continue
                if not isinstance(rows, list):
                    continue
                result: list[list[float]] = []
                for raw_row in cast(list[Any], rows):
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
                        result.append([float(row[i]) for i in range(6)])
                    except (TypeError, ValueError):
                        continue
                if len(result) >= 2:
                    return result
            if last_error is not None:
                raise RuntimeError(f"Failed to fetch OHLCV via REST: {last_error}") from last_error
            raise RuntimeError("No candles from CCXT fetch_ohlcv")
        finally:
            await _close_exchange(exchange)

    def _build_fallback_routes(
        self,
        primary_exchange: str,
        primary_symbol: str,
    ) -> list[tuple[str, str]]:
        symbol_variants = _symbol_variants(primary_symbol)
        base_asset = primary_symbol.split("/", 1)[0].strip().upper()

        routes: list[tuple[str, str]] = []
        for alt_symbol in symbol_variants:
            if alt_symbol != primary_symbol:
                routes.append((primary_exchange, alt_symbol))

        for exchange_name in _fallback_exchanges(primary_exchange, base_asset):
            for alt_symbol in symbol_variants:
                routes.append((exchange_name, alt_symbol))

        deduped: list[tuple[str, str]] = []
        seen: set[tuple[str, str]] = set()
        for route in routes:
            if route in seen:
                continue
            seen.add(route)
            deduped.append(route)
        return deduped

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

        # volumes[-1] is the current partial (forming) candle — its volume is always
        # lower than a completed bar, making the ratio artificially small.
        # Use the last *completed* candle (volumes[-2]) against the 20 completed bars
        # before it (volumes[-21:-1]) for an accurate volume-spike comparison.
        if len(volumes) >= 2:
            vol_ref = volumes[-2]
            vol_window = volumes[-21:-1] if len(volumes) >= 21 else volumes[:-1]
        else:
            vol_ref = volumes[-1]
            vol_window = volumes
        volume_ma20 = _sma(vol_window)
        volume_ratio = vol_ref / max(volume_ma20, 1e-9)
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
        if std <= 0.0:
            bollinger_vote = _IndicatorVote(direction=0, confidence=0.0, metric_value=latest)
        elif latest < lower:
            bollinger_vote = _IndicatorVote(
                direction=1,
                confidence=_clamp((lower - latest) / max(abs(lower), 1e-9) * 8.0 + 0.3, 0.0, 1.0),
                metric_value=latest,
            )
        elif latest > upper:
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
    # Prefer ccxt.pro (async-native), fall back to ccxt for REST fetch_ohlcv.
    exchange_cls: Any = None
    try:
        import ccxt.pro as ccxtpro  # type: ignore[import-untyped]

        exchange_cls = getattr(ccxtpro, exchange_name, None)
    except Exception:
        pass
    if exchange_cls is None:
        try:
            import ccxt  # type: ignore[import-untyped]

            exchange_cls = getattr(ccxt, exchange_name, None)
        except Exception:
            pass
    if exchange_cls is None:
        raise RuntimeError(f"CCXT exchange not found: {exchange_name}")
    exchange = exchange_cls({"enableRateLimit": True})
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


def _is_symbol_missing_error(exc: Exception) -> bool:
    message = str(exc).lower()
    return (
        "does not have market symbol" in message
        or "badsymbol" in message
        or "invalid symbol" in message
        or "unknown symbol" in message
    )


def _symbol_variants(symbol: str) -> list[str]:
    normalized = symbol.strip().upper()
    if "/" not in normalized:
        return [normalized]

    base, quote = normalized.split("/", 1)
    variants = [f"{base}/{quote}"]
    if quote == "USDT":
        variants.extend([f"{base}/USD", f"{base}/USDC"])
    elif quote == "USD":
        variants.extend([f"{base}/USDT", f"{base}/USDC"])
    elif quote == "USDC":
        variants.extend([f"{base}/USDT", f"{base}/USD"])
    else:
        variants.extend([f"{base}/USDT", f"{base}/USD", f"{base}/USDC"])

    deduped: list[str] = []
    seen: set[str] = set()
    for item in variants:
        if item in seen:
            continue
        seen.add(item)
        deduped.append(item)
    return deduped


def _fallback_exchanges(primary_exchange: str, base_asset: str) -> list[str]:
    default = ["bybit", "okx", "kucoin", "mexc", "gateio"]
    hype_priority = ["bybit", "okx", "mexc", "kucoin", "gateio"]
    candidates = hype_priority if base_asset == "HYPE" else default
    return [name for name in candidates if name != primary_exchange]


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
    if avg_gain == 0 and avg_loss == 0:
        return 50.0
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
