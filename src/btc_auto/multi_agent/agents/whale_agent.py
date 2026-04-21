from __future__ import annotations

import json
import inspect
import re
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

from src.btc_auto.multi_agent.base_agent import BaseAgent
from src.btc_auto.multi_agent.gemini_client import GeminiAgentClient
from src.btc_auto.multi_agent.models import AgentRuntimeConfig, AgentSignal, SignalDirection

WhaleDataProvider = Callable[[], Awaitable[list[Any]]]


class WhaleAgent(BaseAgent):
    SYSTEM_PROMPT = """
You are a Polymarket smart-money tracker analyzing on-chain wallet behavior.
Given recent large wallet transactions (size > $500) from top-performing wallets,
identify if their collective positioning signals a high-conviction trade.

Use web search if you need broader context about the market topic.

Respond in valid JSON:
{
  "direction": "YES" | "NO" | "SKIP",
  "confidence": 0.0-1.0,
  "size_usd": <suggested size>,
  "whale_count": <number of whales aligned>,
  "reasoning": "<1-2 sentences>"
}
"""

    def __init__(
        self,
        *,
        interval: float,
        config: AgentRuntimeConfig,
        gemini_client: GeminiAgentClient | None,
        whale_data_provider: WhaleDataProvider | None = None,
        name: str = "whale_hunter",
    ) -> None:
        super().__init__(name=name, interval=interval, config=config)
        self._gemini = gemini_client
        self._whale_data_provider = whale_data_provider

    async def evaluate(self) -> AgentSignal | None:
        if self._gemini is None or self._whale_data_provider is None:
            return None

        rows_result = self._whale_data_provider()
        if inspect.isawaitable(rows_result):
            rows = await rows_result
        else:
            rows = rows_result
        for row in rows:
            market_id = str(_get_field(row, "market_id", "")).strip()
            if not market_id:
                continue
            question = str(_get_field(row, "question", "")).strip()
            whale_count = int(_safe_float(_get_field(row, "whale_count", 0), 0.0))
            yes_price = _safe_float(_get_field(row, "yes_price", 0.0), 0.0)
            prompt = (
                f"Market: {question}\n"
                f"Current YES price: {yes_price:.2%}\n"
                f"Aligned whale_count: {whale_count}\n"
                "Assess if this whale flow implies a high-conviction signal."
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
            parsed_whale_count = int(_safe_float(parsed.get("whale_count"), float(whale_count)))
            reasoning = str(parsed.get("reasoning", "")).strip()
            return AgentSignal(
                market_id=market_id,
                direction=direction,
                confidence=confidence,
                size=size,
                timestamp=datetime.now(timezone.utc),
                ttl_seconds=self.config.signal_ttl_seconds,
                metadata={
                    "reasoning": reasoning,
                    "whale_count": parsed_whale_count,
                },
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
