from __future__ import annotations

import json
import inspect
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable

from src.multi_agent.base_agent import BaseAgent
from src.multi_agent.gemini_client import GeminiAgentClient
from src.multi_agent.models import AgentRuntimeConfig, AgentSignal, SignalDirection

WhaleDataProvider = Callable[[], Awaitable[list[Any]]]


class WhaleAgent(BaseAgent):
    _ROW_CACHE_TTL_SECONDS = 2.0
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
        self._row_cache: dict[str, dict[str, Any]] = {}
        self._row_cache_expires_at: datetime | None = None

    async def evaluate(self) -> AgentSignal | None:
        if self._gemini is None or self._whale_data_provider is None:
            self._logger.info("raw_signal_skip agent=%s reason=no_provider", self.name)
            return None

        rows = await self._load_rows_map()
        for row in rows.values():
            signal = await self._evaluate_row(row)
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
        if self._gemini is None or self._whale_data_provider is None:
            self._logger.info("raw_signal_skip agent=%s reason=no_provider", self.name)
            return None
        target = str(market_id).strip()
        if not target:
            return None

        get_market_snapshot = getattr(self._whale_data_provider, "get_market_snapshot", None)
        if callable(get_market_snapshot):
            snapshot_value = get_market_snapshot(
                target,
                cache_window_seconds=max(int(self.config.evaluate_cache_window_seconds), 1),
                pull_timeout_seconds=max(float(self.config.evaluate_pull_timeout_seconds), 0.1),
            )
            snapshot = await snapshot_value if inspect.isawaitable(snapshot_value) else snapshot_value
            if isinstance(snapshot, dict):
                row = {
                    "market_id": target,
                    "question": str(_get_field(snapshot, "question", "")).strip(),
                    "whale_count": int(_safe_float(_get_field(snapshot, "whale_count", 0), 0.0)),
                    "yes_price": _safe_float(_get_field(snapshot, "yes_price", 0.0), 0.0),
                }
                return await self._evaluate_row(row)
            # Snapshot unavailable — abstain rather than doing an unbounded full-market scan.
            self._logger.info(
                "raw_signal_skip agent=%s market=%s reason=snapshot_unavailable",
                self.name,
                target,
            )
            return None

        row = (await self._load_rows_map()).get(target)
        if row is None:
            return None
        return await self._evaluate_row(row)

    async def _load_rows_map(self) -> dict[str, dict[str, Any]]:
        now = datetime.now(timezone.utc)
        if self._row_cache_expires_at is not None and now < self._row_cache_expires_at:
            return dict(self._row_cache)

        rows: list[dict[str, Any]] = []
        get_candidates = getattr(self._whale_data_provider, "get_candidates", None)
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
                rows.append(
                    {
                        "market_id": market_id,
                        "question": str(_get_field(metadata, "question", "")).strip(),
                        "whale_count": int(_safe_float(_get_field(metadata, "whale_count", 0), 0.0)),
                        "yes_price": _safe_float(_get_field(candidate, "yes_price", 0.0), 0.0),
                    }
                )
        else:
            rows_result = self._whale_data_provider()
            if inspect.isawaitable(rows_result):
                loaded = await rows_result
            else:
                loaded = rows_result
            for row in loaded:
                rows.append(
                    {
                        "market_id": str(_get_field(row, "market_id", "")).strip(),
                        "question": str(_get_field(row, "question", "")).strip(),
                        "whale_count": int(_safe_float(_get_field(row, "whale_count", 0), 0.0)),
                        "yes_price": _safe_float(_get_field(row, "yes_price", 0.0), 0.0),
                    }
                )

        self._row_cache = {item["market_id"]: item for item in rows if item.get("market_id")}
        self._row_cache_expires_at = now + timedelta(seconds=self._ROW_CACHE_TTL_SECONDS)
        return dict(self._row_cache)

    async def _evaluate_row(self, row: dict[str, Any]) -> AgentSignal | None:
        market_id = str(_get_field(row, "market_id", "")).strip()
        if not market_id:
            self._logger.info("raw_signal_skip agent=%s reason=missing_market_id", self.name)
            return None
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
        parsed_whale_count = int(_safe_float(parsed.get("whale_count"), float(whale_count)))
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
            metadata={
                "reasoning": reasoning,
                "whale_count": parsed_whale_count,
            },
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
