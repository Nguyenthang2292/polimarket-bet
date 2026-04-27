from __future__ import annotations

import json
import inspect
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable

from src.multi_agent.base_agent import BaseAgent
from src.multi_agent.gemini_client import GeminiAgentClient
from src.multi_agent.models import AgentRuntimeConfig, AgentSignal, SignalDirection

MarketProvider = Callable[[], Awaitable[list[Any]]]


class NewsAgent(BaseAgent):
    _MARKET_CACHE_TTL_SECONDS = 2.0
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
        self._market_cache: dict[str, dict[str, Any]] = {}
        self._market_cache_expires_at: datetime | None = None

    async def evaluate(self) -> AgentSignal | None:
        if self._gemini is None or self._market_provider is None:
            self._logger.info("raw_signal_skip agent=%s reason=no_provider", self.name)
            return None

        markets = await self._load_market_map()
        for market in markets.values():
            signal = await self._evaluate_market_payload(market)
            if signal is not None:
                return signal
        return None

    async def evaluate_market(
        self,
        market_id: str,
        *,
        context: dict[str, Any],
    ) -> AgentSignal | None:
        _ = context
        if self._gemini is None or self._market_provider is None:
            self._logger.info("raw_signal_skip agent=%s reason=no_provider", self.name)
            return None
        target = str(market_id).strip()
        if not target:
            return None
        market = (await self._load_market_map()).get(target)
        if market is None:
            return None
        return await self._evaluate_market_payload(market)

    async def _load_market_map(self) -> dict[str, dict[str, Any]]:
        now = datetime.now(timezone.utc)
        if self._market_cache_expires_at is not None and now < self._market_cache_expires_at:
            return dict(self._market_cache)

        markets: list[dict[str, Any]] = []
        get_candidates = getattr(self._market_provider, "get_candidates", None)
        if callable(get_candidates):
            candidates_result = get_candidates()
            if inspect.isawaitable(candidates_result):
                candidates = await candidates_result
            else:
                candidates = candidates_result
            for candidate in candidates:
                market_id = str(_get_field(candidate, "market_id", "")).strip()
                if not market_id:
                    continue
                metadata = _get_field(candidate, "metadata", {})
                markets.append(
                    {
                        "id": market_id,
                        "question": str(_get_field(metadata, "question", "")).strip(),
                        "yes_price": _safe_float(_get_field(candidate, "yes_price", 0.0), 0.0),
                        "end_date": str(_get_field(metadata, "end_date", "")).strip(),
                    }
                )
        else:
            markets_result = self._market_provider()
            if inspect.isawaitable(markets_result):
                loaded = await markets_result
            else:
                loaded = markets_result
            for market in loaded:
                markets.append(
                    {
                        "id": str(_get_field(market, "id", "")).strip(),
                        "question": str(_get_field(market, "question", "")).strip(),
                        "yes_price": _safe_float(_get_field(market, "yes_price", 0.0), 0.0),
                        "end_date": str(_get_field(market, "end_date", "")).strip(),
                    }
                )

        self._market_cache = {item["id"]: item for item in markets if item.get("id")}
        self._market_cache_expires_at = now + timedelta(seconds=self._MARKET_CACHE_TTL_SECONDS)
        return dict(self._market_cache)

    async def _evaluate_market_payload(self, market: dict[str, Any]) -> AgentSignal | None:
        market_id = str(_get_field(market, "id", "")).strip()
        if not market_id:
            self._logger.info("raw_signal_skip agent=%s reason=missing_market_id", self.name)
            return None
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
            self._logger.info(
                "raw_signal_skip agent=%s market=%s reason=invalid_response",
                self.name,
                market_id,
            )
            return None

        direction_text = str(parsed.get("direction", "")).strip().upper()
        if direction_text == "SKIP":
            self._logger.info(
                "raw_signal_skip agent=%s market=%s reason=model_skip",
                self.name,
                market_id,
            )
            return None
        direction = _to_signal_direction(direction_text)
        if direction is None:
            self._logger.info(
                "raw_signal_skip agent=%s market=%s reason=missing_direction",
                self.name,
                market_id,
            )
            return None

        confidence = _clamp(_safe_float(parsed.get("confidence"), 0.0), 0.0, 1.0)
        size = max(_safe_float(parsed.get("size_usd"), 0.0), 0.0)
        reasoning = str(parsed.get("reasoning", "")).strip()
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
            metadata={"reasoning": reasoning},
        )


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
