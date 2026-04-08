from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping


@dataclass(frozen=True, slots=True)
class HedgeHybridConfig:
    feature_flag: bool
    debug_dual_values: bool
    ev_weight: float
    hrs_weight: float
    mc_weight: float
    execute_threshold: float
    strong_threshold: float
    ev_sigmoid_k: float
    delta_cap_min: float
    delta_cap_max: float


@dataclass(frozen=True, slots=True)
class HedgeSizingAggressiveConfig:
    base_tilt: float
    edge_multiplier: float
    tilt_min: float
    tilt_max: float


@dataclass(frozen=True, slots=True)
class HedgeSizingSafestestConfig:
    min_high_prob_weight: float
    max_high_prob_weight: float
    breakeven_tolerance_usdc: float


@dataclass(frozen=True, slots=True)
class HedgeSizingConfig:
    default_mode: str
    aggressive: HedgeSizingAggressiveConfig
    safestest: HedgeSizingSafestestConfig


@dataclass(frozen=True, slots=True)
class HedgeMonteCarloConfig:
    enabled: bool
    interactive_paths: int
    candidate_steps_per_side: int
    prob_sigma_min: float
    prob_sigma_hrs: float
    prob_sigma_drift: float
    slippage_multiplier_min: float
    slippage_multiplier_mode: float
    slippage_multiplier_max: float
    fee_jitter_pct: float
    mc_p50_sigmoid_k: float
    mc_cvar_sigmoid_k: float


@dataclass(frozen=True, slots=True)
class HedgeRuntimeConfig:
    hybrid: HedgeHybridConfig
    sizing: HedgeSizingConfig
    monte_carlo: HedgeMonteCarloConfig


def default_hedge_runtime_config_payload() -> dict[str, Any]:
    return {
        "hybrid": {
            "feature_flag": False,
            "debug_dual_values": False,
            "ev_weight": 0.70,
            "hrs_weight": 0.30,
            "mc_weight": 0.20,
            "execute_threshold": 0.48,
            "strong_threshold": 0.68,
            "ev_sigmoid_k": 20.0,
            "delta_cap_min": 0.03,
            "delta_cap_max": 0.15,
        },
        "sizing": {
            "default_mode": "balanced",
            "aggressive": {
                "base_tilt": 0.05,
                "edge_multiplier": 0.50,
                "tilt_min": 0.05,
                "tilt_max": 0.20,
            },
            "safestest": {
                "min_high_prob_weight": 0.50,
                "max_high_prob_weight": 0.95,
                "breakeven_tolerance_usdc": 0.25,
            },
        },
        "monte_carlo": {
            "enabled": True,
            "interactive_paths": 1000,
            "candidate_steps_per_side": 4,
            "prob_sigma_min": 0.01,
            "prob_sigma_hrs": 0.06,
            "prob_sigma_drift": 0.25,
            "slippage_multiplier_min": 0.50,
            "slippage_multiplier_mode": 1.00,
            "slippage_multiplier_max": 1.50,
            "fee_jitter_pct": 0.10,
            "mc_p50_sigmoid_k": 10.0,
            "mc_cvar_sigmoid_k": 10.0,
        },
    }


