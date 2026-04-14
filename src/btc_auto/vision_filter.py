from __future__ import annotations

import asyncio
import inspect
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from src.btc_auto import BTCAutoConfig
from src.btc_auto.chart_renderer import CandleChartRenderer
from src.btc_auto.gemini_chart_judge import GeminiChartJudge, GeminiChartJudgement
from src.btc_auto.signal_engine import (
    _close_exchange,
    _default_exchange_factory,
    _fallback_exchanges,
    _is_symbol_missing_error,
    _symbol_variants,
)
from src.config import settings
from src.enrichment.provider_mesh.key_pool import parse_key_string


@dataclass(slots=True)
class VisionFilterResult:
    allow: bool
    reason_code: str
    reason_text: str
    indicator_direction: str
    gemini_direction: str | None = None
    gemini_confidence: float | None = None
    image_path: str | None = None

    def as_skip_detail(self) -> dict[str, Any]:
        return {
            "code": self.reason_code,
            "message": self.reason_text,
            "indicator_direction": self.indicator_direction,
            "gemini_direction": self.gemini_direction,
            "gemini_confidence": self.gemini_confidence,
            "image_path": self.image_path,
        }


class VisionOrderFilter:
    _ROUTE_CACHE: dict[tuple[str, str], tuple[str, str]] = {}

    def __init__(
        self,
        *,
        config: BTCAutoConfig,
        exchange_factory: Callable[[str], Any] | None = None,
        chart_renderer: CandleChartRenderer | None = None,
        gemini_judge: GeminiChartJudge | None = None,
    ) -> None:
        self._config = config
        self._exchange_factory = exchange_factory or _default_exchange_factory
        self._chart_renderer = chart_renderer or CandleChartRenderer()
        self._gemini_judge = gemini_judge
        self._gemini_judges: list[GeminiChartJudge] | None = None
        self._gemini_judge_idx = 0

    def update_config(self, config: BTCAutoConfig) -> None:
        self._config = config

    async def evaluate(
        self,
        *,
        symbol: str,
        indicator_direction: str,
        ml_passes_gate: bool,
    ) -> VisionFilterResult:
        normalized_direction = str(indicator_direction or "").strip().upper()
        if not self._config.vision_filter.enabled:
            return VisionFilterResult(
                allow=True,
                reason_code="VISION_FILTER_DISABLED",
                reason_text="vision filter disabled",
                indicator_direction=normalized_direction,
            )
        if normalized_direction not in {"UP", "DOWN"}:
            return VisionFilterResult(
                allow=False,
                reason_code="INDICATOR_DIRECTION_INVALID",
                reason_text="indicator direction is not tradable",
                indicator_direction=normalized_direction,
            )
        if not ml_passes_gate:
            return VisionFilterResult(
                allow=False,
                reason_code="ML_GATE_BLOCKED",
                reason_text="ml gate blocked entry",
                indicator_direction=normalized_direction,
            )

        image_path = self._image_path()
        try:
            candles = await self._fetch_ohlcv(symbol=symbol)
            self._chart_renderer.render(
                candles=candles,
                symbol=symbol,
                indicator_direction=normalized_direction,
                output_path=image_path,
            )
            judgement = await asyncio.wait_for(
                asyncio.to_thread(self._judge_image, image_path),
                timeout=float(self._config.vision_filter.timeout_ms) / 1000.0,
            )
        except TimeoutError:
            return VisionFilterResult(
                allow=False,
                reason_code="GEMINI_TIMEOUT",
                reason_text="gemini vision timeout",
                indicator_direction=normalized_direction,
                image_path=str(image_path),
            )
        except Exception as exc:
            return VisionFilterResult(
                allow=False,
                reason_code="GEMINI_ERROR",
                reason_text=f"gemini vision failed: {exc}",
                indicator_direction=normalized_direction,
                image_path=str(image_path),
            )

        if judgement.direction != normalized_direction:
            return VisionFilterResult(
                allow=False,
                reason_code="GEMINI_DIRECTION_MISMATCH",
                reason_text="gemini direction mismatched indicator",
                indicator_direction=normalized_direction,
                gemini_direction=judgement.direction,
                gemini_confidence=judgement.confidence,
                image_path=str(image_path),
            )

        if judgement.confidence < float(self._config.vision_filter.confidence_threshold):
            return VisionFilterResult(
                allow=False,
                reason_code="GEMINI_LOW_CONFIDENCE",
                reason_text="gemini confidence below threshold",
                indicator_direction=normalized_direction,
                gemini_direction=judgement.direction,
                gemini_confidence=judgement.confidence,
                image_path=str(image_path),
            )

        return VisionFilterResult(
            allow=True,
            reason_code="VISION_FILTER_APPROVED",
            reason_text=judgement.reason or "vision filter approved",
            indicator_direction=normalized_direction,
            gemini_direction=judgement.direction,
            gemini_confidence=judgement.confidence,
            image_path=str(image_path),
        )

    def _judge_image(self, image_path: Path) -> GeminiChartJudgement:
        judge = self._gemini_judge
        if judge is None:
            if self._gemini_judges is None:
                key_string = str(
                    getattr(settings, "gemini_text_api_keys", "") or getattr(settings, "gemini_text_api_key", "") or ""
                ).strip()
                api_keys = parse_key_string(key_string)
                if not api_keys:
                    raise ValueError("GEMINI_TEXT_API_KEY is empty")
                model = str(getattr(settings, "gemini_text_model", "auto") or "auto")
                self._gemini_judges = [
                    GeminiChartJudge(api_key=api_key, model=model) for api_key in api_keys
                ]

            if not self._gemini_judges:
                raise ValueError("GEMINI_TEXT_API_KEY is empty")

            total = len(self._gemini_judges)
            last_exc: Exception | None = None
            for offset in range(total):
                idx = (self._gemini_judge_idx + offset) % total
                judge = self._gemini_judges[idx]
                try:
                    result = judge.judge_image(image_path)
                    self._gemini_judge_idx = (idx + 1) % total
                    return result
                except Exception as exc:
                    last_exc = exc
                    text = str(exc)
                    if "API_KEY_INVALID" in text or "API key not valid" in text:
                        continue
                    raise

            if last_exc is not None:
                raise last_exc
            raise RuntimeError("Gemini chart judge failed without explicit error")
        return judge.judge_image(image_path)

    def _image_path(self) -> Path:
        image_dir = Path(self._config.vision_filter.image_dir)
        if self._config.vision_filter.keep_latest_only:
            return image_dir / "latest.png"
        return image_dir / "signal.png"

    async def _fetch_ohlcv(self, *, symbol: str) -> list[list[float]]:
        primary_exchange = str(self._config.signal.ccxt_exchange).strip().lower() or "binance"
        primary_symbol = str(symbol).strip().upper()
        lookback = max(2, int(self._config.vision_filter.lookback_candles))
        timeframe = str(self._config.vision_filter.timeframe).strip() or "1m"

        try:
            rows = await self._fetch_ohlcv_on_route(primary_exchange, primary_symbol, timeframe, lookback)
            self._ROUTE_CACHE[(primary_exchange, primary_symbol)] = (primary_exchange, primary_symbol)
            return rows
        except Exception as primary_exc:
            if not _is_symbol_missing_error(primary_exc):
                raise RuntimeError(f"failed to fetch vision candles: {primary_exc}") from primary_exc

            fallback_routes = self._build_fallback_routes(primary_exchange, primary_symbol)
            cache_key = (primary_exchange, primary_symbol)
            cached_route = self._ROUTE_CACHE.get(cache_key)
            if cached_route is not None and cached_route in fallback_routes:
                fallback_routes.remove(cached_route)
                fallback_routes.insert(0, cached_route)

            for exchange_name, route_symbol in fallback_routes:
                try:
                    rows = await self._fetch_ohlcv_on_route(exchange_name, route_symbol, timeframe, lookback)
                    self._ROUTE_CACHE[cache_key] = (exchange_name, route_symbol)
                    return rows
                except Exception:
                    continue
            raise RuntimeError(f"failed to fetch vision candles: {primary_exc}") from primary_exc

    async def _fetch_ohlcv_on_route(
        self,
        exchange_name: str,
        symbol: str,
        timeframe: str,
        lookback: int,
    ) -> list[list[float]]:
        exchange = self._exchange_factory(exchange_name)
        last_error: Exception | None = None
        try:
            for _ in range(3):
                try:
                    coro_or_value = exchange.fetch_ohlcv(symbol, timeframe=timeframe, limit=lookback)
                    rows = await asyncio.wait_for(coro_or_value, timeout=10.0) if inspect.isawaitable(coro_or_value) else coro_or_value
                except Exception as exc:
                    last_error = exc
                    if _is_symbol_missing_error(exc):
                        break
                    await asyncio.sleep(0.5)
                    continue
                if not isinstance(rows, list):
                    continue
                result: list[list[float]] = []
                for raw_row in rows:
                    if not isinstance(raw_row, (list, tuple)) or len(raw_row) < 6:
                        continue
                    try:
                        result.append([float(raw_row[idx]) for idx in range(6)])
                    except (TypeError, ValueError):
                        continue
                if len(result) >= 2:
                    return result
            if last_error is not None:
                raise last_error
            raise RuntimeError("no candles returned for vision filter")
        finally:
            await _close_exchange(exchange)

    def _build_fallback_routes(self, primary_exchange: str, primary_symbol: str) -> list[tuple[str, str]]:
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
