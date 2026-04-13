from __future__ import annotations

import asyncio
import inspect
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, cast

import numpy as np

from src.btc_auto import BTCAutoConfig
from src.btc_auto.ml.feature_builder import FeatureBuilder


_LOGGER = logging.getLogger(__name__)

# Milliseconds per timeframe — used to compute `since` for REST pagination.
_TIMEFRAME_MS: dict[str, int] = {
    "1m":  60_000,
    "3m":  180_000,
    "5m":  300_000,
    "15m": 900_000,
    "30m": 1_800_000,
    "1h":  3_600_000,
    "4h":  14_400_000,
    "1d":  86_400_000,
}


def _tf_ms(timeframe: str) -> int:
    return _TIMEFRAME_MS.get(timeframe, 60_000)



class _BinanceRestExchange:
    _BASE_URLS: tuple[str, ...] = (
        "https://api.binance.com/api/v3/klines",
        "https://api1.binance.com/api/v3/klines",
        "https://api2.binance.com/api/v3/klines",
        "https://api3.binance.com/api/v3/klines",
    )

    def __init__(self) -> None:
        self._client: Any | None = None

    async def fetch_ohlcv(
        self,
        symbol: str,
        *,
        timeframe: str = "1m",
        since: int | None = None,
        limit: int = 1000,
    ) -> list[list[float]]:
        import httpx

        if self._client is None:
            self._client = httpx.AsyncClient(timeout=30.0)

        params: dict[str, Any] = {
            "symbol": self._normalize_symbol(symbol),
            "interval": timeframe,
            "limit": max(1, min(int(limit), 1000)),
        }
        if since is not None:
            params["startTime"] = int(since)

        last_error: Exception | None = None
        for url in self._BASE_URLS:
            try:
                response = await self._client.get(url, params=params)
                response.raise_for_status()
                payload_obj = response.json()
                if not isinstance(payload_obj, list):
                    raise RuntimeError("Binance REST returned invalid payload")
                payload = cast(list[list[Any] | tuple[Any, ...]], payload_obj)
                rows: list[list[float]] = []
                for item in payload:
                    if not isinstance(item, (list, tuple)) or len(item) < 6:
                        continue
                    rows.append(
                        [
                            float(item[0]),
                            float(item[1]),
                            float(item[2]),
                            float(item[3]),
                            float(item[4]),
                            float(item[5]),
                        ]
                    )
                return rows
            except Exception as exc:
                last_error = exc
                continue

        raise RuntimeError(f"Binance REST fetch failed: {last_error}") from last_error

    async def close(self) -> None:
        if self._client is None:
            return
        await self._client.aclose()
        self._client = None

    @staticmethod
    def _normalize_symbol(symbol: str) -> str:
        return str(symbol or "").upper().replace("/", "").replace(":", "")


@dataclass(slots=True)
class BacktestResult:
    df: Any
    win_rate: float
    n_samples: int
    n_up: int
    n_down: int
    date_range: tuple[datetime, datetime]