def build_hedge_runtime_config(raw_payload: Mapping[str, Any] | None) -> HedgeRuntimeConfig:
    defaults = default_hedge_runtime_config_payload()
    payload = dict(raw_payload or {})

    hybrid_payload = _merge_section(defaults["hybrid"], payload.get("hybrid"))
    sizing_payload = _merge_section(defaults["sizing"], payload.get("sizing"))
    mc_payload = _merge_section(defaults["monte_carlo"], payload.get("monte_carlo"))
    aggressive_payload = _merge_section(defaults["sizing"]["aggressive"], sizing_payload.get("aggressive"))
    safestest_payload = _merge_section(defaults["sizing"]["safestest"], sizing_payload.get("safestest"))

    hybrid = HedgeHybridConfig(
        feature_flag=bool(hybrid_payload["feature_flag"]),
        debug_dual_values=bool(hybrid_payload["debug_dual_values"]),
        ev_weight=_float(hybrid_payload["ev_weight"], minimum=0.0),
        hrs_weight=_float(hybrid_payload["hrs_weight"], minimum=0.0),
        mc_weight=_float(hybrid_payload["mc_weight"], minimum=0.0, maximum=1.0),
        execute_threshold=_float(hybrid_payload["execute_threshold"], minimum=0.0, maximum=1.0),
        strong_threshold=_float(hybrid_payload["strong_threshold"], minimum=0.0, maximum=1.0),
        ev_sigmoid_k=_float(hybrid_payload["ev_sigmoid_k"], minimum=0.01),
        delta_cap_min=_float(hybrid_payload["delta_cap_min"], minimum=0.0, maximum=1.0),
        delta_cap_max=_float(hybrid_payload["delta_cap_max"], minimum=0.0, maximum=1.0),
    )
    if hybrid.strong_threshold < hybrid.execute_threshold:
        raise ValueError("hedge.hybrid.strong_threshold must be >= execute_threshold")
    if hybrid.delta_cap_max < hybrid.delta_cap_min:
        raise ValueError("hedge.hybrid.delta_cap_max must be >= delta_cap_min")
    if (hybrid.ev_weight + hybrid.hrs_weight) <= 0.0:
        raise ValueError("hedge.hybrid ev_weight + hrs_weight must be > 0")

    aggressive = HedgeSizingAggressiveConfig(
        base_tilt=_float(aggressive_payload["base_tilt"], minimum=0.0, maximum=0.5),
        edge_multiplier=_float(aggressive_payload["edge_multiplier"], minimum=0.0),
        tilt_min=_float(aggressive_payload["tilt_min"], minimum=0.0, maximum=0.5),
        tilt_max=_float(aggressive_payload["tilt_max"], minimum=0.0, maximum=0.5),
    )
    if aggressive.tilt_max < aggressive.tilt_min:
        raise ValueError("hedge.sizing.aggressive.tilt_max must be >= tilt_min")

    safestest = HedgeSizingSafestestConfig(
        min_high_prob_weight=_float(safestest_payload["min_high_prob_weight"], minimum=0.5, maximum=1.0),
        max_high_prob_weight=_float(safestest_payload["max_high_prob_weight"], minimum=0.5, maximum=1.0),
        breakeven_tolerance_usdc=_float(safestest_payload["breakeven_tolerance_usdc"], minimum=0.0),
    )
    if safestest.max_high_prob_weight < safestest.min_high_prob_weight:
        raise ValueError("hedge.sizing.safestest.max_high_prob_weight must be >= min_high_prob_weight")

    default_mode = str(sizing_payload["default_mode"]).strip().lower()
    if default_mode not in {"balanced", "aggressive", "safestest"}:
        raise ValueError("hedge.sizing.default_mode must be balanced/aggressive/safestest")

    sizing = HedgeSizingConfig(
        default_mode=default_mode,
        aggressive=aggressive,
        safestest=safestest,
    )

    monte_carlo = HedgeMonteCarloConfig(
        enabled=bool(mc_payload["enabled"]),
        interactive_paths=_int(mc_payload["interactive_paths"], minimum=100),
        candidate_steps_per_side=_int(mc_payload["candidate_steps_per_side"], minimum=0),
        prob_sigma_min=_float(mc_payload["prob_sigma_min"], minimum=0.0, maximum=1.0),
        prob_sigma_hrs=_float(mc_payload["prob_sigma_hrs"], minimum=0.0, maximum=1.0),
        prob_sigma_drift=_float(mc_payload["prob_sigma_drift"], minimum=0.0, maximum=3.0),
        slippage_multiplier_min=_float(mc_payload["slippage_multiplier_min"], minimum=0.0),
        slippage_multiplier_mode=_float(mc_payload["slippage_multiplier_mode"], minimum=0.0),
        slippage_multiplier_max=_float(mc_payload["slippage_multiplier_max"], minimum=0.0),
        fee_jitter_pct=_float(mc_payload["fee_jitter_pct"], minimum=0.0, maximum=1.0),
        mc_p50_sigmoid_k=_float(mc_payload["mc_p50_sigmoid_k"], minimum=0.01),
        mc_cvar_sigmoid_k=_float(mc_payload["mc_cvar_sigmoid_k"], minimum=0.01),
    )
    if not (
        monte_carlo.slippage_multiplier_min
        <= monte_carlo.slippage_multiplier_mode
        <= monte_carlo.slippage_multiplier_max
    ):
        raise ValueError(
            "hedge.monte_carlo slippage multipliers must satisfy min <= mode <= max",
        )

    return HedgeRuntimeConfig(
        hybrid=hybrid,
        sizing=sizing,
        monte_carlo=monte_carlo,
    )


def _merge_section(defaults: Mapping[str, Any], override: Any) -> dict[str, Any]:
    merged = dict(defaults)
    if isinstance(override, Mapping):
        for key, value in override.items():
            merged[str(key)] = value
    return merged


def _float(raw: Any, *, minimum: float | None = None, maximum: float | None = None) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid float config value: {raw!r}") from exc
    if minimum is not None and value < minimum:
        raise ValueError(f"Config value {value} must be >= {minimum}")
    if maximum is not None and value > maximum:
        raise ValueError(f"Config value {value} must be <= {maximum}")
    return value


def _int(raw: Any, *, minimum: int | None = None, maximum: int | None = None) -> int:
    try:
        value = int(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid int config value: {raw!r}") from exc
    if minimum is not None and value < minimum:
        raise ValueError(f"Config value {value} must be >= {minimum}")
    if maximum is not None and value > maximum:
        raise ValueError(f"Config value {value} must be <= {maximum}")
    return value
