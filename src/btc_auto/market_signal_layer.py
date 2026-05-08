from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Literal

import httpx

from src.btc_auto.market_signal_algorithms import (
    compute_fear_greed_signal,
    compute_deribit_pcr_signal,
    compute_orderbook_imbalance,
    compute_probability_spike,
    compute_spot_momentum,
    compute_spot_poly_divergence,
    compute_tick_velocity,
    fuse_market_signals,
)
from src.btc_auto.market_signal_models import (
    MarketSignal,
    MarketSignalFusionResult,
    ProbabilitySample,
)
from src.btc_auto.market_signal_sources import (
    DeribitSource,
    FearGreedSource,
    OrderBookSource,
    ProbabilitySampleBuffer,
)

_LOGGER = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(slots=True)
class MarketSignalLayerResult:
    fusion: MarketSignalFusionResult
    signals: list[MarketSignal]
    breakdown: dict[str, Any]
    errors: list[str]


class MarketSignalLayer:
    def __init__(
        self,
        config: Any,
        *,
        clob_base_url: str = "https://clob.polymarket.com",
    ) -> None:
        self._config = config
        self._orderbook_source = OrderBookSource(clob_base_url)
        self._deribit_source = DeribitSource()
        self._fear_greed_source = FearGreedSource()
        self._sample_buffer = ProbabilitySampleBuffer(max_per_market=120)

    async def evaluate(
        self,
        market: Any,
        base_signal: Any,
        candles: list[list[float]],
        *,
        now: datetime | None = None,
    ) -> MarketSignalLayerResult:
        cfg = self._config
        if not cfg.enabled:
            return MarketSignalLayerResult(
                fusion=MarketSignalFusionResult(direction="NEUTRAL", score=0.0, confidence=0.0),
                signals=[],
                breakdown={},
                errors=[],
            )

        signals: list[MarketSignal] = []
        errors: list[str] = []

        async with httpx.AsyncClient() as client:
            results = await self._fetch_all(client, market, cfg)
            signals, errors = self._process_results(results, market, candles, cfg)

        _record_samples(self._sample_buffer, market)
        self._sample_buffer.trim(300.0)

        fusion = fuse_market_signals(
            signals,
            min_fusion_score=cfg.min_fusion_score,
            min_fusion_confidence=cfg.min_fusion_confidence,
        )
        breakdown = self._build_breakdown(cfg, signals, fusion, errors)

        return MarketSignalLayerResult(
            fusion=fusion,
            signals=signals,
            breakdown=breakdown,
            errors=errors,
        )

    async def _fetch_all(
        self,
        client: httpx.AsyncClient,
        market: Any,
        cfg: Any,
    ) -> dict[str, Any]:
        async def _ob() -> Any:
            return await self._orderbook_source.fetch_book(
                client,
                getattr(market, "yes_token", None),
                cache_seconds=float(cfg.orderbook.cache_seconds),
                timeout=float(cfg.orderbook.timeout_seconds),
            )

        async def _pcr() -> Any:
            return await self._deribit_source.fetch_pcr(
                client,
                cache_seconds=float(cfg.deribit_pcr.cache_seconds),
                max_days_to_expiry=int(cfg.deribit_pcr.max_days_to_expiry),
                timeout=5.0,
            )

        async def _fg() -> Any:
            return await self._fear_greed_source.fetch_index(
                client,
                cache_seconds=float(cfg.fear_greed.cache_seconds),
                timeout=5.0,
            )

        task_keys: list[str] = []
        coros: list[Any] = []
        if cfg.orderbook.enabled:
            task_keys.append("orderbook")
            coros.append(_ob())
        if cfg.deribit_pcr.enabled:
            task_keys.append("deribit")
            coros.append(_pcr())
        if cfg.fear_greed.enabled:
            task_keys.append("fear_greed")
            coros.append(_fg())

        results: dict[str, Any] = {}
        if not coros:
            return results

        outcomes = await asyncio.gather(*coros, return_exceptions=True)
        for key, outcome in zip(task_keys, outcomes):
            if isinstance(outcome, BaseException):
                results[f"{key}_error"] = str(outcome)
                if key == "orderbook":
                    results["orderbook"] = None
                elif key == "deribit":
                    results["deribit_pcr"] = None
                    results["deribit_oi"] = None
                else:
                    results[key] = None
            elif key == "orderbook":
                results["orderbook"] = outcome
            elif key == "deribit":
                pcr, oi = outcome  # type: ignore[misc]
                results["deribit_pcr"] = pcr
                results["deribit_oi"] = oi
            else:
                results[key] = outcome

        return results

    def _process_results(
        self,
        results: dict[str, Any],
        market: Any,
        candles: list[list[float]],
        cfg: Any,
    ) -> tuple[list[MarketSignal], list[str]]:
        signals: list[MarketSignal] = []
        errors: list[str] = []

        market_id = str(getattr(market, "market_id", ""))
        yes_price = float(getattr(market, "yes_price", 0.0))
        yes_token = getattr(market, "yes_token", None)

        if cfg.orderbook.enabled:
            book = results.get("orderbook")
            if "orderbook_error" in results:
                errors.append(f"orderbook: {results['orderbook_error']}")
            sig = compute_orderbook_imbalance(
                yes_token_id=yes_token,
                book=book,
                imbalance_threshold=float(cfg.orderbook.imbalance_threshold),
                wall_threshold=float(cfg.orderbook.wall_threshold),
                min_book_volume_usdc=float(cfg.orderbook.min_book_volume_usdc),
                top_levels=int(cfg.orderbook.top_levels),
                weight=float(cfg.weights.orderbook_imbalance),
            )
            if sig is not None:
                signals.append(sig)

        if cfg.tick_velocity.enabled:
            samples = self._sample_buffer.samples(market_id)
            sig = compute_tick_velocity(
                samples=samples,
                current_yes_price=yes_price,
                velocity_threshold_60s=float(cfg.tick_velocity.velocity_threshold_60s),
                velocity_threshold_30s=float(cfg.tick_velocity.velocity_threshold_30s),
                sample_window_seconds=float(cfg.tick_velocity.sample_window_seconds),
                max_target_time_error_seconds=float(cfg.tick_velocity.max_target_time_error_seconds),
                min_samples=int(cfg.tick_velocity.min_samples),
                weight=float(cfg.weights.tick_velocity),
            )
            if sig is not None:
                signals.append(sig)

        if cfg.probability_spike.enabled:
            samples = self._sample_buffer.samples(market_id)
            sig = compute_probability_spike(
                samples=samples,
                current_yes_price=yes_price,
                ma_lookback_samples=int(cfg.probability_spike.ma_lookback_samples),
                deviation_threshold=float(cfg.probability_spike.deviation_threshold),
                velocity_threshold=float(cfg.probability_spike.velocity_threshold),
                min_confidence=float(cfg.probability_spike.min_confidence),
                weight=float(cfg.weights.probability_spike),
            )
            if sig is not None:
                signals.append(sig)

        if cfg.spot_poly_divergence.enabled:
            spot_momentum = compute_spot_momentum(candles)
            sig = compute_spot_poly_divergence(
                spot_momentum=spot_momentum,
                yes_price=yes_price,
                momentum_threshold=float(cfg.spot_poly_divergence.momentum_threshold),
                high_prob_threshold=float(cfg.spot_poly_divergence.high_prob_threshold),
                low_prob_threshold=float(cfg.spot_poly_divergence.low_prob_threshold),
                neutral_min=float(cfg.spot_poly_divergence.neutral_min),
                neutral_max=float(cfg.spot_poly_divergence.neutral_max),
                min_confidence=float(cfg.spot_poly_divergence.min_confidence),
                weight=float(cfg.weights.spot_poly_divergence),
            )
            if sig is not None:
                signals.append(sig)

        if cfg.deribit_pcr.enabled:
            pcr = results.get("deribit_pcr")
            oi = results.get("deribit_oi")
            if "deribit_error" in results:
                errors.append(f"deribit: {results['deribit_error']}")
            sig = compute_deribit_pcr_signal(
                put_call_ratio=pcr,
                total_open_interest=oi,
                bullish_pcr_threshold=float(cfg.deribit_pcr.bullish_pcr_threshold),
                bearish_pcr_threshold=float(cfg.deribit_pcr.bearish_pcr_threshold),
                min_open_interest=float(cfg.deribit_pcr.min_open_interest),
                min_confidence=float(cfg.deribit_pcr.min_confidence),
                weight=float(cfg.weights.deribit_pcr),
            )
            if sig is not None:
                signals.append(sig)

        if cfg.fear_greed.enabled:
            fg = results.get("fear_greed")
            if "fear_greed_error" in results:
                errors.append(f"fear_greed: {results['fear_greed_error']}")
            sig = compute_fear_greed_signal(
                fear_greed_score=fg,
                extreme_fear_threshold=float(cfg.fear_greed.extreme_fear_threshold),
                extreme_greed_threshold=float(cfg.fear_greed.extreme_greed_threshold),
                min_confidence=float(cfg.fear_greed.min_confidence),
                weight=float(cfg.weights.fear_greed),
            )
            if sig is not None:
                signals.append(sig)

        return signals, errors

    def _build_breakdown(
        self,
        cfg: Any,
        signals: list[MarketSignal],
        fusion: MarketSignalFusionResult,
        errors: list[str],
    ) -> dict[str, Any]:
        b: dict[str, Any] = {
            "external_enabled": 1.0,
            "external_mode": str(cfg.mode),
            "external_direction": fusion.direction,
            "external_score": fusion.score,
            "external_confidence": fusion.confidence,
            "external_actionable": 1.0 if fusion.actionable else 0.0,
            "external_up_contribution": fusion.up_contribution,
            "external_down_contribution": fusion.down_contribution,
            "external_sources": [s.source for s in fusion.signals],
            "external_errors": errors,
        }
        for sig in signals:
            prefix = f"external_{sig.source}"
            if sig.source == "orderbook_imbalance":
                b[prefix] = float(sig.score)
                b["external_orderbook_bid_usdc"] = sig.metadata.get("bid_volume_usdc", 0.0)
                b["external_orderbook_ask_usdc"] = sig.metadata.get("ask_volume_usdc", 0.0)
            elif sig.source == "tick_velocity":
                b[prefix] = float(sig.score)
                b["external_tick_velocity_30s"] = sig.metadata.get("velocity_30s", 0.0)
                b["external_tick_velocity_60s"] = sig.metadata.get("velocity_60s", 0.0)
            elif sig.source == "probability_spike":
                b[prefix] = float(sig.score)
                b["external_probability_spike_deviation"] = sig.metadata.get("deviation", 0.0)
            elif sig.source == "spot_poly_divergence":
                b[prefix] = float(sig.score)
                b["external_spot_poly_momentum"] = sig.metadata.get("spot_momentum", 0.0)
            elif sig.source == "deribit_pcr":
                b[prefix] = float(sig.score)
                b["external_deribit_pcr"] = sig.metadata.get("put_call_ratio")
            elif sig.source == "fear_greed":
                b[prefix] = float(sig.score)
                b["external_fear_greed_score"] = sig.metadata.get("fear_greed_index")

        b["external_block_reason"] = ""
        return b


def _record_samples(buffer: ProbabilitySampleBuffer, market: Any) -> None:
    market_id = str(getattr(market, "market_id", ""))
    yes_token = getattr(market, "yes_token", None)
    if not market_id or not yes_token:
        return
    sample = ProbabilitySample(
        market_id=market_id,
        token_id=str(yes_token),
        timestamp=_utc_now(),
        yes_price=float(getattr(market, "yes_price", 0.5)),
        no_price=float(getattr(market, "no_price", 0.5)),
    )
    buffer.record(sample)

