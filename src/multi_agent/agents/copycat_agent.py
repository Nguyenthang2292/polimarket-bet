from __future__ import annotations

import json
import inspect
import re
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

from src.multi_agent.base_agent import BaseAgent
from src.multi_agent.gemini_client import GeminiAgentClient
from src.multi_agent.models import AgentRuntimeConfig, AgentSignal, SignalDirection

RawSignalProvider = Callable[[], Awaitable[Any] | Any]


class CopycatAgent(BaseAgent):
    GEMINI_FILTER_PROMPT = """
You are a copy-trade signal validator for Polymarket.
Given a wallet transaction and current market conditions,
assess if this wallet's move is worth copying right now.
Consider: market liquidity, time to resolution, recent wallet performance.

Respond in valid JSON:
{
  "valid": true | false,
  "confidence_adjustment": -0.2 to +0.2,
  "reasoning": "<1 sentence>"
}
"""

    def __init__(
        self,
        *,
        interval: float,
        config: AgentRuntimeConfig,
        gemini_client: GeminiAgentClient | None,
        raw_signal_provider: RawSignalProvider | None = None,
        name: str = "copycat",
    ) -> None:
        super().__init__(name=name, interval=interval, config=config)
        self._gemini = gemini_client
        self._raw_signal_provider = raw_signal_provider

    async def evaluate(self) -> AgentSignal | None:
        raw_signal = await self._get_raw_signal()
        if raw_signal is None:
            return None
        return await self._build_signal_from_raw(raw_signal)

    async def evaluate_market(
        self,
        market_id: str,
        *,
        context: dict[str, Any],
    ) -> AgentSignal | None:
        _ = context
        raw_signal = await self._get_raw_signal_for_market(market_id)
        if raw_signal is None:
            return None
        return await self._build_signal_from_raw(raw_signal)

    async def _build_signal_from_raw(self, raw_signal: Any) -> AgentSignal | None:
        market_id = str(_read(raw_signal, "market_id", "")).strip()
        direction = _to_direction(_read(raw_signal, "direction"))
        if not market_id or direction is None:
            self._logger.info(
                "raw_signal_skip agent=%s market=%s reason=missing_fields",
                self.name,
                market_id or "?",
            )
            return None

        confidence = _clamp(_to_float(_read(raw_signal, "confidence"), 0.0), 0.0, 1.0)
        size = max(_to_float(_read(raw_signal, "size", _read(raw_signal, "size_usd", 0.0)), 0.0), 0.0)
        metadata: dict[str, Any] = {
            "wallet": str(_read(raw_signal, "wallet", "")).strip(),
        }

        if bool(self.config.gemini_filter) and self._gemini is not None:
            response = await self._gemini.chat(
                self.GEMINI_FILTER_PROMPT,
                json.dumps(_as_dict(raw_signal), ensure_ascii=True),
                enable_search=False,
            )
            verdict = _parse_filter_response(response)
            if verdict is None or not verdict["valid"]:
                self._logger.info(
                    "gemini_filter_result agent=%s market=%s result=BLOCK adjustment=0.0000",
                    self.name,
                    market_id,
                )
                return None
            confidence = _clamp(confidence + verdict["confidence_adjustment"], 0.0, 1.0)
            metadata["filter_reasoning"] = verdict["reasoning"]
            self._logger.info(
                "gemini_filter_result agent=%s market=%s result=PASS adjustment=%.4f",
                self.name,
                market_id,
                verdict["confidence_adjustment"],
            )

        self._logger.info(
            "raw_signal agent=%s market=%s direction=%s confidence=%.4f size=%.4f",
            self.name,
            market_id,
            direction.value,
            confidence,
            size,
        )

        return AgentSignal(
            market_id=market_id,
            direction=direction,
            confidence=confidence,
            size=size,
            timestamp=datetime.now(timezone.utc),
            ttl_seconds=self.config.signal_ttl_seconds,
            metadata=metadata,
        )

    async def _get_raw_signal(self) -> Any | None:
        if self._raw_signal_provider is None:
            self._logger.info("raw_signal_skip agent=%s reason=no_provider", self.name)
            return None
        value = self._raw_signal_provider()
        if inspect.isawaitable(value):
            return await value
        return value

    async def _get_raw_signal_for_market(self, market_id: str) -> Any | None:
        if self._raw_signal_provider is None:
            return None
        target = str(market_id).strip()
        if not target:
            return None

        get_market_signal = getattr(self._raw_signal_provider, "get_market_signal", None)
        if callable(get_market_signal):
            value = get_market_signal(
                target,
                cache_window_seconds=max(int(self.config.evaluate_cache_window_seconds), 1),
                pull_timeout_seconds=max(float(self.config.evaluate_pull_timeout_seconds), 0.1),
            )
            market_signal = await value if inspect.isawaitable(value) else value
            if market_signal is not None:
                return market_signal

        pop_signal = getattr(self._raw_signal_provider, "pop_signal_for_market", None)
        if callable(pop_signal):
            value = pop_signal(target)
            return await value if inspect.isawaitable(value) else value

        get_candidates = getattr(self._raw_signal_provider, "get_candidates", None)
        if callable(get_candidates):
            value = get_candidates()
            candidates = await value if inspect.isawaitable(value) else value
            for candidate in candidates:
                candidate_id = str(_read(candidate, "market_id", "")).strip()
                if candidate_id != target:
                    continue
                metadata = _read(candidate, "metadata", {})
                return {
                    "market_id": candidate_id,
                    "direction": _read(metadata, "direction"),
                    "confidence": _read(metadata, "confidence", _read(candidate, "base_score", 0.0)),
                    "size": _read(metadata, "size", 0.0),
                    "wallet": _read(metadata, "wallet", ""),
                }
            return None

        raw = await self._get_raw_signal()
        for item in _coerce_signal_list(raw):
            if str(_read(item, "market_id", "")).strip() == target:
                return item
        return None


def _parse_filter_response(raw: str) -> dict[str, Any] | None:
    parsed = _parse_json(raw)
    if parsed is None:
        return None
    return {
        "valid": bool(parsed.get("valid", False)),
        "confidence_adjustment": _clamp(
            _to_float(parsed.get("confidence_adjustment"), 0.0), -0.2, 0.2
        ),
        "reasoning": str(parsed.get("reasoning", "")).strip(),
    }


def _as_dict(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if hasattr(value, "__dict__"):
        return dict(value.__dict__)
    keys = ("market_id", "direction", "confidence", "size", "size_usd", "wallet")
    return {key: _read(value, key) for key in keys}


def _coerce_signal_list(raw_signal: Any) -> list[Any]:
    if raw_signal is None:
        return []
    if isinstance(raw_signal, (list, tuple)):
        return list(raw_signal)
    return [raw_signal]


def _parse_json(raw: str) -> dict[str, Any] | None:
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        obj = json.loads(text)
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if not match:
            return None
        try:
            obj = json.loads(match.group(0))
        except json.JSONDecodeError:
            return None
        return obj if isinstance(obj, dict) else None


def _read(payload: Any, key: str, default: Any = None) -> Any:
    if isinstance(payload, dict):
        return payload.get(key, default)
    return getattr(payload, key, default)


def _to_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _to_direction(value: Any) -> SignalDirection | None:
    if isinstance(value, SignalDirection):
        return value
    text = str(value or "").strip().upper()
    if text == "YES":
        return SignalDirection.YES
    if text == "NO":
        return SignalDirection.NO
    return None
