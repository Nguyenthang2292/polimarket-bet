from __future__ import annotations

import json
import inspect
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable

from src.multi_agent.base_agent import BaseAgent
from src.multi_agent.gemini_client import GeminiAgentClient
from src.multi_agent.models import AgentRuntimeConfig, AgentSignal, SignalDirection

RawSignalProvider = Callable[[], Awaitable[Any] | Any]


class SniperAgent(BaseAgent):
    _RAW_CACHE_TTL_SECONDS = 2.0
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
        self._raw_cache: list[dict[str, Any]] = []
        self._raw_cache_expires_at: datetime | None = None

    async def evaluate(self) -> AgentSignal | None:
        raw_signals = await self._load_raw_signals()
        if not raw_signals:
            return None
        best = max(raw_signals, key=lambda item: _to_float(_read(item, "confidence", 0.0), 0.0))
        return await self._build_signal_from_raw(best)

    async def evaluate_market(
        self,
        market_id: str,
        *,
        context: dict[str, Any],
    ) -> AgentSignal | None:
        _ = context
        target = str(market_id).strip()
        if not target:
            return None
        raw_signals = await self._load_raw_signals()
        match = next(
            (item for item in raw_signals if str(_read(item, "market_id", "")).strip() == target),
            None,
        )
        if match is None:
            return None
        return await self._build_signal_from_raw(match)

    async def _build_signal_from_raw(self, raw_signal: dict[str, Any]) -> AgentSignal | None:
        market_id = str(_read(raw_signal, "market_id", "")).strip()
        if not market_id:
            self._logger.info("raw_signal_skip agent=%s reason=missing_market_id", self.name)
            return None
        direction = _to_direction(_read(raw_signal, "direction"))
        if direction is None:
            self._logger.info(
                "raw_signal_skip agent=%s market=%s reason=missing_direction",
                self.name,
                market_id,
            )
            return None

        confidence = _clamp(_to_float(_read(raw_signal, "confidence"), 0.0), 0.0, 1.0)
        size = _to_float(_read(raw_signal, "size", _read(raw_signal, "size_usd", 0.0)), 0.0)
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
            max(size, 0.0),
        )

        return AgentSignal(
            market_id=market_id,
            direction=direction,
            confidence=confidence,
            size=max(size, 0.0),
            timestamp=datetime.now(timezone.utc),
            ttl_seconds=self.config.signal_ttl_seconds,
            metadata=metadata,
        )

    async def _load_raw_signals(self) -> list[dict[str, Any]]:
        now = datetime.now(timezone.utc)
        if self._raw_cache_expires_at is not None and now < self._raw_cache_expires_at:
            return list(self._raw_cache)

        raw_signal = await self._get_raw_signal()
        parsed = _coerce_signal_list(raw_signal)
        if not parsed:
            self._logger.info("raw_signal_skip agent=%s reason=no_data", self.name)
        self._raw_cache = parsed
        self._raw_cache_expires_at = now + timedelta(seconds=self._RAW_CACHE_TTL_SECONDS)
        return list(parsed)

    async def _get_raw_signal(self) -> Any | None:
        if self._raw_signal_provider is not None:
            get_candidates = getattr(self._raw_signal_provider, "get_candidates", None)
            if callable(get_candidates):
                result = get_candidates()
                if inspect.isawaitable(result):
                    candidates = await result
                else:
                    candidates = result
                converted: list[dict[str, Any]] = []
                for candidate in candidates:
                    if not isinstance(candidate, dict):
                        market_id = str(getattr(candidate, "market_id", "")).strip()
                        metadata = getattr(candidate, "metadata", {})
                        yes_price = getattr(candidate, "yes_price", None)
                    else:
                        market_id = str(candidate.get("market_id", "")).strip()
                        metadata = candidate.get("metadata", {})
                        yes_price = candidate.get("yes_price")
                    if not market_id:
                        continue
                    converted.append(
                        {
                            "market_id": market_id,
                            "direction": _read(metadata, "direction"),
                            "confidence": _read(metadata, "confidence"),
                            "size": _read(metadata, "size", 0.0),
                            "yes_price": yes_price,
                            "indicators": _read(metadata, "indicators", {}),
                        }
                    )
                return converted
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


def _coerce_signal_list(raw_signal: Any) -> list[dict[str, Any]]:
    if raw_signal is None:
        return []
    if isinstance(raw_signal, dict):
        return [raw_signal]
    if isinstance(raw_signal, list):
        return [item for item in raw_signal if isinstance(item, dict)]
    if isinstance(raw_signal, tuple):
        return [item for item in raw_signal if isinstance(item, dict)]
    return []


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