class BTCBacktester:
    def __init__(
        self,
        config: BTCAutoConfig,
        *,
        exchange_factory: Callable[[str], Any] | None = None,
    ) -> None:
        self._config = config
        self._exchange_factory = exchange_factory
        self._feature_builder = FeatureBuilder(sequence_length=config.ml.sequence_length)

    async def run(
        self,
        months: int = 6,
        progress_callback: Callable[[float], None] | None = None,
    ) -> BacktestResult:
        months = max(1, int(months))
        if progress_callback:
            progress_callback(0.02)

        candles = await self._fetch_historical_candles(months)
        if len(candles) < 64:
            raise RuntimeError("Not enough historical candles for backtester")
        if progress_callback:
            progress_callback(0.40)

        batch = self._feature_builder.build_many(candles)
        values = np.asarray(cast(Any, batch.values), dtype=np.float32)  # type: ignore
        if values.shape[0] == 0:
            raise RuntimeError("Feature builder returned zero samples")

        timestamps: np.ndarray[Any, Any] = np.asarray(
            [item.timestamp() for item in batch.timestamps],
            dtype=np.float64,
        )
        candles_arr = np.asarray(candles, dtype=np.float64)
        close: np.ndarray[Any, Any] = candles_arr[:, 4]
        indices = np.asarray(cast(Any, batch.indices), dtype=np.int64)  # type: ignore

        scores, directions = self._indicator_score_and_direction(values)

        future_idx = indices + 5
        valid_future = future_idx < close.shape[0]
        if not np.any(valid_future):
            raise RuntimeError("No valid future labels for 5-candle horizon")

        indices = indices[valid_future]
        future_idx = future_idx[valid_future]
        values = values[valid_future]
        timestamps = timestamps[valid_future]
        scores = scores[valid_future]
        directions = directions[valid_future]

        close_now = close[indices]
        close_future = close[future_idx]

        labels = np.zeros(indices.shape[0], dtype=np.int8)
        is_up = directions == 1
        is_down = directions == -1
        labels[is_up] = (close_future[is_up] > close_now[is_up]).astype(np.int8)
        labels[is_down] = (close_future[is_down] < close_now[is_down]).astype(np.int8)

        non_neutral = directions != 0
        values = values[non_neutral]
        labels = labels[non_neutral]
        scores = scores[non_neutral]
        directions = directions[non_neutral]
        timestamps = timestamps[non_neutral]

        if values.shape[0] == 0:
            raise RuntimeError("Backtester generated only NEUTRAL signals")

        if progress_callback:
            progress_callback(0.75)

        records: dict[str, Any] = {f"feature_{idx}": values[:, idx] for idx in range(values.shape[1])}
        records["label"] = labels
        records["signal_direction"] = np.where(directions > 0, "UP", "DOWN")
        records["timestamp"] = [datetime.fromtimestamp(float(ts), tz=timezone.utc) for ts in timestamps]
        records["score"] = scores

        df = self._build_dataframe(records)

        out_dir = Path(self._config.ml.model_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / "backtester_data.parquet"
        self._save_dataframe(df, out_path)

        win_rate = float(np.mean(labels.astype(np.float64))) if labels.size else 0.0
        n_up = int(np.sum(directions > 0))
        n_down = int(np.sum(directions < 0))
        date_min = datetime.fromtimestamp(float(np.min(timestamps)), tz=timezone.utc)
        date_max = datetime.fromtimestamp(float(np.max(timestamps)), tz=timezone.utc)

        if progress_callback:
            progress_callback(1.0)

        return BacktestResult(
            df=df,
            win_rate=win_rate,
            n_samples=int(values.shape[0]),
            n_up=n_up,
            n_down=n_down,
            date_range=(date_min, date_max),
        )

    async def _fetch_historical_candles(self, months: int) -> list[list[float]]:
        """Fetch historical OHLCV with transport fallback.

        Preferred path is REST `fetch_ohlcv` (efficient for history pagination).
        If unavailable or failing, fallback to websocket `watch_ohlcv` to keep
        the backtester operational on runtime environments exposing only watch.
        """
        target_rows = max(500, min(3000, int(months) * 500))

        exchange_factory = self._exchange_factory or self._default_exchange_factory
        exchange = exchange_factory(self._config.signal.ccxt_exchange)
        try:
            fetch_fn = getattr(exchange, "fetch_ohlcv", None)
            watch_fn = getattr(exchange, "watch_ohlcv", None)
            last_error: Exception | None = None

            if callable(fetch_fn):
                try:
                    rows = await self._fetch_via_rest(exchange=exchange, target_rows=target_rows)
                    if rows:
                        return rows
                except Exception as exc:
                    last_error = exc
                    _LOGGER.warning("backtester REST fetch_ohlcv failed, fallback to watch_ohlcv: %s", exc)

            if callable(watch_fn):
                try:
                    rows = await self._fetch_via_watch(exchange=exchange, target_rows=target_rows)
                    if rows:
                        return rows
                except Exception as exc:
                    last_error = exc
                    _LOGGER.warning("backtester websocket watch_ohlcv failed: %s", exc)

            if last_error is not None:
                raise RuntimeError(f"Backtester failed to fetch OHLCV: {last_error}") from last_error
            raise RuntimeError("Backtester exchange exposes neither fetch_ohlcv nor watch_ohlcv")
        finally:
            await self._close_exchange(exchange)

    async def _fetch_via_rest(self, *, exchange: Any, target_rows: int) -> list[list[float]]:
        cfg = self._config.ml.backtester
        per_page = 1000
        tf_millis = _tf_ms(cfg.timeframe)
        all_rows: list[list[float]] = []
        seen_ts: set[int] = set()
        since_ms = int(time.time() * 1000) - (target_rows + per_page) * tf_millis
        pages = max(1, -(-target_rows // per_page))

        for page in range(pages):
            page_since = since_ms + page * per_page * tf_millis
            rows: list[object] | None = None
            last_error: Exception | None = None
            for attempt in range(1, 4):
                try:
                    rows = await asyncio.wait_for(
                        exchange.fetch_ohlcv(
                            cfg.symbol,
                            timeframe=cfg.timeframe,
                            since=page_since,
                            limit=per_page,
                        ),
                        timeout=30.0,
                    )
                    break
                except Exception as exc:
                    last_error = exc
                    _LOGGER.warning("backtester fetch_ohlcv page=%s attempt=%s/3: %s", page, attempt, exc)
                    await asyncio.sleep(1.0)
            if rows is None and last_error is not None:
                raise RuntimeError(f"fetch_ohlcv failed after 3 retries: {last_error}") from last_error
            if not isinstance(rows, list) or not rows:
                break

            self._extend_candles(rows=rows, out=all_rows, seen_ts=seen_ts)
            _LOGGER.debug("backtester REST page=%s fetched=%s total=%s target=%s", page, len(rows), len(all_rows), target_rows)
            if len(all_rows) >= target_rows:
                break

        all_rows.sort(key=lambda item: item[0])
        return all_rows[-target_rows:]

    async def _fetch_via_watch(self, *, exchange: Any, target_rows: int) -> list[list[float]]:
        cfg = self._config.ml.backtester
        all_rows: list[list[float]] = []
        seen_ts: set[int] = set()
        stagnant_rounds = 0

        for round_idx in range(12):
            rows: list[object] | None = None
            last_error: Exception | None = None
            for attempt in range(1, 4):
                try:
                    rows = await asyncio.wait_for(
                        exchange.watch_ohlcv(
                            cfg.symbol,
                            timeframe=cfg.timeframe,
                            limit=target_rows,
                        ),
                        timeout=20.0,
                    )
                    break
                except Exception as exc:
                    last_error = exc
                    _LOGGER.warning("backtester watch_ohlcv round=%s attempt=%s/3: %s", round_idx, attempt, exc)

            if rows is None and last_error is not None:
                raise RuntimeError(f"watch_ohlcv failed after 3 retries: {last_error}") from last_error
            if not isinstance(rows, list) or not rows:
                if all_rows:
                    break
                continue

            before = len(all_rows)
            self._extend_candles(rows=rows, out=all_rows, seen_ts=seen_ts)
            appended = len(all_rows) - before

            if appended == 0:
                stagnant_rounds += 1
            else:
                stagnant_rounds = 0

            if len(all_rows) >= target_rows or stagnant_rounds >= 3:
                break

        all_rows.sort(key=lambda item: item[0])
        return all_rows[-target_rows:]

    @staticmethod
    def _extend_candles(*, rows: list[object], out: list[list[float]], seen_ts: set[int]) -> None:
        for raw_row in rows:
            if not isinstance(raw_row, (list, tuple)) or len(raw_row) < 6: # type: ignore
                continue
            row = cast(list[Any] | tuple[Any, ...], raw_row)
            try:
                ts = int(float(row[0]))
                if ts in seen_ts:
                    continue
                seen_ts.add(ts)
                out.append(
                    [
                        float(row[0]),
                        float(row[1]),
                        float(row[2]),
                        float(row[3]),
                        float(row[4]),
                        float(row[5]),
                    ]
                )
            except (TypeError, ValueError):
                continue

    def _indicator_score_and_direction(
        self,
        values: np.ndarray[Any, Any],
    ) -> tuple[np.ndarray[Any, Any], np.ndarray[Any, Any]]:
        rsi = values[:, 0]
        ema = values[:, 1]
        macd = values[:, 2]
        bb = values[:, 3]
        volume_ratio = values[:, 4]
        return_1m = values[:, 20]

        w = self._config.signal.weights

        rsi_dir = np.where(rsi <= 35.0, 1.0, np.where(rsi >= 65.0, -1.0, 0.0))
        rsi_conf = np.where(
            rsi <= 35.0,
            np.clip(((35.0 - rsi) / 35.0) + 0.2, 0.0, 1.0),
            np.where(rsi >= 65.0, np.clip(((rsi - 65.0) / 35.0) + 0.2, 0.0, 1.0), 0.0),
        )

        ema_dir = np.sign(ema)
        ema_conf = np.clip(np.abs(ema) * 200.0, 0.0, 1.0)

        macd_dir = np.sign(macd)
        macd_conf = np.clip(np.abs(macd) * 3.0, 0.0, 1.0)

        vol_active = volume_ratio >= 1.5
        vol_dir = np.where(vol_active, np.sign(return_1m), 0.0)
        vol_conf = np.where(vol_active, np.clip(((volume_ratio - 1.5) / 1.5) + 0.3, 0.0, 1.0), 0.0)

        bb_dir = np.where(bb <= -1.0, 1.0, np.where(bb >= 1.0, -1.0, 0.0))
        bb_conf = np.where(
            bb <= -1.0,
            np.clip(((-1.0 - bb) * 0.8) + 0.3, 0.0, 1.0),
            np.where(bb >= 1.0, np.clip(((bb - 1.0) * 0.8) + 0.3, 0.0, 1.0), 0.0),
        )

        weighted = (
            (rsi_dir * rsi_conf * float(w.get("rsi", 0.0)))
            + (ema_dir * ema_conf * float(w.get("ema_cross", 0.0)))
            + (macd_dir * macd_conf * float(w.get("macd", 0.0)))
            + (vol_dir * vol_conf * float(w.get("volume", 0.0)))
            + (bb_dir * bb_conf * float(w.get("bollinger", 0.0)))
        )
        weighted = np.clip(weighted, -1.0, 1.0)
        score = np.rint(((weighted + 1.0) / 2.0) * 100.0).astype(np.int32)

        threshold = int(self._config.signal.score_threshold)
        down_threshold = 100 - threshold
        direction = np.where(score >= threshold, 1, np.where(score <= down_threshold, -1, 0)).astype(np.int8)
        return score.astype(np.float32), direction

    @staticmethod
    def _build_dataframe(records: dict[str, Any]) -> Any:
        try:
            import pandas as pd  # type: ignore[import-untyped]

            return pd.DataFrame(records)
        except Exception:
            return records

    @staticmethod
    def _save_dataframe(df: Any, out_path: Path) -> None:
        try:
            if hasattr(df, "to_parquet"):
                df.to_parquet(out_path, index=False)
                return
        except Exception:
            pass

        # Fallback for environments without pandas/pyarrow.
        import json

        out_path.write_text(json.dumps(df, default=str), encoding="utf-8")

    @staticmethod
    def _default_exchange_factory(exchange_name: str) -> Any:
        backends: tuple[tuple[str, dict[str, Any]], ...] = (
            ("ccxt.pro", {"enableRateLimit": True, "newUpdates": True}),
            ("ccxt.async_support", {"enableRateLimit": True}),
        )
        errors: list[str] = []

        for module_name, options in backends:
            try:
                module = __import__(module_name, fromlist=["*"])  # type: ignore[import-untyped]
            except Exception as exc:
                errors.append(f"{module_name} import failed: {exc}")
                continue

            exchange_cls = getattr(module, exchange_name, None)
            if exchange_cls is None:
                errors.append(f"{module_name} missing exchange: {exchange_name}")
                continue

            try:
                exchange = exchange_cls(options)
            except Exception as exc:
                errors.append(f"{module_name}.{exchange_name} init failed: {exc}")
                continue

            try:
                import aiohttp  # type: ignore[import-untyped]

                connector = aiohttp.TCPConnector(resolver=aiohttp.resolver.ThreadedResolver())
                exchange.session = aiohttp.ClientSession(connector=connector)
            except Exception:
                # Fall back to library defaults if custom session wiring is unavailable.
                pass
            return exchange

        if exchange_name == "binance":
            return _BinanceRestExchange()

        detail = "; ".join(errors) if errors else "no backend available"
        raise RuntimeError(f"Unable to initialize CCXT exchange {exchange_name}: {detail}")

    @staticmethod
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
