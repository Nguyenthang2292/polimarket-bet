from __future__ import annotations

import json
import logging
from typing import Any, Literal

from google import genai
from google.genai import types

_LOGGER = logging.getLogger(__name__)

_MULTI_AGENT_SYSTEM_PROMPT = """
You are a Polymarket trading strategy orchestrator.
You receive performance data and market context, then propose a YAML patch
for control_config.yaml to optimize strategy allocation.

RULES (non-negotiable):
- You CANNOT increase order_max_usdc beyond the current value
- You CANNOT increase kelly_hard_cap_pct
- You CANNOT set any budget_limit below 0 or above 600
- You CANNOT disable ALL agents simultaneously
- If balance_usdc is missing, do not propose any patch
- If balance_usdc < 20, position sizing must remain $1

Output ONLY valid YAML with the fields you want to change.
Do NOT output explanation text - only YAML.
"""

_BTC_AUTO_SYSTEM_PROMPT = """
You are a Polymarket BTC auto strategy orchestrator.
You receive btc_auto performance, account balance, market context, and the
current control_config.yaml, then propose a conservative YAML patch for the
btc_auto section only.

RULES (non-negotiable):
- Output ONLY valid YAML with a top-level btc_auto mapping.
- If balance_usdc is missing, output an empty YAML mapping: {}
- If there are zero btc_auto trades, output an empty YAML mapping: {}
- You CANNOT set btc_auto.enabled=false.
- You CANNOT modify dry_run, paper_mode, secrets, execution_mode, service names,
  or any field outside the allowed paths.
- You CANNOT increase sizing.max_single_bet_usdc beyond the current value.
- If balance_usdc < 20, fixed_amount_usdc, max_single_bet_usdc, and
  low_balance_fixed_usdc must remain <= 1. Position caps inside pair_accumulator,
  smart_ape, and resilience must also remain <= 1.
- Prefer risk reduction after drawdown/losses: raise score_threshold, reduce
  sizing, tighten entry ratio bounds, move experimental strategies to shadow,
  or disable underperforming strategy gates.
- Do not make changes for noise or insufficient evidence.

Output ONLY valid YAML. Do NOT output explanation text.
"""

_LIVE_TRADING_SYSTEM_PROMPT = """
You are a Polymarket live_trading runtime orchestrator.
You receive live runtime status, account balance, market context, and the
current control_config.yaml, then propose a conservative YAML patch for live
trading control fields only.

RULES (non-negotiable):
- Output ONLY valid YAML with top-level control_config.yaml fields.
- If balance_usdc is missing, output an empty YAML mapping: {}
- You CANNOT modify dry_run, paper_mode, secrets, execution credentials,
  tp_tiers, hedge, or any field outside the allowed paths.
- You CANNOT increase order_max_usdc beyond the current value.
- If balance_usdc < 20, order_max_usdc must remain <= 1.
- Prefer hot controls first: fast_scan_enabled, tp_pos_enabled, order_max_usdc.
- Only change risk_profile or max_concurrent_live_orders when the runtime is
  unhealthy or risk should be reduced; those fields require restart.
- Do not make changes for noise or insufficient evidence.

Output ONLY valid YAML. Do NOT output explanation text.
"""

MULTI_AGENT_ALLOWED_PATCH_FIELDS = {
    "multi_agent.agents.news_reader.enabled",
    "multi_agent.agents.news_reader.budget_limit",
    "multi_agent.agents.news_reader.interval_seconds",
    "multi_agent.agents.arbitrage.enabled",
    "multi_agent.agents.arbitrage.budget_limit",
    "multi_agent.agents.arbitrage.interval_seconds",
    "multi_agent.agents.sniper.enabled",
    "multi_agent.agents.sniper.budget_limit",
    "multi_agent.agents.sniper.interval_seconds",
    "multi_agent.agents.whale_hunter.enabled",
    "multi_agent.agents.whale_hunter.budget_limit",
    "multi_agent.agents.whale_hunter.interval_seconds",
    "multi_agent.agents.copycat.enabled",
    "multi_agent.agents.copycat.budget_limit",
    "multi_agent.agents.copycat.interval_seconds",
    "multi_agent.ensemble.size_multiplier",
    "multi_agent.ensemble.min_consensus",
    "multi_agent.ensemble.ensemble_budget",
    "wallet_copy.sizing.base_copy_ratio",
    "wallet_copy.sizing.max_single_bet_usdc",
    "risk_profile",
    "fast_scan_enabled",
    "order_max_usdc",
}

