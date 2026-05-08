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


def _coerce_float_list(value: Any, default: list[float]) -> list[float]:
    if not isinstance(value, list):
        return list(default)
    result: list[float] = []
    for item in value:
        try:
            result.append(float(item))
        except (TypeError, ValueError):
            continue
    return result or list(default)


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
    score_threshold: int = 55
    preset_profile: str = "momentum"
    weights: dict[IndicatorKey, float] = field(
        default_factory=lambda: _normalize_weights(None, "momentum")
    )


@dataclass(slots=True)
class BTCEntryConfig:
    poly_ratio_min: float = 48.0
    poly_ratio_max: float = 85.0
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
    fixed_amount_usdc: float = 1.0
    kelly_fraction: float = 0.5
    max_single_bet_usdc: float = 50.0
    low_balance_threshold_usdc: float = 20.0
    low_balance_fixed_usdc: float = 1.0


@dataclass(slots=True)
class BTCSessionConfig:
    tp_pct: float = 30.0
    sl_pct: float = 50.0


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
    interval_hours: float = 1.0


@dataclass(slots=True)
class MLConfig:
    enabled: bool = False
    probability_threshold: float = 0.45
    sequence_length: int = 20
    online_update_batch_size: int = 10
    ensemble_weights: EnsembleWeights = field(default_factory=EnsembleWeights)
    model_dir: str = "models/btc_ml"
    backtester: MLBacktesterConfig = field(default_factory=MLBacktesterConfig)
    auto_pipeline: MLAutoPipelineConfig = field(default_factory=MLAutoPipelineConfig)


@dataclass(slots=True)
class BTCVisionFilterConfig:
    enabled: bool = True
    confidence_threshold: float = 0.60
    timeout_ms: int = 25_000
    timeframe: str = "1m"
    lookback_candles: int = 60
    image_dir: str = "runtime/btc_auto/vision"
    keep_latest_only: bool = True


@dataclass(slots=True)
class EVGateConfig:
    enabled: bool = True
    min_ev_threshold: float = 0.0


@dataclass(slots=True)
class LongshotConfig:
    enabled: bool = True
    longshot_max_price: float = 0.10
    nearcertainty_min_price: float = 0.90


@dataclass(slots=True)
class ArbConfig:
    enabled: bool = True
    max_combined_price: float = 0.97
    min_edge_usdc: float = 0.02


@dataclass(slots=True)
class DCAConfig:
    enabled: bool = True
    entry_price_threshold: float = 0.35
    max_entries: int = 3
    max_avg_cost: float = 0.99


@dataclass(slots=True)
class BrownianGateConfig:
    enabled: bool = True
    min_bm_probability: float = 0.65
    margin_of_safety: float = 0.85
    min_btc_delta_pct: float = 0.005
    realized_vol_window: int = 20
    reference_vol: float = 0.12


@dataclass(slots=True)
class PrimaryProbabilityConfig:
    enabled: bool = True
    price_source: str = "latest_candle_close"
    strike_source: str = "parse_question"
    max_stale_price_sec: float = 10.0
    min_observations: int = 50
    ewma_lambda: float = 0.94
    min_sigma_annual: float = 0.01
    max_sigma_annual: float = 5.0
    seconds_per_year: float = 365.0 * 24.0 * 3600.0
    momentum_lookback: int = 30
    reversion_lookback: int = 60
    logit_momentum_weight: float = 150.0
    logit_reversion_weight: float = 80.0
    near_expiry_guard_sec: float = 5.0
    direction_threshold: float = 0.60
    dead_zone: float = 0.10
    sigma_multiplier: float = 2.0
    min_edge_pp: float = 0.10
    min_margin_pp: float = 0.15
    min_ev_threshold: float = 0.05
    fallback_to_brownian: bool = True
    fallback_to_ml: bool = True
    require_confirmation: bool = False
    confirmation_max_divergence_pp: float = 0.25


@dataclass(slots=True)
class NashConfig:
    enabled: bool = True
    maker_zone_min: float = 0.40
    maker_zone_max: float = 0.60
    force_mode: str | None = None


@dataclass(slots=True)
class BayesianGateConfig:
    enabled: bool = True
    lr_market_consensus_support: float = 2.5
    lr_market_consensus_against: float = 0.4
    lr_volume_spike_support: float = 1.8
    lr_volume_spike_against: float = 0.6
    lr_rsi_alignment: float = 1.5
    lr_rsi_divergence: float = 0.7
    lr_orderbook_support: float = 1.6
    lr_orderbook_against: float = 0.65
    lr_tick_velocity_support: float = 1.5
    lr_tick_velocity_against: float = 0.70
    lr_spot_poly_support: float = 1.4
    lr_spot_poly_against: float = 0.75
    lr_probability_spike_support: float = 1.2
    lr_probability_spike_against: float = 0.80


@dataclass(slots=True)
class MarketSignalWeights:
    orderbook_imbalance: float = 0.30
    tick_velocity: float = 0.25
    spot_poly_divergence: float = 0.18
    probability_spike: float = 0.12
    deribit_pcr: float = 0.10
    fear_greed: float = 0.05


@dataclass(slots=True)
class OrderBookSignalConfig:
    enabled: bool = True
    imbalance_threshold: float = 0.30
    wall_threshold: float = 0.20
    min_book_volume_usdc: float = 50.0
    top_levels: int = 10
    cache_seconds: float = 3.0
    timeout_seconds: float = 3.0


@dataclass(slots=True)
class TickVelocitySignalConfig:
    enabled: bool = True
    sample_window_seconds: float = 120.0
    velocity_threshold_60s: float = 0.015
    velocity_threshold_30s: float = 0.010
    min_samples: int = 3
    max_target_time_error_seconds: float = 20.0


@dataclass(slots=True)
class ProbabilitySpikeSignalConfig:
    enabled: bool = True
    ma_lookback_samples: int = 20
    deviation_threshold: float = 0.05
    velocity_threshold: float = 0.03
    min_confidence: float = 0.55


@dataclass(slots=True)
class SpotPolyDivergenceSignalConfig:
    enabled: bool = True
    momentum_threshold: float = 0.003
    high_prob_threshold: float = 0.68
    low_prob_threshold: float = 0.32
    neutral_min: float = 0.35
    neutral_max: float = 0.65
    min_confidence: float = 0.55


@dataclass(slots=True)
class DeribitPCRSignalConfig:
    enabled: bool = False
    cache_seconds: float = 300.0
    max_days_to_expiry: int = 2
    bullish_pcr_threshold: float = 1.20
    bearish_pcr_threshold: float = 0.70
    min_open_interest: float = 100.0
    min_confidence: float = 0.55


@dataclass(slots=True)
class FearGreedSignalConfig:
    enabled: bool = False
    cache_seconds: float = 900.0
    extreme_fear_threshold: float = 25.0
    extreme_greed_threshold: float = 75.0
    min_confidence: float = 0.50


@dataclass(slots=True)
class RealtimeFeedConfig:
    enabled: bool = False
    ws_url: str = "wss://ws-subscriptions-clob.polymarket.com/ws/market"
    clob_base_url: str = "https://clob.polymarket.com"
    rest_timeout_sec: float = 2.0
    max_reconnect_attempts: int = 3
    stale_after_sec: float = 5.0
    subscribe_batch_delay_ms: int = 20


@dataclass(slots=True)
class ParallaxWindowConfig:
    enabled: bool = False
    market_window_seconds: int = 300
    fetch_before_open_sec: int = 30
    start_after_open_sec: int = 2
    stop_buying_before_close_sec: int = 15


