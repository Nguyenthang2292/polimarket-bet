from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Literal

ALLOWED_AGENTS = {"news_reader", "arbitrage", "sniper", "whale_hunter", "copycat"}
AGENT_FIELDS = {"enabled", "budget_limit", "interval_seconds"}
ENSEMBLE_FIELDS = {"size_multiplier", "min_consensus", "ensemble_budget"}
WALLET_COPY_SIZING_FIELDS = {"base_copy_ratio", "max_single_bet_usdc"}
ROOT_FIELDS = {"risk_profile", "fast_scan_enabled", "order_max_usdc"}
LIVE_TRADING_FIELDS = {
    "risk_profile",
    "fast_scan_enabled",
    "tp_pos_enabled",
    "order_max_usdc",
    "max_concurrent_live_orders",
}
FORBIDDEN_SEGMENTS = {"dry_run", "paper_mode"}
FORBIDDEN_ROOTS = {"tp_tiers", "hedge"}
BTC_AUTO_SIGNAL_FIELDS = {"poll_interval_sec", "score_threshold"}
BTC_AUTO_ENTRY_FIELDS = {"poly_ratio_min", "poly_ratio_max"}
BTC_AUTO_SIZING_FIELDS = {
    "fixed_amount_usdc",
    "max_single_bet_usdc",
    "low_balance_threshold_usdc",
    "low_balance_fixed_usdc",
}
BTC_AUTO_ML_FIELDS = {"enabled", "probability_threshold"}
BTC_AUTO_ML_AUTO_PIPELINE_FIELDS = {"enabled", "interval_hours"}
BTC_AUTO_STRATEGY_FIELDS: dict[str, set[str]] = {
    "vision_filter": {"enabled", "confidence_threshold"},
    "ev_gate": {"enabled", "min_ev_threshold"},
    "longshot": {"enabled", "longshot_max_price", "nearcertainty_min_price"},
    "arb": {"enabled", "max_combined_price", "min_edge_usdc"},
    "dca": {"enabled", "entry_price_threshold", "max_entries", "max_avg_cost"},
    "brownian_gate": {
        "enabled",
        "min_bm_probability",
        "margin_of_safety",
        "min_btc_delta_pct",
        "realized_vol_window",
        "reference_vol",
    },
    "primary_probability": {
        "enabled",
        "direction_threshold",
        "dead_zone",
        "sigma_multiplier",
        "min_edge_pp",
        "min_margin_pp",
        "min_ev_threshold",
        "fallback_to_brownian",
        "fallback_to_ml",
        "require_confirmation",
        "confirmation_max_divergence_pp",
    },
    "nash": {"enabled", "maker_zone_min", "maker_zone_max"},
    "bayesian_gate": {
        "enabled",
        "lr_market_consensus_support",
        "lr_market_consensus_against",
        "lr_volume_spike_support",
        "lr_volume_spike_against",
        "lr_rsi_alignment",
        "lr_rsi_divergence",
        "lr_orderbook_support",
        "lr_orderbook_against",
        "lr_tick_velocity_support",
        "lr_tick_velocity_against",
        "lr_spot_poly_support",
        "lr_spot_poly_against",
        "lr_probability_spike_support",
        "lr_probability_spike_against",
    },
    "market_signal_layer": {
        "enabled",
        "mode",
        "min_fusion_score",
        "min_fusion_confidence",
        "block_on_strong_opposition",
        "allow_neutral_to_signal",
        "allow_override_primary_probability",
    },
    "realtime_feed": {"enabled", "rest_timeout_sec", "max_reconnect_attempts", "stale_after_sec"},
    "pair_accumulator": {
        "enabled",
        "max_pair_cost",
        "min_improvement",
        "balance_ratio_threshold",
        "max_position_usdc",
        "kill_switch_minutes",
        "trend_filter_enabled",
    },
    "smart_ape": {
        "enabled",
        "mode",
        "window_minutes",
        "min_payout_ratio",
        "max_position_usdc",
        "asymmetry_cap",
        "require_primary_confirmation",
    },
    "adaptive_optimizer": {"enabled", "mode", "interval_seconds", "max_param_change_pct"},
    "historical_kelly": {"enabled", "min_sample_size", "lookback_trades", "max_size_multiplier", "min_edge"},
    "resilience": {
        "enabled",
        "max_order_usdc",
        "min_order_usdc",
        "max_slippage_pct",
        "max_position_usdc",
        "circuit_failure_threshold",
        "circuit_success_threshold",
        "circuit_timeout_sec",
    },
}
BTC_AUTO_NESTED_STRATEGY_FIELDS: dict[tuple[str, str], set[str]] = {
    ("market_signal_layer", "orderbook"): {
        "enabled",
        "imbalance_threshold",
        "wall_threshold",
        "min_book_volume_usdc",
        "top_levels",
        "cache_seconds",
        "timeout_seconds",
    },
    ("market_signal_layer", "tick_velocity"): {
        "enabled",
        "sample_window_seconds",
        "velocity_threshold_60s",
        "velocity_threshold_30s",
        "min_samples",
        "max_target_time_error_seconds",
    },
    ("market_signal_layer", "probability_spike"): {
        "enabled",
        "ma_lookback_samples",
        "deviation_threshold",
        "velocity_threshold",
        "min_confidence",
    },
    ("market_signal_layer", "spot_poly_divergence"): {
        "enabled",
        "momentum_threshold",
        "high_prob_threshold",
        "low_prob_threshold",
        "neutral_min",
        "neutral_max",
        "min_confidence",
    },
    ("market_signal_layer", "deribit_pcr"): {
        "enabled",
        "cache_seconds",
        "max_days_to_expiry",
        "bullish_pcr_threshold",
        "bearish_pcr_threshold",
        "min_open_interest",
        "min_confidence",
    },
    ("market_signal_layer", "fear_greed"): {
        "enabled",
        "cache_seconds",
        "extreme_fear_threshold",
        "extreme_greed_threshold",
        "min_confidence",
    },
}
BTC_AUTO_BOOL_FIELDS = {
    "btc_auto.ml.enabled",
    "btc_auto.ml.auto_pipeline.enabled",
    "btc_auto.vision_filter.enabled",
    "btc_auto.ev_gate.enabled",
    "btc_auto.longshot.enabled",
    "btc_auto.arb.enabled",
    "btc_auto.dca.enabled",
    "btc_auto.brownian_gate.enabled",
    "btc_auto.primary_probability.enabled",
    "btc_auto.primary_probability.fallback_to_brownian",
    "btc_auto.primary_probability.fallback_to_ml",
    "btc_auto.primary_probability.require_confirmation",
    "btc_auto.nash.enabled",
    "btc_auto.bayesian_gate.enabled",
    "btc_auto.market_signal_layer.enabled",
    "btc_auto.market_signal_layer.block_on_strong_opposition",
    "btc_auto.market_signal_layer.allow_neutral_to_signal",
    "btc_auto.market_signal_layer.allow_override_primary_probability",
    "btc_auto.realtime_feed.enabled",
    "btc_auto.pair_accumulator.enabled",
    "btc_auto.pair_accumulator.trend_filter_enabled",
    "btc_auto.smart_ape.enabled",
    "btc_auto.smart_ape.require_primary_confirmation",
    "btc_auto.adaptive_optimizer.enabled",
    "btc_auto.historical_kelly.enabled",
    "btc_auto.resilience.enabled",
}
BTC_AUTO_BOOL_SUFFIXES = (".orderbook.enabled", ".tick_velocity.enabled", ".probability_spike.enabled", ".spot_poly_divergence.enabled", ".deribit_pcr.enabled", ".fear_greed.enabled")
BTC_AUTO_MODE_VALUES = {
    "btc_auto.market_signal_layer.mode": {"shadow", "confirm", "fusion"},
    "btc_auto.smart_ape.mode": {"shadow", "confirm", "active"},
    "btc_auto.adaptive_optimizer.mode": {"shadow", "semi_auto", "full_auto"},
}
BTC_AUTO_FLOAT_RANGES = {
    "btc_auto.entry.poly_ratio_min": (0.0, 100.0),
    "btc_auto.entry.poly_ratio_max": (0.0, 100.0),
    "btc_auto.sizing.fixed_amount_usdc": (1.0, 500.0),
    "btc_auto.sizing.max_single_bet_usdc": (1.0, 500.0),
    "btc_auto.sizing.low_balance_threshold_usdc": (0.0, 500.0),
    "btc_auto.sizing.low_balance_fixed_usdc": (1.0, 20.0),
    "btc_auto.ml.probability_threshold": (0.0, 1.0),
    "btc_auto.ml.auto_pipeline.interval_hours": (0.25, 24.0),
    "btc_auto.vision_filter.confidence_threshold": (0.0, 1.0),
    "btc_auto.ev_gate.min_ev_threshold": (0.0, 1.0),
    "btc_auto.longshot.longshot_max_price": (0.0, 1.0),
    "btc_auto.longshot.nearcertainty_min_price": (0.0, 1.0),
    "btc_auto.arb.max_combined_price": (0.0, 1.0),
    "btc_auto.arb.min_edge_usdc": (0.0, 1.0),
    "btc_auto.dca.entry_price_threshold": (0.0, 1.0),
    "btc_auto.dca.max_avg_cost": (0.0, 1.0),
    "btc_auto.brownian_gate.min_bm_probability": (0.0, 1.0),
    "btc_auto.brownian_gate.margin_of_safety": (0.0, 1.0),
    "btc_auto.brownian_gate.min_btc_delta_pct": (0.0, 0.20),
    "btc_auto.brownian_gate.reference_vol": (0.0001, 10.0),
    "btc_auto.primary_probability.direction_threshold": (0.50, 0.99),
    "btc_auto.primary_probability.dead_zone": (0.0, 0.49),
    "btc_auto.primary_probability.sigma_multiplier": (0.0, 10.0),
    "btc_auto.primary_probability.min_edge_pp": (0.0, 1.0),
    "btc_auto.primary_probability.min_margin_pp": (0.0, 1.0),
    "btc_auto.primary_probability.min_ev_threshold": (0.0, 1.0),
    "btc_auto.primary_probability.confirmation_max_divergence_pp": (0.0, 1.0),
    "btc_auto.nash.maker_zone_min": (0.0, 1.0),
    "btc_auto.nash.maker_zone_max": (0.0, 1.0),
    "btc_auto.market_signal_layer.min_fusion_score": (0.0, 100.0),
    "btc_auto.market_signal_layer.min_fusion_confidence": (0.0, 1.0),
    "btc_auto.realtime_feed.rest_timeout_sec": (0.2, 30.0),
    "btc_auto.realtime_feed.stale_after_sec": (1.0, 60.0),
    "btc_auto.pair_accumulator.max_pair_cost": (0.0, 1.0),
    "btc_auto.pair_accumulator.min_improvement": (0.0, 0.20),
    "btc_auto.pair_accumulator.balance_ratio_threshold": (1.0, 10.0),
    "btc_auto.pair_accumulator.max_position_usdc": (1.0, 1000.0),
    "btc_auto.smart_ape.min_payout_ratio": (1.0, 10.0),
    "btc_auto.smart_ape.max_position_usdc": (1.0, 1000.0),
    "btc_auto.smart_ape.asymmetry_cap": (1.0, 10.0),
    "btc_auto.adaptive_optimizer.interval_seconds": (5.0, 3600.0),
    "btc_auto.adaptive_optimizer.max_param_change_pct": (1.0, 100.0),
    "btc_auto.historical_kelly.max_size_multiplier": (1.0, 10.0),
    "btc_auto.historical_kelly.min_edge": (0.0, 1.0),
    "btc_auto.resilience.max_order_usdc": (1.0, 500.0),
    "btc_auto.resilience.min_order_usdc": (0.0, 500.0),
    "btc_auto.resilience.max_slippage_pct": (0.0, 20.0),
    "btc_auto.resilience.max_position_usdc": (1.0, 1000.0),
    "btc_auto.resilience.circuit_timeout_sec": (1.0, 3600.0),
}
BTC_AUTO_FLOAT_PREFIX_RANGES = {
    "btc_auto.bayesian_gate.lr_": (0.01, 10.0),
    "btc_auto.market_signal_layer.orderbook.imbalance_threshold": (0.01, 10.0),
    "btc_auto.market_signal_layer.orderbook.wall_threshold": (0.0, 1.0),
    "btc_auto.market_signal_layer.orderbook.min_book_volume_usdc": (0.0, 1_000_000.0),
    "btc_auto.market_signal_layer.orderbook.cache_seconds": (0.5, 60.0),
    "btc_auto.market_signal_layer.orderbook.timeout_seconds": (0.5, 60.0),
    "btc_auto.market_signal_layer.tick_velocity.sample_window_seconds": (30.0, 3600.0),
    "btc_auto.market_signal_layer.tick_velocity.velocity_threshold_60s": (0.001, 1.0),
    "btc_auto.market_signal_layer.tick_velocity.velocity_threshold_30s": (0.001, 1.0),
    "btc_auto.market_signal_layer.tick_velocity.max_target_time_error_seconds": (1.0, 300.0),
    "btc_auto.market_signal_layer.probability_spike.deviation_threshold": (0.005, 1.0),
    "btc_auto.market_signal_layer.probability_spike.velocity_threshold": (0.005, 1.0),
    "btc_auto.market_signal_layer.probability_spike.min_confidence": (0.0, 1.0),
    "btc_auto.market_signal_layer.spot_poly_divergence.momentum_threshold": (0.0001, 1.0),
    "btc_auto.market_signal_layer.spot_poly_divergence.high_prob_threshold": (0.51, 1.0),
    "btc_auto.market_signal_layer.spot_poly_divergence.low_prob_threshold": (0.0, 0.49),
    "btc_auto.market_signal_layer.spot_poly_divergence.neutral_min": (0.0, 1.0),
    "btc_auto.market_signal_layer.spot_poly_divergence.neutral_max": (0.0, 1.0),
    "btc_auto.market_signal_layer.spot_poly_divergence.min_confidence": (0.0, 1.0),
    "btc_auto.market_signal_layer.deribit_pcr.cache_seconds": (10.0, 3600.0),
    "btc_auto.market_signal_layer.deribit_pcr.bullish_pcr_threshold": (0.1, 10.0),
    "btc_auto.market_signal_layer.deribit_pcr.bearish_pcr_threshold": (0.1, 10.0),
    "btc_auto.market_signal_layer.deribit_pcr.min_open_interest": (0.0, 1_000_000.0),
    "btc_auto.market_signal_layer.deribit_pcr.min_confidence": (0.0, 1.0),
    "btc_auto.market_signal_layer.fear_greed.cache_seconds": (60.0, 7200.0),
    "btc_auto.market_signal_layer.fear_greed.extreme_fear_threshold": (0.0, 100.0),
    "btc_auto.market_signal_layer.fear_greed.extreme_greed_threshold": (0.0, 100.0),
    "btc_auto.market_signal_layer.fear_greed.min_confidence": (0.0, 1.0),
}
BTC_AUTO_INT_RANGES = {
    "btc_auto.signal.poll_interval_sec": (5, 300),
    "btc_auto.signal.score_threshold": (1, 99),
    "btc_auto.dca.max_entries": (1, 20),
    "btc_auto.brownian_gate.realized_vol_window": (2, 500),
    "btc_auto.realtime_feed.max_reconnect_attempts": (1, 20),
    "btc_auto.pair_accumulator.kill_switch_minutes": (1, 240),
    "btc_auto.smart_ape.window_minutes": (1, 60),
    "btc_auto.historical_kelly.min_sample_size": (2, 1000),
    "btc_auto.historical_kelly.lookback_trades": (10, 5000),
    "btc_auto.resilience.circuit_failure_threshold": (1, 100),
    "btc_auto.resilience.circuit_success_threshold": (1, 100),
    "btc_auto.market_signal_layer.orderbook.top_levels": (1, 100),
    "btc_auto.market_signal_layer.tick_velocity.min_samples": (3, 1000),
    "btc_auto.market_signal_layer.probability_spike.ma_lookback_samples": (5, 1000),
    "btc_auto.market_signal_layer.deribit_pcr.max_days_to_expiry": (1, 30),
}
BTC_AUTO_POSITION_CAP_PATHS = {
    "btc_auto.sizing.max_single_bet_usdc",
    "btc_auto.pair_accumulator.max_position_usdc",
    "btc_auto.smart_ape.max_position_usdc",
    "btc_auto.resilience.max_order_usdc",
    "btc_auto.resilience.max_position_usdc",
}