BTC_AUTO_ALLOWED_PATCH_FIELDS = {
    "btc_auto.signal.poll_interval_sec",
    "btc_auto.signal.score_threshold",
    "btc_auto.entry.poly_ratio_min",
    "btc_auto.entry.poly_ratio_max",
    "btc_auto.sizing.fixed_amount_usdc",
    "btc_auto.sizing.max_single_bet_usdc",
    "btc_auto.sizing.low_balance_threshold_usdc",
    "btc_auto.sizing.low_balance_fixed_usdc",
    "btc_auto.ml.enabled",
    "btc_auto.ml.probability_threshold",
    "btc_auto.ml.auto_pipeline.enabled",
    "btc_auto.ml.auto_pipeline.interval_hours",
    "btc_auto.vision_filter.enabled",
    "btc_auto.vision_filter.confidence_threshold",
    "btc_auto.ev_gate.enabled",
    "btc_auto.ev_gate.min_ev_threshold",
    "btc_auto.longshot.enabled",
    "btc_auto.longshot.longshot_max_price",
    "btc_auto.longshot.nearcertainty_min_price",
    "btc_auto.arb.enabled",
    "btc_auto.arb.max_combined_price",
    "btc_auto.arb.min_edge_usdc",
    "btc_auto.dca.enabled",
    "btc_auto.dca.entry_price_threshold",
    "btc_auto.dca.max_entries",
    "btc_auto.dca.max_avg_cost",
    "btc_auto.brownian_gate.enabled",
    "btc_auto.brownian_gate.min_bm_probability",
    "btc_auto.brownian_gate.margin_of_safety",
    "btc_auto.brownian_gate.min_btc_delta_pct",
    "btc_auto.brownian_gate.realized_vol_window",
    "btc_auto.brownian_gate.reference_vol",
    "btc_auto.primary_probability.enabled",
    "btc_auto.primary_probability.direction_threshold",
    "btc_auto.primary_probability.dead_zone",
    "btc_auto.primary_probability.sigma_multiplier",
    "btc_auto.primary_probability.min_edge_pp",
    "btc_auto.primary_probability.min_margin_pp",
    "btc_auto.primary_probability.min_ev_threshold",
    "btc_auto.primary_probability.fallback_to_brownian",
    "btc_auto.primary_probability.fallback_to_ml",
    "btc_auto.primary_probability.require_confirmation",
    "btc_auto.primary_probability.confirmation_max_divergence_pp",
    "btc_auto.nash.enabled",
    "btc_auto.nash.maker_zone_min",
    "btc_auto.nash.maker_zone_max",
    "btc_auto.bayesian_gate.enabled",
    "btc_auto.bayesian_gate.lr_market_consensus_support",
    "btc_auto.bayesian_gate.lr_market_consensus_against",
    "btc_auto.bayesian_gate.lr_volume_spike_support",
    "btc_auto.bayesian_gate.lr_volume_spike_against",
    "btc_auto.bayesian_gate.lr_rsi_alignment",
    "btc_auto.bayesian_gate.lr_rsi_divergence",
    "btc_auto.bayesian_gate.lr_orderbook_support",
    "btc_auto.bayesian_gate.lr_orderbook_against",
    "btc_auto.bayesian_gate.lr_tick_velocity_support",
    "btc_auto.bayesian_gate.lr_tick_velocity_against",
    "btc_auto.bayesian_gate.lr_spot_poly_support",
    "btc_auto.bayesian_gate.lr_spot_poly_against",
    "btc_auto.bayesian_gate.lr_probability_spike_support",
    "btc_auto.bayesian_gate.lr_probability_spike_against",
    "btc_auto.market_signal_layer.enabled",
    "btc_auto.market_signal_layer.mode",
    "btc_auto.market_signal_layer.min_fusion_score",
    "btc_auto.market_signal_layer.min_fusion_confidence",
    "btc_auto.market_signal_layer.block_on_strong_opposition",
    "btc_auto.market_signal_layer.allow_neutral_to_signal",
    "btc_auto.market_signal_layer.allow_override_primary_probability",
    "btc_auto.market_signal_layer.orderbook.enabled",
    "btc_auto.market_signal_layer.orderbook.imbalance_threshold",
    "btc_auto.market_signal_layer.orderbook.wall_threshold",
    "btc_auto.market_signal_layer.orderbook.min_book_volume_usdc",
    "btc_auto.market_signal_layer.orderbook.top_levels",
    "btc_auto.market_signal_layer.orderbook.cache_seconds",
    "btc_auto.market_signal_layer.orderbook.timeout_seconds",
    "btc_auto.market_signal_layer.tick_velocity.enabled",
    "btc_auto.market_signal_layer.tick_velocity.sample_window_seconds",
    "btc_auto.market_signal_layer.tick_velocity.velocity_threshold_60s",
    "btc_auto.market_signal_layer.tick_velocity.velocity_threshold_30s",
    "btc_auto.market_signal_layer.tick_velocity.min_samples",
    "btc_auto.market_signal_layer.tick_velocity.max_target_time_error_seconds",
    "btc_auto.market_signal_layer.probability_spike.enabled",
    "btc_auto.market_signal_layer.probability_spike.ma_lookback_samples",
    "btc_auto.market_signal_layer.probability_spike.deviation_threshold",
    "btc_auto.market_signal_layer.probability_spike.velocity_threshold",
    "btc_auto.market_signal_layer.probability_spike.min_confidence",
    "btc_auto.market_signal_layer.spot_poly_divergence.enabled",
    "btc_auto.market_signal_layer.spot_poly_divergence.momentum_threshold",
    "btc_auto.market_signal_layer.spot_poly_divergence.high_prob_threshold",
    "btc_auto.market_signal_layer.spot_poly_divergence.low_prob_threshold",
    "btc_auto.market_signal_layer.spot_poly_divergence.neutral_min",
    "btc_auto.market_signal_layer.spot_poly_divergence.neutral_max",
    "btc_auto.market_signal_layer.spot_poly_divergence.min_confidence",
    "btc_auto.market_signal_layer.deribit_pcr.enabled",
    "btc_auto.market_signal_layer.deribit_pcr.cache_seconds",
    "btc_auto.market_signal_layer.deribit_pcr.max_days_to_expiry",
    "btc_auto.market_signal_layer.deribit_pcr.bullish_pcr_threshold",
    "btc_auto.market_signal_layer.deribit_pcr.bearish_pcr_threshold",
    "btc_auto.market_signal_layer.deribit_pcr.min_open_interest",
    "btc_auto.market_signal_layer.deribit_pcr.min_confidence",
    "btc_auto.market_signal_layer.fear_greed.enabled",
    "btc_auto.market_signal_layer.fear_greed.cache_seconds",
    "btc_auto.market_signal_layer.fear_greed.extreme_fear_threshold",
    "btc_auto.market_signal_layer.fear_greed.extreme_greed_threshold",
    "btc_auto.market_signal_layer.fear_greed.min_confidence",
    "btc_auto.realtime_feed.enabled",
    "btc_auto.realtime_feed.rest_timeout_sec",
    "btc_auto.realtime_feed.max_reconnect_attempts",
    "btc_auto.realtime_feed.stale_after_sec",
    "btc_auto.pair_accumulator.enabled",
    "btc_auto.pair_accumulator.max_pair_cost",
    "btc_auto.pair_accumulator.min_improvement",
    "btc_auto.pair_accumulator.balance_ratio_threshold",
    "btc_auto.pair_accumulator.max_position_usdc",
    "btc_auto.pair_accumulator.kill_switch_minutes",
    "btc_auto.pair_accumulator.trend_filter_enabled",
    "btc_auto.smart_ape.enabled",
    "btc_auto.smart_ape.mode",
    "btc_auto.smart_ape.window_minutes",
    "btc_auto.smart_ape.min_payout_ratio",
    "btc_auto.smart_ape.max_position_usdc",
    "btc_auto.smart_ape.asymmetry_cap",
    "btc_auto.smart_ape.require_primary_confirmation",
    "btc_auto.adaptive_optimizer.enabled",
    "btc_auto.adaptive_optimizer.mode",
    "btc_auto.adaptive_optimizer.interval_seconds",
    "btc_auto.adaptive_optimizer.max_param_change_pct",
    "btc_auto.historical_kelly.enabled",
    "btc_auto.historical_kelly.min_sample_size",
    "btc_auto.historical_kelly.lookback_trades",
    "btc_auto.historical_kelly.max_size_multiplier",
    "btc_auto.historical_kelly.min_edge",
    "btc_auto.resilience.enabled",
    "btc_auto.resilience.max_order_usdc",
    "btc_auto.resilience.min_order_usdc",
    "btc_auto.resilience.max_slippage_pct",
    "btc_auto.resilience.max_position_usdc",
    "btc_auto.resilience.circuit_failure_threshold",
    "btc_auto.resilience.circuit_success_threshold",
    "btc_auto.resilience.circuit_timeout_sec",
}

