from __future__ import annotations

import json
import inspect
import re
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

from src.btc_auto.multi_agent.base_agent import BaseAgent
from src.btc_auto.multi_agent.gemini_client import GeminiAgentClient
from src.btc_auto.multi_agent.models import AgentRuntimeConfig, AgentSignal, SignalDirection

MarketProvider = Callable[[], Awaitable[list[Any]]]


class NewsAgent(BaseAgent):
    SYSTEM_PROMPT = """
You are a Polymarket trading analyst specializing in news-driven market movements.
Given recent news headlines and current market odds, identify if there is a high-conviction
trading signal. Be concise and decisive.

You have access to web search - use it to verify breaking news before forming a view.

Always respond in valid JSON:
{
  "direction": "YES" | "NO" | "SKIP",
  "confidence": 0.0-1.0,
  "size_usd": <suggested position size>,
  "reasoning": "<1-2 sentences>"
}
Return SKIP if no clear edge exists.
"""

    def __init__(
        self,
        *,
        interval: float,
        config: AgentRuntimeConfig,
        gemini_client: GeminiAgentClient | None,
        market_provider: MarketProvider | None = None,
        name: str = "news_reader",
    ) -> None:
        super().__init__(name=name, interval=interval, config=config)
        self._gemini = gemini_client
        self._market_provider = market_provider

    async def evaluate(self) -> AgentSignal | None:
        if self._gemini is None or self._market_provider is None:
            return None

        markets_result = self._market_provider()
        if inspect.isawaitable(markets_result):
            markets = await markets_result
        else:
            markets = markets_result
        for market in markets:
            market_id = str(_get_field(market, "id", "")).strip()
            if not market_id:
                continue
            question = str(_get_field(market, "question", "")).strip()
            yes_price = _safe_float(_get_field(market, "yes_price", 0.0), 0.0)
            end_date = str(_get_field(market, "end_date", "")).strip()
            prompt = (
                f"Market: {question}\n"
                f"Current YES price: {yes_price:.2%}\n"
                f"Resolution date: {end_date}\n"
                "Search for recent news about this market and assess the signal."
            )
            raw = await self._gemini.chat(
                self.SYSTEM_PROMPT,
                prompt,
                enable_search=bool(self.config.enable_search),
            )
            parsed = _parse_json_response(raw)
            if parsed is None:
                continue

            direction_text = str(parsed.get("direction", "")).strip().upper()
            if direction_text == "SKIP":
                return None
            direction = _to_signal_direction(direction_text)
            if direction is None:
                continue

            confidence = _clamp(_safe_float(parsed.get("confidence"), 0.0), 0.0, 1.0)
            size = max(_safe_float(parsed.get("size_usd"), 0.0), 0.0)
            reasoning = str(parsed.get("reasoning", "")).strip()
            return AgentSignal(
                market_id=market_id,
                direction=direction,
                confidence=confidence,
                size=size,
                timestamp=datetime.now(timezone.utc),
                ttl_seconds=self.config.signal_ttl_seconds,
                metadata={"reasoning": reasoning},
            )
        return None


def _parse_json_response(raw: str) -> dict[str, Any] | None:
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if not match:
            return None
        try:
            parsed = json.loads(match.group(0))
        except json.JSONDecodeError:
            return None
        return parsed if isinstance(parsed, dict) else None


def _to_signal_direction(value: str) -> SignalDirection | None:
    if value == "YES":
        return SignalDirection.YES
    if value == "NO":
        return SignalDirection.NO
    return None


def _safe_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _get_field(payload: Any, key: str, default: Any) -> Any:
    if isinstance(payload, dict):
        return payload.get(key, default)
    return getattr(payload, key, default)