MULTI_AGENT_ALLOWED_PATCH_FIELDS = frozenset(
    {
        *(f"multi_agent.agents.{agent}.{field}" for agent in ALLOWED_AGENTS for field in AGENT_FIELDS),
        *(f"multi_agent.ensemble.{field}" for field in ENSEMBLE_FIELDS),
        *(f"wallet_copy.sizing.{field}" for field in WALLET_COPY_SIZING_FIELDS),
        *ROOT_FIELDS,
    }
)

BTC_AUTO_ALLOWED_PATCH_FIELDS = frozenset(
    {
        *(f"btc_auto.signal.{field}" for field in BTC_AUTO_SIGNAL_FIELDS),
        *(f"btc_auto.entry.{field}" for field in BTC_AUTO_ENTRY_FIELDS),
        *(f"btc_auto.sizing.{field}" for field in BTC_AUTO_SIZING_FIELDS),
        *(f"btc_auto.ml.{field}" for field in BTC_AUTO_ML_FIELDS),
        *(f"btc_auto.ml.auto_pipeline.{field}" for field in BTC_AUTO_ML_AUTO_PIPELINE_FIELDS),
        *(f"btc_auto.{section}.{field}" for section, fields in BTC_AUTO_STRATEGY_FIELDS.items() for field in fields),
        *(
            f"btc_auto.{section}.{subsection}.{field}"
            for (section, subsection), fields in BTC_AUTO_NESTED_STRATEGY_FIELDS.items()
            for field in fields
        ),
    }
)