@dataclass(slots=True)
class ParallaxArbConfig:
    enabled: bool = False
    mode: Literal["shadow", "taker", "ladder"] = "shadow"
    target_edge: float = 0.02
    max_spend_per_market_usdc: float = 25.0
    max_taker_fill_usdc: float = 5.0
    max_loss_per_hour_usdc: float = 100.0
    max_inventory_imbalance_usdc: float = 10.0
    combined_ask_stop: float = 1.02
    ladder_levels: list[float] = field(default_factory=lambda: [0.45, 0.48, 0.50, 0.52, 0.55])
    ladder_size_per_level_usdc: float = 1.0


@dataclass(slots=True)
class ParallaxCopyTradeConfig:
    enabled: bool = False
    targets: tuple[str, ...] = ()
    poll_ms: int = 1000
    dedup_cache_size: int = 5000
    size_mode: Literal["fixed", "ratio", "mirror"] = "fixed"
    fixed_usdc: float = 1.0
    ratio: float = 0.10
    max_usdc_per_trade: float = 5.0
    max_usdc_per_market: float = 20.0
    max_usdc_per_hour: float = 50.0
    max_usdc_total: float = 100.0
    max_slippage: float = 0.03
    min_price: float = 0.02
    max_price: float = 0.97
    stale_ms: int = 8000
    dry_run: bool = True


@dataclass(slots=True)
class ParallaxSettlementConfig:
    enabled: bool = False
    merge_enabled: bool = False
    redeem_enabled: bool = False
    merge_threshold_usdc: float = 15.0
    redeem_delay_after_close_sec: int = 320


@dataclass(slots=True)
class ParallaxConfig:
    window: ParallaxWindowConfig = field(default_factory=ParallaxWindowConfig)
    arb: ParallaxArbConfig = field(default_factory=ParallaxArbConfig)
    copy_trade: ParallaxCopyTradeConfig = field(default_factory=ParallaxCopyTradeConfig)
    settlement: ParallaxSettlementConfig = field(default_factory=ParallaxSettlementConfig)


@dataclass(slots=True)
class PairAccumulatorConfig:
    enabled: bool = False
    max_pair_cost: float = 0.975
    min_improvement: float = 0.001
    balance_ratio_threshold: float = 1.30
    max_position_usdc: float = 500.0
    kill_switch_minutes: int = 15
    trend_filter_enabled: bool = True


@dataclass(slots=True)
class SmartApeConfig:
    enabled: bool = False
    mode: Literal["shadow", "confirm", "active"] = "shadow"
    window_minutes: int = 2
    min_payout_ratio: float = 1.50
    max_position_usdc: float = 200.0
    asymmetry_cap: float = 1.50
    require_primary_confirmation: bool = True


@dataclass(slots=True)
class AdaptiveOptimizerConfig:
    enabled: bool = False
    mode: Literal["shadow", "semi_auto", "full_auto"] = "shadow"
    interval_seconds: float = 30.0
    max_param_change_pct: float = 10.0


@dataclass(slots=True)
class HistoricalKellyConfig:
    enabled: bool = False
    min_sample_size: int = 10
    lookback_trades: int = 50
    max_size_multiplier: float = 2.0
    min_edge: float = 0.02


@dataclass(slots=True)
class ResilienceConfig:
    enabled: bool = False
    max_order_usdc: float = 500.0
    min_order_usdc: float = 1.0
    max_slippage_pct: float = 2.0
    max_position_usdc: float = 1000.0
    circuit_failure_threshold: int = 5
    circuit_success_threshold: int = 2
    circuit_timeout_sec: float = 30.0


