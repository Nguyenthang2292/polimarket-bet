from __future__ import annotations

import json
import inspect
import re
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

from src.multi_agent.base_agent import BaseAgent
from src.multi_agent.gemini_client import GeminiAgentClient
from src.multi_agent.models import AgentRuntimeConfig, AgentSignal, SignalDirection

ReaderContextProvider = Callable[[], Awaitable[list[Any]]]


class ReaderAgent(BaseAgent):
    SYSTEM_PROMPT = """
You are a Polymarket analyst specializing in official documents: SEC filings,
CBO reports, court rulings, and government publications.
Given retrieved document excerpts and the market question, determine the likely outcome
based on the documented evidence.

Respond in valid JSON:
{
  "direction": "YES" | "NO" | "SKIP",
  "confidence": 0.0-1.0,
  "size_usd": <suggested size>,
  "key_evidence": "<the specific text that drives the signal>",
  "reasoning": "<1-2 sentences>"
}
Only signal when document evidence is direct and unambiguous (confidence >= 0.7).
"""

    def __init__(
        self,
        *,
        interval: float,
        config: AgentRuntimeConfig,
        gemini_client: GeminiAgentClient | None,
        context_provider: ReaderContextProvider | None = None,
        name: str = "reader",
    ) -> None:
        super().__init__(name=name, interval=interval, config=config)
        self._gemini = gemini_client
        self._context_provider = context_provider

    async def evaluate(self) -> AgentSignal | None:
        if self._gemini is None or self._context_provider is None:
            return None

        payloads = await self._load_payloads()
        for payload in payloads:
            signal = await self._evaluate_payload(payload)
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
        if self._gemini is None or self._context_provider is None:
            return None
        target = str(market_id).strip()
        if not target:
            return None
        for payload in await self._load_payloads():
            if str(_get_field(payload, "market_id", "")).strip() != target:
                continue
            return await self._evaluate_payload(payload)
        return None

    async def _load_payloads(self) -> list[Any]:
        payload_result = self._context_provider()
        if inspect.isawaitable(payload_result):
            loaded = await payload_result
        else:
            loaded = payload_result
        return list(loaded or [])

    async def _evaluate_payload(self, payload: Any) -> AgentSignal | None:
        market_id = str(_get_field(payload, "market_id", "")).strip()
        if not market_id:
            return None
        question = str(_get_field(payload, "question", "")).strip()
        evidence_payload = _normalize_evidence(_get_field(payload, "evidence", []))
        if not evidence_payload:
            return None
        evidence_text = "\n".join(f"- {item}" for item in evidence_payload[:10])
        prompt = (
            f"Market question: {question}\n"
            f"Document excerpts:\n{evidence_text}\n\n"
            "Return only JSON."
        )
        raw = await self._gemini.chat(
            self.SYSTEM_PROMPT,
            prompt,
            enable_search=bool(self.config.enable_search),
        )
        parsed = _parse_json_response(raw)
        if parsed is None:
            return None

        direction_text = str(parsed.get("direction", "")).strip().upper()
        if direction_text == "SKIP":
            return None
        direction = _to_signal_direction(direction_text)
        if direction is None:
            return None

        confidence = _clamp(_safe_float(parsed.get("confidence"), 0.0), 0.0, 1.0)
        size = max(_safe_float(parsed.get("size_usd"), 0.0), 0.0)
        key_evidence = str(parsed.get("key_evidence", "")).strip()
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
                "key_evidence": key_evidence,
                "evidence_payload": evidence_payload,
            },
        )


def _normalize_evidence(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        return []
    normalized: list[str] = []
    for item in raw:
        text = str(item).strip()
        if text:
            normalized.append(text)
    return normalized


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