LIVE_TRADING_ALLOWED_PATCH_FIELDS = frozenset(
    {
        *LIVE_TRADING_FIELDS,
        *(f"live_trade.{field}" for field in LIVE_TRADING_FIELDS),
    }
)


@dataclass
class ValidationResult:
    valid: bool
    violations: list[str]
    requires_restart: bool = False


class HardLimitValidator:
    def __init__(
        self,
        current_config: dict[str, Any],
        balance_usdc: float | None,
        *,
        target: Literal["multi_agent", "btc_auto", "live_trading"] = "multi_agent",
    ) -> None:
        self._config = current_config
        self._balance = balance_usdc
        self._target = target
        self._max_order_usdc = float(os.getenv("ORDER_MAX_USDC", "500"))

        current_wallet_bet = self._nested_get(current_config, "wallet_copy", "sizing", "max_single_bet_usdc")
        wallet_bet_env_cap = float(os.getenv("HERMES_ORCHESTRATOR_MAX_SINGLE_BET_USDC_CAP", "30"))
        try:
            current_wallet_bet_f = (
                float(current_wallet_bet)
                if current_wallet_bet is not None
                else wallet_bet_env_cap
            )
        except (TypeError, ValueError):
            current_wallet_bet_f = wallet_bet_env_cap
        self._max_wallet_bet_usdc = min(current_wallet_bet_f, wallet_bet_env_cap)

    def validate(self, patch: dict[str, Any]) -> ValidationResult:
        violations: list[str] = []
        requires_restart = False
        if self._balance is None:
            violations.append("Account balance unavailable; refusing patch")

        for path, value in self._flatten(patch):
            if self._is_forbidden(path):
                violations.append(f"Forbidden field: {path}")
                continue
            if not self._is_allowed(path):
                violations.append(f"Unknown or non-whitelisted field: {path}")
                continue
            if self._path_requires_restart(path):
                requires_restart = True
            self._validate_value(path, value, violations)

        if self._target == "btc_auto":
            self._validate_btc_auto_patch(patch, violations)
            return ValidationResult(
                valid=len(violations) == 0,
                violations=violations,
                requires_restart=bool(patch),
            )
        if self._target == "live_trading":
            self._validate_live_trading_patch(patch, violations)
            return ValidationResult(
                valid=len(violations) == 0,
                violations=violations,
                requires_restart=any(
                    path in {"risk_profile", "max_concurrent_live_orders"}
                    or path in {"live_trade.risk_profile", "live_trade.max_concurrent_live_orders"}
                    for path, _ in self._flatten(patch)
                ),
            )

        new_order_max = self._nested_get(patch, "order_max_usdc")
        if new_order_max is not None:
            try:
                new_order_max_f = float(new_order_max)
                current = float(self._config.get("order_max_usdc", self._max_order_usdc))
            except (TypeError, ValueError):
                violations.append(f"order_max_usdc has invalid value: {new_order_max!r}")
            else:
                if new_order_max_f > min(current, self._max_order_usdc):
                    violations.append(f"order_max_usdc {new_order_max} > cap {self._max_order_usdc}")

        max_bet = self._nested_get(patch, "wallet_copy", "sizing", "max_single_bet_usdc")
        max_bet_f: float | None = None
        if max_bet is not None:
            try:
                max_bet_f = float(max_bet)
            except (TypeError, ValueError):
                violations.append(
                    "wallet_copy.sizing.max_single_bet_usdc has invalid value: "
                    f"{max_bet!r}"
                )
            else:
                if max_bet_f > self._max_wallet_bet_usdc:
                    violations.append(
                        "wallet_copy.sizing.max_single_bet_usdc "
                        f"{max_bet} > cap {self._max_wallet_bet_usdc}"
                    )

        agents_patch = self._nested_get(patch, "multi_agent", "agents") or {}
        enabled_after = self._count_enabled_agents(agents_patch if isinstance(agents_patch, dict) else {})
        if enabled_after == 0:
            violations.append("Cannot disable ALL agents simultaneously")

        if self._balance is not None and self._balance < 20.0:
            if max_bet_f is not None and max_bet_f > 1.0:
                violations.append(
                    f"balance={self._balance:.2f} < $20: max_single_bet_usdc must be $1"
                )

        return ValidationResult(
            valid=len(violations) == 0,
            violations=violations,
            requires_restart=requires_restart,
        )

    def _flatten(self, value: dict[str, Any], prefix: tuple[str, ...] = ()) -> list[tuple[str, Any]]:
        flattened: list[tuple[str, Any]] = []
        for key, item in value.items():
            path = (*prefix, str(key))
            if isinstance(item, dict):
                flattened.extend(self._flatten(item, path))
            else:
                flattened.append((".".join(path), item))
        return flattened

    def _is_forbidden(self, path: str) -> bool:
        parts = path.split(".")
        return bool(set(parts) & FORBIDDEN_SEGMENTS) or parts[0] in FORBIDDEN_ROOTS

    def _is_allowed(self, path: str) -> bool:
        if self._target == "btc_auto":
            return self._is_allowed_btc_auto(path)
        if self._target == "live_trading":
            if path in LIVE_TRADING_FIELDS:
                return True
            parts = path.split(".")
            return len(parts) == 2 and parts[0] == "live_trade" and parts[1] in LIVE_TRADING_FIELDS
        parts = path.split(".")
        if path in ROOT_FIELDS:
            return True
        if len(parts) == 4 and parts[:2] == ["multi_agent", "agents"]:
            return parts[2] in ALLOWED_AGENTS and parts[3] in AGENT_FIELDS
        if len(parts) == 3 and parts[:2] == ["multi_agent", "ensemble"]:
            return parts[2] in ENSEMBLE_FIELDS
        if len(parts) == 3 and parts[:2] == ["wallet_copy", "sizing"]:
            return parts[2] in WALLET_COPY_SIZING_FIELDS
        return False

    def _is_allowed_btc_auto(self, path: str) -> bool:
        parts = path.split(".")
        if parts[0] != "btc_auto":
            return False
        if len(parts) == 3 and parts[1] == "signal":
            return parts[2] in BTC_AUTO_SIGNAL_FIELDS
        if len(parts) == 3 and parts[1] == "entry":
            return parts[2] in BTC_AUTO_ENTRY_FIELDS
        if len(parts) == 3 and parts[1] == "sizing":
            return parts[2] in BTC_AUTO_SIZING_FIELDS
        if len(parts) == 3 and parts[1] == "ml":
            return parts[2] in BTC_AUTO_ML_FIELDS
        if len(parts) == 4 and parts[1] == "ml" and parts[2] == "auto_pipeline":
            return parts[3] in BTC_AUTO_ML_AUTO_PIPELINE_FIELDS
        if len(parts) == 3 and parts[1] in BTC_AUTO_STRATEGY_FIELDS:
            return parts[2] in BTC_AUTO_STRATEGY_FIELDS[parts[1]]
        if len(parts) == 4 and (parts[1], parts[2]) in BTC_AUTO_NESTED_STRATEGY_FIELDS:
            return parts[3] in BTC_AUTO_NESTED_STRATEGY_FIELDS[(parts[1], parts[2])]
        return False

    def _path_requires_restart(self, path: str) -> bool:
        if self._target == "btc_auto":
            return path.startswith("btc_auto.")
        if self._target == "live_trading":
            return path in {
                "risk_profile",
                "max_concurrent_live_orders",
                "live_trade.risk_profile",
                "live_trade.max_concurrent_live_orders",
            }
        parts = path.split(".")
        if len(parts) == 4 and parts[:2] == ["multi_agent", "agents"]:
            return parts[3] in {"enabled", "interval_seconds"}
        if path.startswith("multi_agent.ensemble.") or path.startswith("wallet_copy.sizing."):
            return True
        return path in {"risk_profile", "fast_scan_enabled", "order_max_usdc"}

    def _validate_value(self, path: str, value: Any, violations: list[str]) -> None:
        try:
            if path.startswith("btc_auto."):
                self._validate_btc_auto_value(path, value, violations)
            if path.endswith(".enabled") and not isinstance(value, bool):
                violations.append(f"{path} must be boolean")
            elif path.endswith(".budget_limit") and not (0 < float(value) <= 600):
                violations.append(f"{path}={value} out of range (0, 600]")
            elif path.endswith(".interval_seconds") and float(value) < 30:
                violations.append(f"{path}={value} must be >= 30")
            elif path == "multi_agent.ensemble.size_multiplier" and not (0.5 <= float(value) <= 3.0):
                violations.append(f"{path}={value} out of range [0.5, 3.0]")
            elif path == "multi_agent.ensemble.min_consensus" and not (1 <= int(value) <= 5):
                violations.append(f"{path}={value} out of range [1, 5]")
            elif path == "multi_agent.ensemble.ensemble_budget" and float(value) > 600:
                violations.append(f"{path}={value} must be <= 600")
            elif path == "wallet_copy.sizing.base_copy_ratio" and not (0.01 <= float(value) <= 0.20):
                violations.append(f"{path}={value} out of range [0.01, 0.20]")
            elif path == "wallet_copy.sizing.max_single_bet_usdc" and float(value) < 1.0:
                violations.append(f"{path}={value} must be >= 1")
            elif path in {"risk_profile", "live_trade.risk_profile"} and str(value).strip().lower() not in {
                "light",
                "balanced",
                "aggressive",
                "conservative",
            }:
                violations.append(f"{path}={value} is invalid")
            elif path in {"fast_scan_enabled", "live_trade.fast_scan_enabled"} and not isinstance(value, bool):
                violations.append(f"{path} must be boolean")
            elif path in {"tp_pos_enabled", "live_trade.tp_pos_enabled"} and not isinstance(value, bool):
                violations.append(f"{path} must be boolean")
            elif path in {"max_concurrent_live_orders", "live_trade.max_concurrent_live_orders"}:
                value_i = int(value)
                if value_i != float(value) or not (1 <= value_i <= 20):
                    violations.append(f"{path}={value} out of range [1, 20]")
        except (TypeError, ValueError):
            violations.append(f"{path} has invalid type/value: {value!r}")

    def _validate_live_trading_patch(self, patch: dict[str, Any], violations: list[str]) -> None:
        if not patch:
            return

        live_patch = self._nested_get(patch, "live_trade")
        if not isinstance(live_patch, dict):
            live_patch = {}

        new_order_max = self._nested_get(patch, "order_max_usdc")
        if new_order_max is None:
            new_order_max = live_patch.get("order_max_usdc")
        if new_order_max is not None:
            try:
                new_order_max_f = float(new_order_max)
                current = float(self._live_config_value("order_max_usdc", self._max_order_usdc))
            except (TypeError, ValueError):
                violations.append(f"order_max_usdc has invalid value: {new_order_max!r}")
            else:
                if new_order_max_f < 0:
                    violations.append("order_max_usdc must be >= 0")
                cap = min(current, self._max_order_usdc)
                if new_order_max_f > cap:
                    violations.append(f"order_max_usdc {new_order_max} > cap {cap}")
                if self._balance is not None and self._balance < 20.0 and new_order_max_f > 1.0:
                    violations.append(
                        f"balance={self._balance:.2f} < $20: order_max_usdc must be <= 1"
                    )

        new_max_live = self._nested_get(patch, "max_concurrent_live_orders")
        if new_max_live is None:
            new_max_live = live_patch.get("max_concurrent_live_orders")
        if new_max_live is not None:
            try:
                new_max_live_i = int(new_max_live)
                current = int(self._live_config_value("max_concurrent_live_orders", new_max_live_i))
            except (TypeError, ValueError):
                violations.append(f"max_concurrent_live_orders has invalid value: {new_max_live!r}")
            else:
                env_cap = int(os.getenv("HERMES_ORCHESTRATOR_LIVE_MAX_CONCURRENT_ORDERS_CAP", "5"))
                if new_max_live_i > min(current, env_cap):
                    violations.append(
                        f"max_concurrent_live_orders {new_max_live_i} > cap {min(current, env_cap)}"
                    )

        risk_profile = self._nested_get(patch, "risk_profile")
        if risk_profile is None:
            risk_profile = live_patch.get("risk_profile")
        if risk_profile is not None:
            normalized = str(risk_profile).strip().lower()
            if normalized not in {"light", "balanced", "aggressive", "conservative"}:
                violations.append(f"risk_profile={risk_profile} is invalid")

    def _live_config_value(self, key: str, default: Any) -> Any:
        live_config = self._config.get("live_trade")
        if isinstance(live_config, dict):
            found, value = self._find_nested_key(live_config, key)
            if found:
                return value
        return self._config.get(key, default)

    def _find_nested_key(self, node: dict[str, Any], key: str) -> tuple[bool, Any]:
        if key in node:
            return True, node[key]
        for value in node.values():
            if isinstance(value, dict):
                found, nested = self._find_nested_key(value, key)
                if found:
                    return True, nested
        return False, None

    def _validate_btc_auto_value(self, path: str, value: Any, violations: list[str]) -> None:
        if path in BTC_AUTO_BOOL_FIELDS or path.endswith(BTC_AUTO_BOOL_SUFFIXES):
            if not isinstance(value, bool):
                violations.append(f"{path} must be boolean")
            return
        if path in BTC_AUTO_MODE_VALUES:
            if str(value).strip().lower() not in BTC_AUTO_MODE_VALUES[path]:
                allowed = ", ".join(sorted(BTC_AUTO_MODE_VALUES[path]))
                violations.append(f"{path}={value} is invalid; allowed: {allowed}")
            return
        if path in BTC_AUTO_INT_RANGES:
            minimum, maximum = BTC_AUTO_INT_RANGES[path]
            self._validate_int_range(path, value, minimum, maximum, violations)
            return
        if path in BTC_AUTO_FLOAT_RANGES:
            minimum, maximum = BTC_AUTO_FLOAT_RANGES[path]
            self._validate_float_range(path, value, minimum, maximum, violations)
            return
        for prefix, (minimum, maximum) in BTC_AUTO_FLOAT_PREFIX_RANGES.items():
            if path.startswith(prefix):
                self._validate_float_range(path, value, minimum, maximum, violations)
                return

    def _validate_btc_auto_patch(self, patch: dict[str, Any], violations: list[str]) -> None:
        btc_patch = self._nested_get(patch, "btc_auto")
        if not isinstance(btc_patch, dict):
            violations.append("btc_auto patch must contain a btc_auto mapping")
            return
        if btc_patch.get("enabled") is False:
            violations.append("btc_auto.enabled=false requires explicit operator action")

        current_btc = self._nested_get(self._config, "btc_auto")
        current_btc = current_btc if isinstance(current_btc, dict) else {}
        self._validate_btc_auto_position_caps(patch, current_btc, violations)

        entry_min = self._nested_get(patch, "btc_auto", "entry", "poly_ratio_min")
        entry_max = self._nested_get(patch, "btc_auto", "entry", "poly_ratio_max")
        current_entry = current_btc.get("entry") if isinstance(current_btc.get("entry"), dict) else {}
        resolved_entry_min = self._coerce_float(entry_min, self._coerce_float(current_entry.get("poly_ratio_min"), 48.0))
        resolved_entry_max = self._coerce_float(entry_max, self._coerce_float(current_entry.get("poly_ratio_max"), 85.0))
        if resolved_entry_min > resolved_entry_max:
            violations.append("btc_auto.entry.poly_ratio_min cannot exceed poly_ratio_max")

        if self._balance is not None and self._balance < 20.0:
            for path in (
                ("btc_auto", "sizing", "fixed_amount_usdc"),
                ("btc_auto", "sizing", "max_single_bet_usdc"),
                ("btc_auto", "sizing", "low_balance_fixed_usdc"),
                ("btc_auto", "pair_accumulator", "max_position_usdc"),
                ("btc_auto", "smart_ape", "max_position_usdc"),
                ("btc_auto", "resilience", "max_order_usdc"),
                ("btc_auto", "resilience", "max_position_usdc"),
            ):
                value = self._nested_get(patch, *path)
                if value is not None and self._coerce_float(value, 0.0) > 1.0:
                    violations.append(
                        f"balance={self._balance:.2f} < $20: {'.'.join(path)} must be <= 1"
                    )

        longshot_max = self._resolved_btc_float(
            patch,
            current_btc,
            ("longshot", "longshot_max_price"),
            0.10,
        )
        nearcertainty_min = self._resolved_btc_float(
            patch,
            current_btc,
            ("longshot", "nearcertainty_min_price"),
            0.90,
        )
        if longshot_max > nearcertainty_min:
            violations.append("btc_auto.longshot.longshot_max_price cannot exceed nearcertainty_min_price")

        nash_min = self._resolved_btc_float(patch, current_btc, ("nash", "maker_zone_min"), 0.40)
        nash_max = self._resolved_btc_float(patch, current_btc, ("nash", "maker_zone_max"), 0.60)
        if nash_min > nash_max:
            violations.append("btc_auto.nash.maker_zone_min cannot exceed maker_zone_max")

        neutral_min = self._resolved_btc_float(
            patch,
            current_btc,
            ("market_signal_layer", "spot_poly_divergence", "neutral_min"),
            0.35,
        )
        neutral_max = self._resolved_btc_float(
            patch,
            current_btc,
            ("market_signal_layer", "spot_poly_divergence", "neutral_max"),
            0.65,
        )
        if neutral_min > neutral_max:
            violations.append(
                "btc_auto.market_signal_layer.spot_poly_divergence.neutral_min "
                "cannot exceed neutral_max"
            )

    def _validate_btc_auto_position_caps(
        self,
        patch: dict[str, Any],
        current_btc: dict[str, Any],
        violations: list[str],
    ) -> None:
        for dotted_path in BTC_AUTO_POSITION_CAP_PATHS:
            default_cap = "5" if dotted_path.endswith(("max_single_bet_usdc", "max_order_usdc")) else "200"
            env_name = (
                "HERMES_ORCHESTRATOR_BTC_MAX_SINGLE_BET_USDC_CAP"
                if default_cap == "5"
                else "HERMES_ORCHESTRATOR_BTC_MAX_POSITION_USDC_CAP"
            )
            env_cap = float(os.getenv(env_name, default_cap))
            parts = tuple(dotted_path.split(".")[1:])
            patched = self._nested_get(patch, "btc_auto", *parts)
            if patched is None:
                continue
            current = self._nested_get(current_btc, *parts)
            current_cap = self._coerce_float(current, env_cap)
            max_allowed = min(current_cap, env_cap)
            if self._coerce_float(patched, max_allowed + 1.0) > max_allowed:
                violations.append(f"{dotted_path} {patched} > cap {max_allowed}")

    def _resolved_btc_float(
        self,
        patch: dict[str, Any],
        current_btc: dict[str, Any],
        path: tuple[str, ...],
        default: float,
    ) -> float:
        patched = self._nested_get(patch, "btc_auto", *path)
        if patched is not None:
            return self._coerce_float(patched, default)
        current = self._nested_get(current_btc, *path)
        return self._coerce_float(current, default)

    @staticmethod
    def _validate_float_range(
        path: str,
        value: Any,
        minimum: float,
        maximum: float,
        violations: list[str],
    ) -> None:
        if isinstance(value, bool):
            violations.append(f"{path} has invalid type/value: {value!r}")
            return
        value_f = float(value)
        if not (minimum <= value_f <= maximum):
            violations.append(f"{path}={value} out of range [{minimum}, {maximum}]")

    @staticmethod
    def _validate_int_range(
        path: str,
        value: Any,
        minimum: int,
        maximum: int,
        violations: list[str],
    ) -> None:
        if isinstance(value, bool):
            violations.append(f"{path} has invalid type/value: {value!r}")
            return
        value_i = int(value)
        if value_i != float(value):
            violations.append(f"{path}={value} must be an integer")
            return
        if not (minimum <= value_i <= maximum):
            violations.append(f"{path}={value} out of range [{minimum}, {maximum}]")

    @staticmethod
    def _coerce_float(value: Any, default: float) -> float:
        try:
            return float(value)
        except (TypeError, ValueError):
            return float(default)

    def _nested_get(self, value: dict[str, Any], *keys: str) -> Any:
        current: Any = value
        for key in keys:
            if not isinstance(current, dict):
                return None
            current = current.get(key)
        return current

    def _count_enabled_agents(self, agents_patch: dict[str, Any]) -> int:
        current_agents_raw = self._config.get("multi_agent", {}).get("agents", {})
        if not isinstance(current_agents_raw, dict):
            return 0
        count = 0
        for name, cfg in current_agents_raw.items():
            if not isinstance(cfg, dict):
                continue
            patch_cfg = agents_patch.get(name, {})
            patch_cfg_dict = patch_cfg if isinstance(patch_cfg, dict) else {}
            enabled = patch_cfg_dict.get("enabled", cfg.get("enabled", True))
            if bool(enabled):
                count += 1
        return count
