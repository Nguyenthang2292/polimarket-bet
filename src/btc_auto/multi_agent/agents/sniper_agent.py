from __future__ import annotations

import json
import inspect
import re
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

from src.btc_auto.multi_agent.base_agent import BaseAgent
from src.btc_auto.multi_agent.gemini_client import GeminiAgentClient
from src.btc_auto.multi_agent.models import AgentRuntimeConfig, AgentSignal, SignalDirection

RawSignalProvider = Callable[[], Awaitable[Any] | Any]


class SniperAgent(BaseAgent):
    GEMINI_FILTER_PROMPT = """
You are a technical signal validator for Polymarket prediction markets.
Given raw technical indicators computed for a binary prediction market,
assess whether the signal is likely to be a genuine edge or noise.

Note: these are prediction market prices (0-1), not traditional price charts.
RSI/EMA/MACD interpretations differ from equity markets.

Input is JSON with indicator values and computed signal.
Respond in valid JSON:
{
  "valid": true | false,
  "confidence_adjustment": -0.3 to +0.3,
  "reasoning": "<1 sentence>"
}
"""

    def __init__(
        self,
        *,
        interval: float,
        config: AgentRuntimeConfig,
        gemini_client: GeminiAgentClient | None,
        signal_engine: Any | None = None,
        raw_signal_provider: RawSignalProvider | None = None,
        name: str = "sniper",
    ) -> None:
        super().__init__(name=name, interval=interval, config=config)
        self._gemini = gemini_client
        self._signal_engine = signal_engine
        self._raw_signal_provider = raw_signal_provider

    async def evaluate(self) -> AgentSignal | None:
        raw_signal = await self._get_raw_signal()
        if raw_signal is None:
            return None

        direction = _to_direction(_read(raw_signal, "direction"))
        if direction is None:
            return None
        confidence = _clamp(_to_float(_read(raw_signal, "confidence"), 0.0), 0.0, 1.0)
        size = _to_float(_read(raw_signal, "size", _read(raw_signal, "size_usd", 0.0)), 0.0)
        market_id = str(_read(raw_signal, "market_id", "")).strip()
        if not market_id:
            return None

        metadata: dict[str, Any] = {"source": "signal_engine"}
        indicators = _read(raw_signal, "indicators", {})
        if isinstance(indicators, dict):
            metadata["indicators"] = indicators

        if bool(self.config.gemini_filter) and self._gemini is not None:
            raw_data = {
                "market_id": market_id,
                "yes_price": _read(raw_signal, "yes_price"),
                "rsi": _read(indicators, "rsi"),
                "ema_cross": _read(indicators, "ema_cross"),
                "macd": _read(indicators, "macd"),
                "volume_spike": _read(indicators, "volume_spike"),
                "computed_direction": direction.value,
                "computed_confidence": confidence,
            }
            response = await self._gemini.chat(
                self.GEMINI_FILTER_PROMPT,
                json.dumps(raw_data, ensure_ascii=True),
                enable_search=False,
            )
            verdict = _parse_filter_response(response)
            if verdict is None or not verdict["valid"]:
                return None
            confidence = _clamp(confidence + verdict["confidence_adjustment"], 0.0, 1.0)
            metadata["filter_reasoning"] = verdict["reasoning"]

        return AgentSignal(
            market_id=market_id,
            direction=direction,
            confidence=confidence,
            size=max(size, 0.0),
            timestamp=datetime.now(timezone.utc),
            ttl_seconds=self.config.signal_ttl_seconds,
            metadata=metadata,
        )

    async def _get_raw_signal(self) -> Any | None:
        if self._raw_signal_provider is not None:
            result = self._raw_signal_provider()
            if inspect.isawaitable(result):
                return await result
            return result
        if self._signal_engine is None:
            return None
        compute_async = getattr(self._signal_engine, "compute_async", None)
        if callable(compute_async):
            result = compute_async()
            if inspect.isawaitable(result):
                return await result
            return result
        return None


def _parse_filter_response(raw: str) -> dict[str, Any] | None:
    parsed = _parse_json(raw)
    if parsed is None:
        return None
    valid = bool(parsed.get("valid", False))
    adjustment = _clamp(_to_float(parsed.get("confidence_adjustment"), 0.0), -0.3, 0.3)
    reasoning = str(parsed.get("reasoning", "")).strip()
    return {
        "valid": valid,
        "confidence_adjustment": adjustment,
        "reasoning": reasoning,
    }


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