LIVE_TRADING_ALLOWED_PATCH_FIELDS = {
    "risk_profile",
    "fast_scan_enabled",
    "tp_pos_enabled",
    "order_max_usdc",
    "max_concurrent_live_orders",
}


class GeminiReasoner:
    def __init__(
        self,
        api_key: str,
        model: str = "gemini-2.5-flash",
        *,
        target: Literal["multi_agent", "btc_auto", "live_trading"] = "multi_agent",
    ) -> None:
        if not api_key:
            raise ValueError("GEMINI_TEXT_API_KEY is required")
        self._client = genai.Client(api_key=api_key)
        self._model = model
        self._target = target

    async def propose_patch(
        self,
        perf: Any,
        ctx: Any,
        current_config: dict[str, Any],
    ) -> dict[str, Any]:
        prompt = self._build_prompt(perf, ctx, current_config)
        if self._target == "btc_auto":
            system_prompt = _BTC_AUTO_SYSTEM_PROMPT
        elif self._target == "live_trading":
            system_prompt = _LIVE_TRADING_SYSTEM_PROMPT
        else:
            system_prompt = _MULTI_AGENT_SYSTEM_PROMPT
        response = await self._client.aio.models.generate_content(
            model=self._model,
            contents=prompt,
            config=types.GenerateContentConfig(system_instruction=system_prompt),
        )
        return self._parse_yaml_patch(response.text or "")

    def _build_prompt(self, perf: Any, ctx: Any, current_config: dict[str, Any]) -> str:
        if self._target == "btc_auto":
            return self._build_btc_auto_prompt(perf, ctx, current_config)
        if self._target == "live_trading":
            return self._build_live_trading_prompt(perf, ctx, current_config)
        return f"""
## Current Performance (last 24h)
Agent win rates: {json.dumps(perf.agent_win_rates, indent=2)}
Agent P&L (USDC): {json.dumps(perf.agent_pnl_usdc, indent=2)}
Ensemble drawdown: {perf.ensemble_drawdown_pct:.1f}%
Consecutive losses: {perf.consecutive_losses}
Open positions: {perf.open_positions_count}
Balance USDC: {perf.balance_usdc}

## Market Context
BTC price: ${ctx.btc_price_usd:,.0f} ({ctx.btc_24h_change_pct:+.1f}% 24h)
Fear & Greed: {ctx.fear_greed_index} ({ctx.fear_greed_label})
Funding rate: {ctx.btc_funding_rate:.4f}
Realized vol 24h: {ctx.btc_realized_vol_24h:.3f}

## Current control_config.yaml (relevant fields)
{json.dumps(current_config, indent=2)}

## Allowed YAML patch paths
{json.dumps(sorted(MULTI_AGENT_ALLOWED_PATCH_FIELDS), indent=2)}

Propose a YAML patch to optimize strategy allocation.
Only include fields that need to change.
"""

    def _build_btc_auto_prompt(self, perf: Any, ctx: Any, current_config: dict[str, Any]) -> str:
        btc_auto_config = current_config.get("btc_auto")
        if not isinstance(btc_auto_config, dict):
            btc_auto_config = {}
        current_max_single = (
            btc_auto_config.get("sizing", {}).get("max_single_bet_usdc")
            if isinstance(btc_auto_config.get("sizing"), dict)
            else None
        )
        return f"""
## Current BTC Auto Performance
Win rate: {float(perf.agent_win_rates.get("btc_auto", 0.0)):.4f}
P&L USDC: {float(perf.agent_pnl_usdc.get("btc_auto", 0.0)):.4f}
Trade count: {int(perf.agent_trade_counts.get("btc_auto", 0))}
Drawdown pct: {perf.ensemble_drawdown_pct:.2f}
Consecutive losses: {perf.consecutive_losses}
Open positions: {perf.open_positions_count}
Balance USDC: {perf.balance_usdc}

## Market Context
BTC price: ${ctx.btc_price_usd:,.0f} ({ctx.btc_24h_change_pct:+.1f}% 24h)
Fear & Greed: {ctx.fear_greed_index} ({ctx.fear_greed_label})
Funding rate: {ctx.btc_funding_rate:.4f}
Realized vol 24h: {ctx.btc_realized_vol_24h:.3f}

## Current btc_auto config
{json.dumps(btc_auto_config, indent=2)}

## Safety Anchors
Current btc_auto.sizing.max_single_bet_usdc: {current_max_single}

## Allowed YAML patch paths
{json.dumps(sorted(BTC_AUTO_ALLOWED_PATCH_FIELDS), indent=2)}

Propose a conservative YAML patch for btc_auto only.
Only include fields that need to change.
"""

    def _build_live_trading_prompt(self, perf: Any, ctx: Any, current_config: dict[str, Any]) -> str:
        relevant_config = {
            key: current_config.get(key)
            for key in sorted(LIVE_TRADING_ALLOWED_PATCH_FIELDS)
            if key in current_config
        }
        current_order_max = current_config.get("order_max_usdc")
        return f"""
## Current Live Trading Runtime
Runtime status: {json.dumps(getattr(perf, "runtime_status", {}), indent=2)}
Open positions: {perf.open_positions_count}
Balance USDC: {perf.balance_usdc}

## Market Context
BTC price: ${ctx.btc_price_usd:,.0f} ({ctx.btc_24h_change_pct:+.1f}% 24h)
Fear & Greed: {ctx.fear_greed_index} ({ctx.fear_greed_label})
Funding rate: {ctx.btc_funding_rate:.4f}
Realized vol 24h: {ctx.btc_realized_vol_24h:.3f}

## Current live_trading control config
{json.dumps(relevant_config, indent=2)}

## Safety Anchors
Current order_max_usdc: {current_order_max}
If balance_usdc < 20, live trade position size is fixed at 1 USDC.
If balance_usdc >= 20, live trade sizing uses quarter Kelly.

## Allowed YAML patch paths
{json.dumps(sorted(LIVE_TRADING_ALLOWED_PATCH_FIELDS), indent=2)}

Propose a conservative YAML patch for live_trading only.
Only include fields that need to change.
"""

    def _parse_yaml_patch(self, text: str) -> dict[str, Any]:
        import yaml

        payload_text = text.strip()
        if payload_text.startswith("```"):
            payload_text = payload_text.removeprefix("```yaml").removeprefix("```").strip()
            if payload_text.endswith("```"):
                payload_text = payload_text[:-3].strip()
        try:
            payload = yaml.safe_load(payload_text) or {}
        except yaml.YAMLError:
            _LOGGER.warning("gemini_reasoner.invalid_yaml text_prefix=%r", payload_text[:200])
            return {}
        if not isinstance(payload, dict):
            _LOGGER.warning("gemini_reasoner.non_mapping_yaml type=%s", type(payload).__name__)
            return {}
        return {str(k): v for k, v in payload.items()}
