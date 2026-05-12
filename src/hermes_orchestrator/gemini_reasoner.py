from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from typing import Any, Literal

from src.hermes_orchestrator.hard_limit_validator import (
    BTC_AUTO_ALLOWED_PATCH_FIELDS as VALIDATOR_BTC_AUTO_ALLOWED_PATCH_FIELDS,
    LIVE_TRADING_ALLOWED_PATCH_FIELDS as VALIDATOR_LIVE_TRADING_ALLOWED_PATCH_FIELDS,
    MULTI_AGENT_ALLOWED_PATCH_FIELDS as VALIDATOR_MULTI_AGENT_ALLOWED_PATCH_FIELDS,
)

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


def _allowed_patch_fields(target: Literal["multi_agent", "btc_auto", "live_trading"]) -> list[str]:
    if target == "btc_auto":
        return sorted(VALIDATOR_BTC_AUTO_ALLOWED_PATCH_FIELDS)
    if target == "live_trading":
        return sorted(VALIDATOR_LIVE_TRADING_ALLOWED_PATCH_FIELDS)
    return sorted(VALIDATOR_MULTI_AGENT_ALLOWED_PATCH_FIELDS)


LIVE_TRADING_FIELD_NAMES = frozenset(
    path.removeprefix("live_trade.")
    for path in VALIDATOR_LIVE_TRADING_ALLOWED_PATCH_FIELDS
    if "." not in path or path.startswith("live_trade.")
)

MULTI_AGENT_ALLOWED_PATCH_FIELDS = VALIDATOR_MULTI_AGENT_ALLOWED_PATCH_FIELDS
BTC_AUTO_ALLOWED_PATCH_FIELDS = VALIDATOR_BTC_AUTO_ALLOWED_PATCH_FIELDS
LIVE_TRADING_ALLOWED_PATCH_FIELDS = VALIDATOR_LIVE_TRADING_ALLOWED_PATCH_FIELDS


def _find_nested_key(node: dict[str, Any], key: str) -> tuple[bool, Any]:
    if key in node:
        return True, node[key]
    for value in node.values():
        if isinstance(value, dict):
            found, nested = _find_nested_key(value, key)
            if found:
                return True, nested
    return False, None


def _live_config_value(current_config: dict[str, Any], key: str, default: Any = None) -> Any:
    live_config = current_config.get("live_trade")
    if isinstance(live_config, dict):
        found, value = _find_nested_key(live_config, key)
        if found:
            return value
    return current_config.get(key, default)


def _live_config_has(current_config: dict[str, Any], key: str) -> bool:
    live_config = current_config.get("live_trade")
    if isinstance(live_config, dict):
        found, _ = _find_nested_key(live_config, key)
        if found:
            return True
    return key in current_config


AUTO_MODEL_VALUES = {"", "auto", "latest", "newest"}
DEFAULT_AUTO_MODEL = "auto"
GEMINI_TEXT_MODEL_FALLBACKS = [
    "gemini-3.1-pro-preview",
    "gemini-3-pro-preview",
    "gemini-3-flash-preview",
    "gemini-2.5-pro",
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
]
NON_TEXT_MODEL_TOKENS = (
    "audio",
    "banana",
    "deep-research",
    "embedding",
    "image",
    "imagen",
    "live",
    "lyria",
    "native-audio",
    "robotics",
    "tts",
    "veo",
)