@dataclass(slots=True)
class MarketSignalLayerConfig:
    enabled: bool = True
    mode: Literal["shadow", "confirm", "fusion"] = "shadow"
    min_fusion_score: float = 60.0
    min_fusion_confidence: float = 0.55
    block_on_strong_opposition: bool = True
    allow_neutral_to_signal: bool = False
    allow_override_primary_probability: bool = False
    weights: MarketSignalWeights = field(default_factory=MarketSignalWeights)
    orderbook: OrderBookSignalConfig = field(default_factory=OrderBookSignalConfig)
    tick_velocity: TickVelocitySignalConfig = field(default_factory=TickVelocitySignalConfig)
    probability_spike: ProbabilitySpikeSignalConfig = field(default_factory=ProbabilitySpikeSignalConfig)
    spot_poly_divergence: SpotPolyDivergenceSignalConfig = field(default_factory=SpotPolyDivergenceSignalConfig)
    deribit_pcr: DeribitPCRSignalConfig = field(default_factory=DeribitPCRSignalConfig)
    fear_greed: FearGreedSignalConfig = field(default_factory=FearGreedSignalConfig)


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
    ev_gate: EVGateConfig = field(default_factory=EVGateConfig)
    longshot: LongshotConfig = field(default_factory=LongshotConfig)
    arb: ArbConfig = field(default_factory=ArbConfig)
    dca: DCAConfig = field(default_factory=DCAConfig)
    brownian_gate: BrownianGateConfig = field(default_factory=BrownianGateConfig)
    primary_probability: PrimaryProbabilityConfig = field(default_factory=PrimaryProbabilityConfig)
    nash: NashConfig = field(default_factory=NashConfig)
    bayesian_gate: BayesianGateConfig = field(default_factory=BayesianGateConfig)
    market_signal_layer: MarketSignalLayerConfig = field(default_factory=MarketSignalLayerConfig)
    realtime_feed: RealtimeFeedConfig = field(default_factory=RealtimeFeedConfig)
    pair_accumulator: PairAccumulatorConfig = field(default_factory=PairAccumulatorConfig)
    smart_ape: SmartApeConfig = field(default_factory=SmartApeConfig)
    adaptive_optimizer: AdaptiveOptimizerConfig = field(default_factory=AdaptiveOptimizerConfig)
    historical_kelly: HistoricalKellyConfig = field(default_factory=HistoricalKellyConfig)
    resilience: ResilienceConfig = field(default_factory=ResilienceConfig)
    parallax: ParallaxConfig = field(default_factory=ParallaxConfig)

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
        ev_gate_raw = _as_mapping(payload.get("ev_gate"))
        longshot_raw = _as_mapping(payload.get("longshot"))
        arb_raw = _as_mapping(payload.get("arb"))
        dca_raw = _as_mapping(payload.get("dca"))
        brownian_gate_raw = _as_mapping(payload.get("brownian_gate"))
        primary_probability_raw = _as_mapping(payload.get("primary_probability"))
        nash_raw = _as_mapping(payload.get("nash"))
        bayesian_gate_raw = _as_mapping(payload.get("bayesian_gate"))
        market_signal_layer_raw = _as_mapping(payload.get("market_signal_layer"))
        realtime_feed_raw = _as_mapping(payload.get("realtime_feed"))
        pair_accumulator_raw = _as_mapping(payload.get("pair_accumulator"))
        smart_ape_raw = _as_mapping(payload.get("smart_ape"))
        adaptive_optimizer_raw = _as_mapping(payload.get("adaptive_optimizer"))
        historical_kelly_raw = _as_mapping(payload.get("historical_kelly"))
        resilience_raw = _as_mapping(payload.get("resilience"))
        parallax_raw = _as_mapping(payload.get("parallax"))
        parallax_window_raw = _as_mapping(parallax_raw.get("window"))
        parallax_arb_raw = _as_mapping(parallax_raw.get("arb"))
        parallax_copy_trade_raw = _as_mapping(parallax_raw.get("copy_trade"))
        parallax_settlement_raw = _as_mapping(parallax_raw.get("settlement"))

        profile = str(signal_raw.get("preset_profile", "momentum")).strip().lower() or "momentum"
        if profile not in PRESET_WEIGHTS and profile != "custom":
            profile = "momentum"
        if profile == "custom":
            profile_for_default = "momentum"
        else:
            profile_for_default = profile

        score_threshold = _coerce_int(signal_raw.get("score_threshold"), 55)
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
            poly_ratio_min=max(0.0, min(100.0, _coerce_float(entry_raw.get("poly_ratio_min"), 48.0))),
            poly_ratio_max=max(0.0, min(100.0, _coerce_float(entry_raw.get("poly_ratio_max"), 85.0))),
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
            fixed_amount_usdc=max(1.0, _coerce_float(sizing_raw.get("fixed_amount_usdc"), 1.0)),
            kelly_fraction=max(0.0, min(1.0, _coerce_float(sizing_raw.get("kelly_fraction"), 0.5))),
            max_single_bet_usdc=max(1.0, _coerce_float(sizing_raw.get("max_single_bet_usdc"), 50.0)),
            low_balance_threshold_usdc=max(0.0, _coerce_float(sizing_raw.get("low_balance_threshold_usdc"), 20.0)),
            low_balance_fixed_usdc=max(1.0, _coerce_float(sizing_raw.get("low_balance_fixed_usdc"), 1.0)),
        )
        session = BTCSessionConfig(
            tp_pct=max(0.1, _coerce_float(session_raw.get("tp_pct"), 30.0)),
            sl_pct=max(0.1, _coerce_float(session_raw.get("sl_pct"), 50.0)),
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
                min(1.0, _coerce_float(ml_raw.get("probability_threshold"), 0.45)),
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
                interval_hours=min(max(0.25, _coerce_float(auto_pipeline_raw.get("interval_hours"), 1.0)), 24.0),
            ),
        )
        vision_filter = BTCVisionFilterConfig(
            enabled=_coerce_bool(vision_filter_raw.get("enabled", True), True),
            confidence_threshold=max(
                0.0,
                min(1.0, _coerce_float(vision_filter_raw.get("confidence_threshold"), 0.60)),
            ),
            timeout_ms=max(1_000, _coerce_int(vision_filter_raw.get("timeout_ms"), 25_000)),
            timeframe=str(vision_filter_raw.get("timeframe", "1m")).strip() or "1m",
            lookback_candles=max(20, _coerce_int(vision_filter_raw.get("lookback_candles"), 60)),
            image_dir=str(vision_filter_raw.get("image_dir", "runtime/btc_auto/vision")).strip()
            or "runtime/btc_auto/vision",
            keep_latest_only=_coerce_bool(vision_filter_raw.get("keep_latest_only", True), True),
        )
        ev_gate = EVGateConfig(
            enabled=_coerce_bool(ev_gate_raw.get("enabled", True), True),
            min_ev_threshold=max(0.0, _coerce_float(ev_gate_raw.get("min_ev_threshold"), 0.0)),
        )
        longshot = LongshotConfig(
            enabled=_coerce_bool(longshot_raw.get("enabled", True), True),
            longshot_max_price=max(0.0, min(1.0, _coerce_float(longshot_raw.get("longshot_max_price"), 0.10))),
            nearcertainty_min_price=max(
                0.0,
                min(1.0, _coerce_float(longshot_raw.get("nearcertainty_min_price"), 0.90)),
            ),
        )
        arb = ArbConfig(
            enabled=_coerce_bool(arb_raw.get("enabled", True), True),
            max_combined_price=max(
                0.0,
                min(1.0, _coerce_float(arb_raw.get("max_combined_price"), 0.97)),
            ),
            min_edge_usdc=max(0.0, _coerce_float(arb_raw.get("min_edge_usdc"), 0.02)),
        )
        dca = DCAConfig(
            enabled=_coerce_bool(dca_raw.get("enabled", True), True),
            entry_price_threshold=max(
                0.0,
                min(1.0, _coerce_float(dca_raw.get("entry_price_threshold"), 0.35)),
            ),
            max_entries=max(1, _coerce_int(dca_raw.get("max_entries"), 3)),
            max_avg_cost=max(0.0, min(1.0, _coerce_float(dca_raw.get("max_avg_cost"), 0.99))),
        )
        brownian_gate = BrownianGateConfig(
            enabled=_coerce_bool(brownian_gate_raw.get("enabled", True), True),
            min_bm_probability=max(
                0.0,
                min(1.0, _coerce_float(brownian_gate_raw.get("min_bm_probability"), 0.65)),
            ),
            margin_of_safety=max(
                0.0,
                min(1.0, _coerce_float(brownian_gate_raw.get("margin_of_safety"), 0.85)),
            ),
            min_btc_delta_pct=max(
                0.0,
                _coerce_float(brownian_gate_raw.get("min_btc_delta_pct"), 0.005),
            ),
            realized_vol_window=max(2, _coerce_int(brownian_gate_raw.get("realized_vol_window"), 20)),
            reference_vol=max(0.0001, _coerce_float(brownian_gate_raw.get("reference_vol"), 0.12)),
        )
        primary_probability = PrimaryProbabilityConfig(
            enabled=_coerce_bool(primary_probability_raw.get("enabled", True), True),
            price_source=str(primary_probability_raw.get("price_source", "latest_candle_close")).strip()
            or "latest_candle_close",
            strike_source=str(primary_probability_raw.get("strike_source", "parse_question")).strip()
            or "parse_question",
            max_stale_price_sec=max(
                0.0,
                _coerce_float(primary_probability_raw.get("max_stale_price_sec"), 10.0),
            ),
            min_observations=max(
                2,
                _coerce_int(primary_probability_raw.get("min_observations"), 50),
            ),
            ewma_lambda=max(
                0.0,
                min(0.999, _coerce_float(primary_probability_raw.get("ewma_lambda"), 0.94)),
            ),
            min_sigma_annual=max(
                1e-6,
                _coerce_float(primary_probability_raw.get("min_sigma_annual"), 0.01),
            ),
            max_sigma_annual=max(
                1e-6,
                _coerce_float(primary_probability_raw.get("max_sigma_annual"), 5.0),
            ),
            seconds_per_year=max(
                1.0,
                _coerce_float(primary_probability_raw.get("seconds_per_year"), 365.0 * 24.0 * 3600.0),
            ),
            momentum_lookback=max(
                2,
                _coerce_int(primary_probability_raw.get("momentum_lookback"), 30),
            ),
            reversion_lookback=max(
                2,
                _coerce_int(primary_probability_raw.get("reversion_lookback"), 60),
            ),
            logit_momentum_weight=_coerce_float(
                primary_probability_raw.get("logit_momentum_weight"),
                150.0,
            ),
            logit_reversion_weight=_coerce_float(
                primary_probability_raw.get("logit_reversion_weight"),
                80.0,
            ),
            near_expiry_guard_sec=max(
                0.0,
                _coerce_float(primary_probability_raw.get("near_expiry_guard_sec"), 5.0),
            ),
            direction_threshold=max(
                0.50,
                min(0.99, _coerce_float(primary_probability_raw.get("direction_threshold"), 0.60)),
            ),
            dead_zone=max(
                0.0,
                min(0.49, _coerce_float(primary_probability_raw.get("dead_zone"), 0.10)),
            ),
            sigma_multiplier=max(
                0.0,
                _coerce_float(primary_probability_raw.get("sigma_multiplier"), 2.0),
            ),
            min_edge_pp=max(
                0.0,
                min(1.0, _coerce_float(primary_probability_raw.get("min_edge_pp"), 0.10)),
            ),
            min_margin_pp=max(
                0.0,
                min(1.0, _coerce_float(primary_probability_raw.get("min_margin_pp"), 0.15)),
            ),
            min_ev_threshold=max(
                0.0,
                _coerce_float(primary_probability_raw.get("min_ev_threshold"), 0.05),
            ),
            fallback_to_brownian=_coerce_bool(primary_probability_raw.get("fallback_to_brownian", True), True),
            fallback_to_ml=_coerce_bool(primary_probability_raw.get("fallback_to_ml", True), True),
            require_confirmation=_coerce_bool(primary_probability_raw.get("require_confirmation", False), False),
            confirmation_max_divergence_pp=max(
                0.0,
                min(
                    1.0,
                    _coerce_float(primary_probability_raw.get("confirmation_max_divergence_pp"), 0.25),
                ),
            ),
        )
        if primary_probability.max_sigma_annual < primary_probability.min_sigma_annual:
            primary_probability.max_sigma_annual = primary_probability.min_sigma_annual
        nash_force_mode = str(nash_raw.get("force_mode", "")).strip().lower()
        if nash_force_mode not in {"limit_gtc", "market_like_fok"}:
            nash_force_mode = ""
        nash = NashConfig(
            enabled=_coerce_bool(nash_raw.get("enabled", True), True),
            maker_zone_min=max(0.0, min(1.0, _coerce_float(nash_raw.get("maker_zone_min"), 0.40))),
            maker_zone_max=max(0.0, min(1.0, _coerce_float(nash_raw.get("maker_zone_max"), 0.60))),
            force_mode=nash_force_mode or None,
        )
        if nash.maker_zone_min > nash.maker_zone_max:
            nash.maker_zone_min, nash.maker_zone_max = nash.maker_zone_max, nash.maker_zone_min
        bayesian_gate = BayesianGateConfig(
            enabled=_coerce_bool(bayesian_gate_raw.get("enabled", True), True),
            lr_market_consensus_support=max(
                0.01,
                _coerce_float(bayesian_gate_raw.get("lr_market_consensus_support"), 2.5),
            ),
            lr_market_consensus_against=max(
                0.01,
                _coerce_float(bayesian_gate_raw.get("lr_market_consensus_against"), 0.4),
            ),
            lr_volume_spike_support=max(
                0.01,
                _coerce_float(bayesian_gate_raw.get("lr_volume_spike_support"), 1.8),
            ),
            lr_volume_spike_against=max(
                0.01,
                _coerce_float(bayesian_gate_raw.get("lr_volume_spike_against"), 0.6),
            ),
            lr_rsi_alignment=max(0.01, _coerce_float(bayesian_gate_raw.get("lr_rsi_alignment"), 1.5)),
            lr_rsi_divergence=max(0.01, _coerce_float(bayesian_gate_raw.get("lr_rsi_divergence"), 0.7)),
            lr_orderbook_support=max(
                0.01,
                _coerce_float(bayesian_gate_raw.get("lr_orderbook_support"), 1.6),
            ),
            lr_orderbook_against=max(
                0.01,
                _coerce_float(bayesian_gate_raw.get("lr_orderbook_against"), 0.65),
            ),
            lr_tick_velocity_support=max(
                0.01,
                _coerce_float(bayesian_gate_raw.get("lr_tick_velocity_support"), 1.5),
            ),
            lr_tick_velocity_against=max(
                0.01,
                _coerce_float(bayesian_gate_raw.get("lr_tick_velocity_against"), 0.70),
            ),
            lr_spot_poly_support=max(
                0.01,
                _coerce_float(bayesian_gate_raw.get("lr_spot_poly_support"), 1.4),
            ),
            lr_spot_poly_against=max(
                0.01,
                _coerce_float(bayesian_gate_raw.get("lr_spot_poly_against"), 0.75),
            ),
            lr_probability_spike_support=max(
                0.01,
                _coerce_float(bayesian_gate_raw.get("lr_probability_spike_support"), 1.2),
            ),
            lr_probability_spike_against=max(
                0.01,
                _coerce_float(bayesian_gate_raw.get("lr_probability_spike_against"), 0.80),
            ),
        )
        msl_mode = str(market_signal_layer_raw.get("mode", "shadow")).strip().lower()
        if msl_mode not in {"shadow", "confirm", "fusion"}:
            msl_mode = "shadow"
        msl_weights_raw = _as_mapping(market_signal_layer_raw.get("weights"))
        msl_weights = MarketSignalWeights(
            orderbook_imbalance=max(0.0, _coerce_float(msl_weights_raw.get("orderbook_imbalance"), 0.30)),
            tick_velocity=max(0.0, _coerce_float(msl_weights_raw.get("tick_velocity"), 0.25)),
            spot_poly_divergence=max(0.0, _coerce_float(msl_weights_raw.get("spot_poly_divergence"), 0.18)),
            probability_spike=max(0.0, _coerce_float(msl_weights_raw.get("probability_spike"), 0.12)),
            deribit_pcr=max(0.0, _coerce_float(msl_weights_raw.get("deribit_pcr"), 0.10)),
            fear_greed=max(0.0, _coerce_float(msl_weights_raw.get("fear_greed"), 0.05)),
        )
        orderbook_raw = _as_mapping(market_signal_layer_raw.get("orderbook"))
        orderbook = OrderBookSignalConfig(
            enabled=_coerce_bool(orderbook_raw.get("enabled", True), True),
            imbalance_threshold=max(0.01, _coerce_float(orderbook_raw.get("imbalance_threshold"), 0.30)),
            wall_threshold=max(0.0, min(1.0, _coerce_float(orderbook_raw.get("wall_threshold"), 0.20))),
            min_book_volume_usdc=max(0.0, _coerce_float(orderbook_raw.get("min_book_volume_usdc"), 50.0)),
            top_levels=max(1, _coerce_int(orderbook_raw.get("top_levels"), 10)),
            cache_seconds=max(0.5, _coerce_float(orderbook_raw.get("cache_seconds"), 3.0)),
            timeout_seconds=max(0.5, _coerce_float(orderbook_raw.get("timeout_seconds"), 3.0)),
        )
        tick_velocity_raw = _as_mapping(market_signal_layer_raw.get("tick_velocity"))
        tick_velocity = TickVelocitySignalConfig(
            enabled=_coerce_bool(tick_velocity_raw.get("enabled", True), True),
            sample_window_seconds=max(30.0, _coerce_float(tick_velocity_raw.get("sample_window_seconds"), 120.0)),
            velocity_threshold_60s=max(0.001, _coerce_float(tick_velocity_raw.get("velocity_threshold_60s"), 0.015)),
            velocity_threshold_30s=max(0.001, _coerce_float(tick_velocity_raw.get("velocity_threshold_30s"), 0.010)),
            min_samples=max(3, _coerce_int(tick_velocity_raw.get("min_samples"), 3)),
            max_target_time_error_seconds=max(
                1.0,
                _coerce_float(tick_velocity_raw.get("max_target_time_error_seconds"), 20.0),
            ),
        )
        probability_spike_raw = _as_mapping(market_signal_layer_raw.get("probability_spike"))
        probability_spike = ProbabilitySpikeSignalConfig(
            enabled=_coerce_bool(probability_spike_raw.get("enabled", True), True),
            ma_lookback_samples=max(5, _coerce_int(probability_spike_raw.get("ma_lookback_samples"), 20)),
            deviation_threshold=max(0.005, _coerce_float(probability_spike_raw.get("deviation_threshold"), 0.05)),
            velocity_threshold=max(0.005, _coerce_float(probability_spike_raw.get("velocity_threshold"), 0.03)),
            min_confidence=max(0.0, min(1.0, _coerce_float(probability_spike_raw.get("min_confidence"), 0.55))),
        )
        spot_poly_divergence_raw = _as_mapping(market_signal_layer_raw.get("spot_poly_divergence"))
        spot_poly_divergence = SpotPolyDivergenceSignalConfig(
            enabled=_coerce_bool(spot_poly_divergence_raw.get("enabled", True), True),
            momentum_threshold=max(0.0001, _coerce_float(spot_poly_divergence_raw.get("momentum_threshold"), 0.003)),
            high_prob_threshold=max(0.51, min(1.0, _coerce_float(spot_poly_divergence_raw.get("high_prob_threshold"), 0.68))),
            low_prob_threshold=max(0.0, min(0.49, _coerce_float(spot_poly_divergence_raw.get("low_prob_threshold"), 0.32))),
            neutral_min=max(0.0, min(1.0, _coerce_float(spot_poly_divergence_raw.get("neutral_min"), 0.35))),
            neutral_max=max(0.0, min(1.0, _coerce_float(spot_poly_divergence_raw.get("neutral_max"), 0.65))),
            min_confidence=max(0.0, min(1.0, _coerce_float(spot_poly_divergence_raw.get("min_confidence"), 0.55))),
        )
        deribit_pcr_raw = _as_mapping(market_signal_layer_raw.get("deribit_pcr"))
        deribit_pcr = DeribitPCRSignalConfig(
            enabled=_coerce_bool(deribit_pcr_raw.get("enabled", False), False),
            cache_seconds=max(10.0, _coerce_float(deribit_pcr_raw.get("cache_seconds"), 300.0)),
            max_days_to_expiry=max(1, _coerce_int(deribit_pcr_raw.get("max_days_to_expiry"), 2)),
            bullish_pcr_threshold=max(0.1, _coerce_float(deribit_pcr_raw.get("bullish_pcr_threshold"), 1.20)),
            bearish_pcr_threshold=max(0.1, _coerce_float(deribit_pcr_raw.get("bearish_pcr_threshold"), 0.70)),
            min_open_interest=max(0.0, _coerce_float(deribit_pcr_raw.get("min_open_interest"), 100.0)),
            min_confidence=max(0.0, min(1.0, _coerce_float(deribit_pcr_raw.get("min_confidence"), 0.55))),
        )
        fear_greed_raw = _as_mapping(market_signal_layer_raw.get("fear_greed"))
        fear_greed = FearGreedSignalConfig(
            enabled=_coerce_bool(fear_greed_raw.get("enabled", False), False),
            cache_seconds=max(60.0, _coerce_float(fear_greed_raw.get("cache_seconds"), 900.0)),
            extreme_fear_threshold=max(0.0, min(100.0, _coerce_float(fear_greed_raw.get("extreme_fear_threshold"), 25.0))),
            extreme_greed_threshold=max(0.0, min(100.0, _coerce_float(fear_greed_raw.get("extreme_greed_threshold"), 75.0))),
            min_confidence=max(0.0, min(1.0, _coerce_float(fear_greed_raw.get("min_confidence"), 0.50))),
        )
        market_signal_layer = MarketSignalLayerConfig(
            enabled=_coerce_bool(market_signal_layer_raw.get("enabled", True), True),
            mode=cast(Literal["shadow", "confirm", "fusion"], msl_mode),
            min_fusion_score=max(0.0, min(100.0, _coerce_float(market_signal_layer_raw.get("min_fusion_score"), 60.0))),
            min_fusion_confidence=max(0.0, min(1.0, _coerce_float(market_signal_layer_raw.get("min_fusion_confidence"), 0.55))),
            block_on_strong_opposition=_coerce_bool(market_signal_layer_raw.get("block_on_strong_opposition"), True),
            allow_neutral_to_signal=_coerce_bool(market_signal_layer_raw.get("allow_neutral_to_signal"), False),
            allow_override_primary_probability=_coerce_bool(
                market_signal_layer_raw.get("allow_override_primary_probability"), False,
            ),
            weights=msl_weights,
            orderbook=orderbook,
            tick_velocity=tick_velocity,
            probability_spike=probability_spike,
            spot_poly_divergence=spot_poly_divergence,
            deribit_pcr=deribit_pcr,
            fear_greed=fear_greed,
        )
        realtime_feed = RealtimeFeedConfig(
            enabled=_coerce_bool(realtime_feed_raw.get("enabled", False), False),
            ws_url=str(realtime_feed_raw.get("ws_url", "wss://ws-subscriptions-clob.polymarket.com/ws/market")),
            clob_base_url=str(realtime_feed_raw.get("clob_base_url", "https://clob.polymarket.com")).strip()
            or "https://clob.polymarket.com",
            rest_timeout_sec=max(0.2, _coerce_float(realtime_feed_raw.get("rest_timeout_sec"), 2.0)),
            max_reconnect_attempts=max(1, _coerce_int(realtime_feed_raw.get("max_reconnect_attempts"), 3)),
            stale_after_sec=max(1.0, _coerce_float(realtime_feed_raw.get("stale_after_sec"), 5.0)),
            subscribe_batch_delay_ms=max(1, _coerce_int(realtime_feed_raw.get("subscribe_batch_delay_ms"), 20)),
        )
        pair_accumulator = PairAccumulatorConfig(
            enabled=_coerce_bool(pair_accumulator_raw.get("enabled", False), False),
            max_pair_cost=max(0.0, min(1.0, _coerce_float(pair_accumulator_raw.get("max_pair_cost"), 0.975))),
            min_improvement=max(0.0, _coerce_float(pair_accumulator_raw.get("min_improvement"), 0.001)),
            balance_ratio_threshold=max(1.0, _coerce_float(pair_accumulator_raw.get("balance_ratio_threshold"), 1.30)),
            max_position_usdc=max(1.0, _coerce_float(pair_accumulator_raw.get("max_position_usdc"), 500.0)),
            kill_switch_minutes=max(1, _coerce_int(pair_accumulator_raw.get("kill_switch_minutes"), 15)),
            trend_filter_enabled=_coerce_bool(pair_accumulator_raw.get("trend_filter_enabled", True), True),
        )
        smart_ape_mode = str(smart_ape_raw.get("mode", "shadow")).strip().lower()
        if smart_ape_mode not in {"shadow", "confirm", "active"}:
            smart_ape_mode = "shadow"
        smart_ape = SmartApeConfig(
            enabled=_coerce_bool(smart_ape_raw.get("enabled", False), False),
            mode=cast(Literal["shadow", "confirm", "active"], smart_ape_mode),
            window_minutes=max(1, _coerce_int(smart_ape_raw.get("window_minutes"), 2)),
            min_payout_ratio=max(1.0, _coerce_float(smart_ape_raw.get("min_payout_ratio"), 1.50)),
            max_position_usdc=max(1.0, _coerce_float(smart_ape_raw.get("max_position_usdc"), 200.0)),
            asymmetry_cap=max(1.0, _coerce_float(smart_ape_raw.get("asymmetry_cap"), 1.50)),
            require_primary_confirmation=_coerce_bool(smart_ape_raw.get("require_primary_confirmation", True), True),
        )
        adaptive_optimizer_mode = str(adaptive_optimizer_raw.get("mode", "shadow")).strip().lower()
        if adaptive_optimizer_mode not in {"shadow", "semi_auto", "full_auto"}:
            adaptive_optimizer_mode = "shadow"
        adaptive_optimizer = AdaptiveOptimizerConfig(
            enabled=_coerce_bool(adaptive_optimizer_raw.get("enabled", False), False),
            mode=cast(Literal["shadow", "semi_auto", "full_auto"], adaptive_optimizer_mode),
            interval_seconds=max(5.0, _coerce_float(adaptive_optimizer_raw.get("interval_seconds"), 30.0)),
            max_param_change_pct=max(1.0, _coerce_float(adaptive_optimizer_raw.get("max_param_change_pct"), 10.0)),
        )
        historical_kelly = HistoricalKellyConfig(
            enabled=_coerce_bool(historical_kelly_raw.get("enabled", False), False),
            min_sample_size=max(2, _coerce_int(historical_kelly_raw.get("min_sample_size"), 10)),
            lookback_trades=max(10, _coerce_int(historical_kelly_raw.get("lookback_trades"), 50)),
            max_size_multiplier=max(1.0, _coerce_float(historical_kelly_raw.get("max_size_multiplier"), 2.0)),
            min_edge=max(0.0, _coerce_float(historical_kelly_raw.get("min_edge"), 0.02)),
        )
        resilience = ResilienceConfig(
            enabled=_coerce_bool(resilience_raw.get("enabled", False), False),
            max_order_usdc=max(1.0, _coerce_float(resilience_raw.get("max_order_usdc"), 500.0)),
            min_order_usdc=max(0.0, _coerce_float(resilience_raw.get("min_order_usdc"), 1.0)),
            max_slippage_pct=max(0.0, _coerce_float(resilience_raw.get("max_slippage_pct"), 2.0)),
            max_position_usdc=max(1.0, _coerce_float(resilience_raw.get("max_position_usdc"), 1000.0)),
            circuit_failure_threshold=max(1, _coerce_int(resilience_raw.get("circuit_failure_threshold"), 5)),
            circuit_success_threshold=max(1, _coerce_int(resilience_raw.get("circuit_success_threshold"), 2)),
            circuit_timeout_sec=max(1.0, _coerce_float(resilience_raw.get("circuit_timeout_sec"), 30.0)),
        )
        parallax_window = ParallaxWindowConfig(
            enabled=_coerce_bool(parallax_window_raw.get("enabled", False), False),
            market_window_seconds=max(60, _coerce_int(parallax_window_raw.get("market_window_seconds"), 300)),
            fetch_before_open_sec=max(0, _coerce_int(parallax_window_raw.get("fetch_before_open_sec"), 30)),
            start_after_open_sec=max(0, _coerce_int(parallax_window_raw.get("start_after_open_sec"), 2)),
            stop_buying_before_close_sec=max(
                0,
                _coerce_int(parallax_window_raw.get("stop_buying_before_close_sec"), 15),
            ),
        )
        parallax_arb_mode = str(parallax_arb_raw.get("mode", "shadow")).strip().lower()
        if parallax_arb_mode not in {"shadow", "taker", "ladder"}:
            parallax_arb_mode = "shadow"
        parallax_arb = ParallaxArbConfig(
            enabled=_coerce_bool(parallax_arb_raw.get("enabled", False), False),
            mode=cast(Literal["shadow", "taker", "ladder"], parallax_arb_mode),
            target_edge=max(0.0, _coerce_float(parallax_arb_raw.get("target_edge"), 0.02)),
            max_spend_per_market_usdc=max(
                0.0,
                _coerce_float(parallax_arb_raw.get("max_spend_per_market_usdc"), 25.0),
            ),
            max_taker_fill_usdc=max(0.0, _coerce_float(parallax_arb_raw.get("max_taker_fill_usdc"), 5.0)),
            max_loss_per_hour_usdc=max(0.0, _coerce_float(parallax_arb_raw.get("max_loss_per_hour_usdc"), 100.0)),
            max_inventory_imbalance_usdc=max(
                0.0,
                _coerce_float(parallax_arb_raw.get("max_inventory_imbalance_usdc"), 10.0),
            ),
            combined_ask_stop=max(0.0, _coerce_float(parallax_arb_raw.get("combined_ask_stop"), 1.02)),
            ladder_levels=_coerce_float_list(parallax_arb_raw.get("ladder_levels"), [0.45, 0.48, 0.50, 0.52, 0.55]),
            ladder_size_per_level_usdc=max(
                0.0,
                _coerce_float(parallax_arb_raw.get("ladder_size_per_level_usdc"), 1.0),
            ),
        )
        copy_trade_targets_raw = parallax_copy_trade_raw.get("targets")
        copy_trade_targets = tuple(
            str(item).strip()
            for item in copy_trade_targets_raw
            if str(item).strip()
        ) if isinstance(copy_trade_targets_raw, list) else ()
        parallax_copy_trade = ParallaxCopyTradeConfig(
            enabled=_coerce_bool(parallax_copy_trade_raw.get("enabled", False), False),
            targets=copy_trade_targets,
            poll_ms=max(100, _coerce_int(parallax_copy_trade_raw.get("poll_ms"), 1000)),
            dedup_cache_size=max(100, _coerce_int(parallax_copy_trade_raw.get("dedup_cache_size"), 5000)),
            size_mode=cast(
                Literal["fixed", "ratio", "mirror"],
                str(parallax_copy_trade_raw.get("size_mode", "fixed")).strip().lower()
                if str(parallax_copy_trade_raw.get("size_mode", "fixed")).strip().lower() in {"fixed", "ratio", "mirror"}
                else "fixed",
            ),
            fixed_usdc=max(0.0, _coerce_float(parallax_copy_trade_raw.get("fixed_usdc"), 1.0)),
            ratio=max(0.0, _coerce_float(parallax_copy_trade_raw.get("ratio"), 0.10)),
            max_usdc_per_trade=max(0.0, _coerce_float(parallax_copy_trade_raw.get("max_usdc_per_trade"), 5.0)),
            max_usdc_per_market=max(0.0, _coerce_float(parallax_copy_trade_raw.get("max_usdc_per_market"), 20.0)),
            max_usdc_per_hour=max(0.0, _coerce_float(parallax_copy_trade_raw.get("max_usdc_per_hour"), 50.0)),
            max_usdc_total=max(0.0, _coerce_float(parallax_copy_trade_raw.get("max_usdc_total"), 100.0)),
            max_slippage=max(0.0, _coerce_float(parallax_copy_trade_raw.get("max_slippage"), 0.03)),
            min_price=max(0.0, _coerce_float(parallax_copy_trade_raw.get("min_price"), 0.02)),
            max_price=max(0.0, _coerce_float(parallax_copy_trade_raw.get("max_price"), 0.97)),
            stale_ms=max(0, _coerce_int(parallax_copy_trade_raw.get("stale_ms"), 8000)),
            dry_run=_coerce_bool(parallax_copy_trade_raw.get("dry_run", True), True),
        )
        parallax_settlement = ParallaxSettlementConfig(
            enabled=_coerce_bool(parallax_settlement_raw.get("enabled", False), False),
            merge_enabled=_coerce_bool(parallax_settlement_raw.get("merge_enabled", False), False),
            redeem_enabled=_coerce_bool(parallax_settlement_raw.get("redeem_enabled", False), False),
            merge_threshold_usdc=max(
                0.0,
                _coerce_float(parallax_settlement_raw.get("merge_threshold_usdc"), 15.0),
            ),
            redeem_delay_after_close_sec=max(
                0,
                _coerce_int(parallax_settlement_raw.get("redeem_delay_after_close_sec"), 320),
            ),
        )
        parallax = ParallaxConfig(
            window=parallax_window,
            arb=parallax_arb,
            copy_trade=parallax_copy_trade,
            settlement=parallax_settlement,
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
            ev_gate=ev_gate,
            longshot=longshot,
            arb=arb,
            dca=dca,
            brownian_gate=brownian_gate,
            primary_probability=primary_probability,
            nash=nash,
            bayesian_gate=bayesian_gate,
            market_signal_layer=market_signal_layer,
            realtime_feed=realtime_feed,
            pair_accumulator=pair_accumulator,
            smart_ape=smart_ape,
            adaptive_optimizer=adaptive_optimizer,
            historical_kelly=historical_kelly,
            resilience=resilience,
            parallax=parallax,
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
                "low_balance_threshold_usdc": self.sizing.low_balance_threshold_usdc,
                "low_balance_fixed_usdc": self.sizing.low_balance_fixed_usdc,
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
            "ev_gate": {
                "enabled": self.ev_gate.enabled,
                "min_ev_threshold": self.ev_gate.min_ev_threshold,
            },
            "longshot": {
                "enabled": self.longshot.enabled,
                "longshot_max_price": self.longshot.longshot_max_price,
                "nearcertainty_min_price": self.longshot.nearcertainty_min_price,
            },
            "arb": {
                "enabled": self.arb.enabled,
                "max_combined_price": self.arb.max_combined_price,
                "min_edge_usdc": self.arb.min_edge_usdc,
            },
            "dca": {
                "enabled": self.dca.enabled,
                "entry_price_threshold": self.dca.entry_price_threshold,
                "max_entries": self.dca.max_entries,
                "max_avg_cost": self.dca.max_avg_cost,
            },
            "brownian_gate": {
                "enabled": self.brownian_gate.enabled,
                "min_bm_probability": self.brownian_gate.min_bm_probability,
                "margin_of_safety": self.brownian_gate.margin_of_safety,
                "min_btc_delta_pct": self.brownian_gate.min_btc_delta_pct,
                "realized_vol_window": self.brownian_gate.realized_vol_window,
                "reference_vol": self.brownian_gate.reference_vol,
            },
            "primary_probability": {
                "enabled": self.primary_probability.enabled,
                "price_source": self.primary_probability.price_source,
                "strike_source": self.primary_probability.strike_source,
                "max_stale_price_sec": self.primary_probability.max_stale_price_sec,
                "min_observations": self.primary_probability.min_observations,
                "ewma_lambda": self.primary_probability.ewma_lambda,
                "min_sigma_annual": self.primary_probability.min_sigma_annual,
                "max_sigma_annual": self.primary_probability.max_sigma_annual,
                "seconds_per_year": self.primary_probability.seconds_per_year,
                "momentum_lookback": self.primary_probability.momentum_lookback,
                "reversion_lookback": self.primary_probability.reversion_lookback,
                "logit_momentum_weight": self.primary_probability.logit_momentum_weight,
                "logit_reversion_weight": self.primary_probability.logit_reversion_weight,
                "near_expiry_guard_sec": self.primary_probability.near_expiry_guard_sec,
                "direction_threshold": self.primary_probability.direction_threshold,
                "dead_zone": self.primary_probability.dead_zone,
                "sigma_multiplier": self.primary_probability.sigma_multiplier,
                "min_edge_pp": self.primary_probability.min_edge_pp,
                "min_margin_pp": self.primary_probability.min_margin_pp,
                "min_ev_threshold": self.primary_probability.min_ev_threshold,
                "fallback_to_brownian": self.primary_probability.fallback_to_brownian,
                "fallback_to_ml": self.primary_probability.fallback_to_ml,
                "require_confirmation": self.primary_probability.require_confirmation,
                "confirmation_max_divergence_pp": self.primary_probability.confirmation_max_divergence_pp,
            },
            "nash": {
                "enabled": self.nash.enabled,
                "maker_zone_min": self.nash.maker_zone_min,
                "maker_zone_max": self.nash.maker_zone_max,
                "force_mode": self.nash.force_mode,
            },
            "bayesian_gate": {
                "enabled": self.bayesian_gate.enabled,
                "lr_market_consensus_support": self.bayesian_gate.lr_market_consensus_support,
                "lr_market_consensus_against": self.bayesian_gate.lr_market_consensus_against,
                "lr_volume_spike_support": self.bayesian_gate.lr_volume_spike_support,
                "lr_volume_spike_against": self.bayesian_gate.lr_volume_spike_against,
                "lr_rsi_alignment": self.bayesian_gate.lr_rsi_alignment,
                "lr_rsi_divergence": self.bayesian_gate.lr_rsi_divergence,
                "lr_orderbook_support": self.bayesian_gate.lr_orderbook_support,
                "lr_orderbook_against": self.bayesian_gate.lr_orderbook_against,
                "lr_tick_velocity_support": self.bayesian_gate.lr_tick_velocity_support,
                "lr_tick_velocity_against": self.bayesian_gate.lr_tick_velocity_against,
                "lr_spot_poly_support": self.bayesian_gate.lr_spot_poly_support,
                "lr_spot_poly_against": self.bayesian_gate.lr_spot_poly_against,
                "lr_probability_spike_support": self.bayesian_gate.lr_probability_spike_support,
                "lr_probability_spike_against": self.bayesian_gate.lr_probability_spike_against,
            },
            "market_signal_layer": {
                "enabled": self.market_signal_layer.enabled,
                "mode": self.market_signal_layer.mode,
                "min_fusion_score": self.market_signal_layer.min_fusion_score,
                "min_fusion_confidence": self.market_signal_layer.min_fusion_confidence,
                "block_on_strong_opposition": self.market_signal_layer.block_on_strong_opposition,
                "allow_neutral_to_signal": self.market_signal_layer.allow_neutral_to_signal,
                "allow_override_primary_probability": self.market_signal_layer.allow_override_primary_probability,
                "weights": {
                    "orderbook_imbalance": self.market_signal_layer.weights.orderbook_imbalance,
                    "tick_velocity": self.market_signal_layer.weights.tick_velocity,
                    "spot_poly_divergence": self.market_signal_layer.weights.spot_poly_divergence,
                    "probability_spike": self.market_signal_layer.weights.probability_spike,
                    "deribit_pcr": self.market_signal_layer.weights.deribit_pcr,
                    "fear_greed": self.market_signal_layer.weights.fear_greed,
                },
                "orderbook": {
                    "enabled": self.market_signal_layer.orderbook.enabled,
                    "imbalance_threshold": self.market_signal_layer.orderbook.imbalance_threshold,
                    "wall_threshold": self.market_signal_layer.orderbook.wall_threshold,
                    "min_book_volume_usdc": self.market_signal_layer.orderbook.min_book_volume_usdc,
                    "top_levels": self.market_signal_layer.orderbook.top_levels,
                    "cache_seconds": self.market_signal_layer.orderbook.cache_seconds,
                    "timeout_seconds": self.market_signal_layer.orderbook.timeout_seconds,
                },
                "tick_velocity": {
                    "enabled": self.market_signal_layer.tick_velocity.enabled,
                    "sample_window_seconds": self.market_signal_layer.tick_velocity.sample_window_seconds,
                    "velocity_threshold_60s": self.market_signal_layer.tick_velocity.velocity_threshold_60s,
                    "velocity_threshold_30s": self.market_signal_layer.tick_velocity.velocity_threshold_30s,
                    "min_samples": self.market_signal_layer.tick_velocity.min_samples,
                    "max_target_time_error_seconds": self.market_signal_layer.tick_velocity.max_target_time_error_seconds,
                },
                "probability_spike": {
                    "enabled": self.market_signal_layer.probability_spike.enabled,
                    "ma_lookback_samples": self.market_signal_layer.probability_spike.ma_lookback_samples,
                    "deviation_threshold": self.market_signal_layer.probability_spike.deviation_threshold,
                    "velocity_threshold": self.market_signal_layer.probability_spike.velocity_threshold,
                    "min_confidence": self.market_signal_layer.probability_spike.min_confidence,
                },
                "spot_poly_divergence": {
                    "enabled": self.market_signal_layer.spot_poly_divergence.enabled,
                    "momentum_threshold": self.market_signal_layer.spot_poly_divergence.momentum_threshold,
                    "high_prob_threshold": self.market_signal_layer.spot_poly_divergence.high_prob_threshold,
                    "low_prob_threshold": self.market_signal_layer.spot_poly_divergence.low_prob_threshold,
                    "neutral_min": self.market_signal_layer.spot_poly_divergence.neutral_min,
                    "neutral_max": self.market_signal_layer.spot_poly_divergence.neutral_max,
                    "min_confidence": self.market_signal_layer.spot_poly_divergence.min_confidence,
                },
                "deribit_pcr": {
                    "enabled": self.market_signal_layer.deribit_pcr.enabled,
                    "cache_seconds": self.market_signal_layer.deribit_pcr.cache_seconds,
                    "max_days_to_expiry": self.market_signal_layer.deribit_pcr.max_days_to_expiry,
                    "bullish_pcr_threshold": self.market_signal_layer.deribit_pcr.bullish_pcr_threshold,
                    "bearish_pcr_threshold": self.market_signal_layer.deribit_pcr.bearish_pcr_threshold,
                    "min_open_interest": self.market_signal_layer.deribit_pcr.min_open_interest,
                    "min_confidence": self.market_signal_layer.deribit_pcr.min_confidence,
                },
                "fear_greed": {
                    "enabled": self.market_signal_layer.fear_greed.enabled,
                    "cache_seconds": self.market_signal_layer.fear_greed.cache_seconds,
                    "extreme_fear_threshold": self.market_signal_layer.fear_greed.extreme_fear_threshold,
                    "extreme_greed_threshold": self.market_signal_layer.fear_greed.extreme_greed_threshold,
                    "min_confidence": self.market_signal_layer.fear_greed.min_confidence,
                },
            },
            "realtime_feed": {
                "enabled": self.realtime_feed.enabled,
                "ws_url": self.realtime_feed.ws_url,
                "clob_base_url": self.realtime_feed.clob_base_url,
                "rest_timeout_sec": self.realtime_feed.rest_timeout_sec,
                "max_reconnect_attempts": self.realtime_feed.max_reconnect_attempts,
                "stale_after_sec": self.realtime_feed.stale_after_sec,
                "subscribe_batch_delay_ms": self.realtime_feed.subscribe_batch_delay_ms,
            },
            "pair_accumulator": {
                "enabled": self.pair_accumulator.enabled,
                "max_pair_cost": self.pair_accumulator.max_pair_cost,
                "min_improvement": self.pair_accumulator.min_improvement,
                "balance_ratio_threshold": self.pair_accumulator.balance_ratio_threshold,
                "max_position_usdc": self.pair_accumulator.max_position_usdc,
                "kill_switch_minutes": self.pair_accumulator.kill_switch_minutes,
                "trend_filter_enabled": self.pair_accumulator.trend_filter_enabled,
            },
            "smart_ape": {
                "enabled": self.smart_ape.enabled,
                "mode": self.smart_ape.mode,
                "window_minutes": self.smart_ape.window_minutes,
                "min_payout_ratio": self.smart_ape.min_payout_ratio,
                "max_position_usdc": self.smart_ape.max_position_usdc,
                "asymmetry_cap": self.smart_ape.asymmetry_cap,
                "require_primary_confirmation": self.smart_ape.require_primary_confirmation,
            },
            "adaptive_optimizer": {
                "enabled": self.adaptive_optimizer.enabled,
                "mode": self.adaptive_optimizer.mode,
                "interval_seconds": self.adaptive_optimizer.interval_seconds,
                "max_param_change_pct": self.adaptive_optimizer.max_param_change_pct,
            },
            "historical_kelly": {
                "enabled": self.historical_kelly.enabled,
                "min_sample_size": self.historical_kelly.min_sample_size,
                "lookback_trades": self.historical_kelly.lookback_trades,
                "max_size_multiplier": self.historical_kelly.max_size_multiplier,
                "min_edge": self.historical_kelly.min_edge,
            },
            "resilience": {
                "enabled": self.resilience.enabled,
                "max_order_usdc": self.resilience.max_order_usdc,
                "min_order_usdc": self.resilience.min_order_usdc,
                "max_slippage_pct": self.resilience.max_slippage_pct,
                "max_position_usdc": self.resilience.max_position_usdc,
                "circuit_failure_threshold": self.resilience.circuit_failure_threshold,
                "circuit_success_threshold": self.resilience.circuit_success_threshold,
                "circuit_timeout_sec": self.resilience.circuit_timeout_sec,
            },
            "parallax": {
                "window": {
                    "enabled": self.parallax.window.enabled,
                    "market_window_seconds": self.parallax.window.market_window_seconds,
                    "fetch_before_open_sec": self.parallax.window.fetch_before_open_sec,
                    "start_after_open_sec": self.parallax.window.start_after_open_sec,
                    "stop_buying_before_close_sec": self.parallax.window.stop_buying_before_close_sec,
                },
                "arb": {
                    "enabled": self.parallax.arb.enabled,
                    "mode": self.parallax.arb.mode,
                    "target_edge": self.parallax.arb.target_edge,
                    "max_spend_per_market_usdc": self.parallax.arb.max_spend_per_market_usdc,
                    "max_taker_fill_usdc": self.parallax.arb.max_taker_fill_usdc,
                    "max_loss_per_hour_usdc": self.parallax.arb.max_loss_per_hour_usdc,
                    "max_inventory_imbalance_usdc": self.parallax.arb.max_inventory_imbalance_usdc,
                    "combined_ask_stop": self.parallax.arb.combined_ask_stop,
                    "ladder_levels": list(self.parallax.arb.ladder_levels),
                    "ladder_size_per_level_usdc": self.parallax.arb.ladder_size_per_level_usdc,
                },
                "copy_trade": {
                    "enabled": self.parallax.copy_trade.enabled,
                    "targets": list(self.parallax.copy_trade.targets),
                    "poll_ms": self.parallax.copy_trade.poll_ms,
                    "dedup_cache_size": self.parallax.copy_trade.dedup_cache_size,
                    "size_mode": self.parallax.copy_trade.size_mode,
                    "fixed_usdc": self.parallax.copy_trade.fixed_usdc,
                    "ratio": self.parallax.copy_trade.ratio,
                    "max_usdc_per_trade": self.parallax.copy_trade.max_usdc_per_trade,
                    "max_usdc_per_market": self.parallax.copy_trade.max_usdc_per_market,
                    "max_usdc_per_hour": self.parallax.copy_trade.max_usdc_per_hour,
                    "max_usdc_total": self.parallax.copy_trade.max_usdc_total,
                    "max_slippage": self.parallax.copy_trade.max_slippage,
                    "min_price": self.parallax.copy_trade.min_price,
                    "max_price": self.parallax.copy_trade.max_price,
                    "stale_ms": self.parallax.copy_trade.stale_ms,
                    "dry_run": self.parallax.copy_trade.dry_run,
                },
                "settlement": {
                    "enabled": self.parallax.settlement.enabled,
                    "merge_enabled": self.parallax.settlement.merge_enabled,
                    "redeem_enabled": self.parallax.settlement.redeem_enabled,
                    "merge_threshold_usdc": self.parallax.settlement.merge_threshold_usdc,
                    "redeem_delay_after_close_sec": self.parallax.settlement.redeem_delay_after_close_sec,
                },
            },
        }


@dataclass(slots=True)
class SignalResult:
    direction: Literal["UP", "DOWN", "NEUTRAL"]
    score: int
    breakdown: dict[str, Any]
    timestamp: datetime