class GeminiReasoner:
    def __init__(
        self,
        api_key: str,
        model: str | None = None,
        *,
        client: Any | None = None,
        target: Literal["multi_agent", "btc_auto", "live_trading"] = "multi_agent",
    ) -> None:
        if not api_key:
            raise ValueError("GEMINI_TEXT_API_KEY is required")
        self._client_is_injected = client is not None
        self._client = client or self._build_client(api_key)
        requested_model = (
            model
            if model is not None
            else os.getenv("HERMES_ORCHESTRATOR_GEMINI_MODEL")
            or os.getenv("GEMINI_TEXT_MODEL")
            or DEFAULT_AUTO_MODEL
        )
        self._requested_model = requested_model.strip()
        self._model = self._requested_model or DEFAULT_AUTO_MODEL
        self._resolved_model: str | None = None
        self._resolve_lock: asyncio.Lock | None = None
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
        model = await self._resolve_model_name()
        response = await self._generate_content(prompt=prompt, system_prompt=system_prompt, model=model)
        return self._parse_yaml_patch(response.text or "")

    async def _generate_content(self, *, prompt: str, system_prompt: str, model: str) -> Any:
        config = None if self._client_is_injected else self._build_generate_config(system_prompt)
        try:
            _LOGGER.info(
                "gemini_api_call.started provider=gemini operation=orchestrator_propose_patch call_source=hermes model=%s",
                model,
            )
            return await self._client.aio.models.generate_content(
                model=model,
                contents=prompt,
                config=config,
            )
        except Exception as exc:
            if self._requested_model.lower() not in AUTO_MODEL_VALUES or not self._is_model_unavailable_error(exc):
                raise

            last_exc: Exception = exc
            for fallback in [item for item in GEMINI_TEXT_MODEL_FALLBACKS if item != model]:
                _LOGGER.warning(
                    "gemini_reasoner.model_unavailable model=%s fallback_model=%s error=%s",
                    model,
                    fallback,
                    last_exc,
                )
                async with self._get_or_create_lock():
                    self._resolved_model = fallback
                    self._model = fallback
                try:
                    _LOGGER.info(
                        "gemini_api_call.started provider=gemini operation=orchestrator_propose_patch call_source=hermes model=%s",
                        fallback,
                    )
                    return await self._client.aio.models.generate_content(
                        model=fallback,
                        contents=prompt,
                        config=config,
                    )
                except Exception as fallback_exc:
                    if not self._is_model_unavailable_error(fallback_exc):
                        raise
                    last_exc = fallback_exc
            raise last_exc

    @staticmethod
    def _build_client(api_key: str) -> Any:
        try:
            from google import genai  # type: ignore[import-not-found]
        except ImportError as exc:
            raise ImportError("google-genai package is required for GeminiReasoner") from exc
        return genai.Client(api_key=api_key)

    @staticmethod
    def _build_generate_config(system_prompt: str) -> Any:
        try:
            from google.genai import types  # type: ignore[import-not-found]
        except ImportError as exc:
            raise ImportError("google-genai package is required for GeminiReasoner") from exc
        return types.GenerateContentConfig(system_instruction=system_prompt)

    async def _resolve_model_name(self) -> str:
        if self._resolved_model is not None:
            return self._resolved_model

        if self._requested_model.lower() not in AUTO_MODEL_VALUES:
            self._resolved_model = self._requested_model
            self._model = self._resolved_model
            return self._resolved_model

        async with self._get_or_create_lock():
            if self._resolved_model is not None:
                return self._resolved_model
            try:
                self._resolved_model = await self._discover_latest_text_model()
            except Exception as exc:
                self._resolved_model = GEMINI_TEXT_MODEL_FALLBACKS[0]
                _LOGGER.warning(
                    "gemini_reasoner.auto_model_discovery_failed fallback_model=%s error=%s",
                    self._resolved_model,
                    exc,
                )
            self._model = self._resolved_model
            _LOGGER.info("gemini_reasoner.model_resolved requested=%s resolved=%s", self._requested_model, self._model)
            return self._resolved_model

    def _get_or_create_lock(self) -> asyncio.Lock:
        lock = self._resolve_lock
        if lock is None:
            lock = asyncio.Lock()
            self._resolve_lock = lock
        return lock

    async def _discover_latest_text_model(self) -> str:
        candidates: list[str] = []
        pager = await self._client.aio.models.list()
        async for item in pager:
            name = getattr(item, "name", None)
            if not isinstance(name, str):
                continue
            model_name = name.rsplit("/", maxsplit=1)[-1]
            if not self._is_text_generation_model(model_name, item):
                continue
            candidates.append(model_name)

        if not candidates:
            raise ValueError("No Gemini text generation model returned by models.list()")
        return max(candidates, key=self._model_rank)

    @classmethod
    def _is_text_generation_model(cls, model_name: str, model: Any) -> bool:
        normalized = model_name.lower()
        if not re.match(r"^gemini-\d", normalized):
            return False
        if any(token in normalized for token in NON_TEXT_MODEL_TOKENS):
            return False
        if not any(token in normalized for token in ("pro", "flash")):
            return False
        return cls._supports_generate_content(model)

    @staticmethod
    def _supports_generate_content(model: Any) -> bool:
        methods = getattr(model, "supported_generation_methods", None)
        if methods is None:
            methods = getattr(model, "supportedGenerationMethods", None)
        if not isinstance(methods, list):
            return True
        normalized = {str(method).strip().lower() for method in methods}
        return "generatecontent" in normalized

    @staticmethod
    def _model_rank(model_name: str) -> tuple[int, ...]:
        normalized = model_name.lower()
        match = re.match(r"^gemini-(\d+)(?:\.(\d+))?", normalized)
        if match is None:
            return (0, 0, 0, 0)

        major = int(match.group(1))
        minor = int(match.group(2) or 0)
        if "pro" in normalized:
            tier = 30
        elif "flash-lite" in normalized or "lite" in normalized:
            tier = 10
        elif "flash" in normalized:
            tier = 20
        else:
            tier = 0
        preview_bonus = 1 if any(token in normalized for token in ("preview", "exp", "experimental")) else 0
        release_numbers = tuple(int(token) for token in re.findall(r"\d+", normalized)[2:])
        return (major, minor, tier, preview_bonus, *release_numbers)

    @staticmethod
    def _is_model_unavailable_error(exc: Exception) -> bool:
        text = str(exc).upper()
        return any(marker in text for marker in ("404", "NOT_FOUND", "DOES NOT SUPPORT", "UNSUPPORTED"))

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
{json.dumps(_allowed_patch_fields("multi_agent"), indent=2)}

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
{json.dumps(_allowed_patch_fields("btc_auto"), indent=2)}

Propose a conservative YAML patch for btc_auto only.
Only include fields that need to change.
"""

    def _build_live_trading_prompt(self, perf: Any, ctx: Any, current_config: dict[str, Any]) -> str:
        relevant_config = {
            key: _live_config_value(current_config, key)
            for key in sorted(LIVE_TRADING_FIELD_NAMES)
            if _live_config_has(current_config, key)
        }
        current_order_max = _live_config_value(current_config, "order_max_usdc")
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
{json.dumps(_allowed_patch_fields("live_trading"), indent=2)}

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
