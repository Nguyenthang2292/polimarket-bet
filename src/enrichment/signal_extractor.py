from __future__ import annotations

from dataclasses import dataclass
import json
import re
from typing import Any, cast

from src.enrichment.exceptions import ExtractionFailedError, GrokAPIError
from src.enrichment.gemini_text_client import GeminiTextClient
from src.enrichment.grok_client import GrokClient
from src.enrichment.prompt_builder import MarketPromptBuilder


@dataclass(frozen=True)
class ExtractedSignal:
    agreement_ratio: float
    confidence_score: float
    source_quality: float


class SignalExtractor:
    def __init__(
        self,
        grok_client: GrokClient,
        gemini_client: GeminiTextClient | None = None,
    ):
        self.grok_client = grok_client
        self.gemini_client = gemini_client

    async def extract(self, raw_analysis: str, model: str) -> ExtractedSignal:
        try:
            grok_signal = await self._extract_with_grok(raw_analysis=raw_analysis, model=model)
            if self._is_valid_signal(grok_signal):
                return ExtractedSignal(**grok_signal)
        except (GrokAPIError, ValueError, json.JSONDecodeError, TypeError):
            pass

        if self.gemini_client is not None:
            try:
                gemini_signal = await self._extract_with_gemini(raw_analysis=raw_analysis)
                if self._is_valid_signal(gemini_signal):
                    return ExtractedSignal(**gemini_signal)
            except Exception:
                pass

        raise ExtractionFailedError("Both Grok and Gemini extraction failed")

    async def _extract_with_grok(self, raw_analysis: str, model: str) -> dict[str, float]:
        messages = MarketPromptBuilder.build_extraction_prompt(raw_analysis)
        payload = await self.grok_client.chat_complete(
            model=model,
            messages=messages,
            response_format={"type": "json_object"},
        )
        return self._parse_signal_payload(payload)

    async def _extract_with_gemini(self, raw_analysis: str) -> dict[str, float]:
        client = self.gemini_client
        if client is None:
            raise ValueError("Gemini client is not configured")

        messages = MarketPromptBuilder.build_extraction_prompt(raw_analysis)
        prompt = "\n\n".join(message["content"] for message in messages)
        assert client is not None  # for type checkers
        payload = await client.complete(prompt)
        return self._parse_signal_payload(payload)

    def _parse_signal_payload(self, payload: str) -> dict[str, float]:
        cleaned = payload.strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
            cleaned = re.sub(r"\s*```$", "", cleaned)

        try:
            parsed = json.loads(cleaned)
        except json.JSONDecodeError:
            match = re.search(r"\{[\s\S]*\}", cleaned)
            if not match:
                raise
            parsed = json.loads(match.group(0))

        if not isinstance(parsed, dict):
            raise ValueError("Signal payload must be a JSON object")
        parsed_payload = cast(dict[str, object], parsed)

        required = ("agreement_ratio", "confidence_score", "source_quality")
        normalized: dict[str, float] = {}
        for field in required:
            value = parsed_payload.get(field)
            if not isinstance(value, (int, float)):
                raise ValueError(f"Signal field {field} must be numeric")
            normalized[field] = float(value)

        return normalized

    @staticmethod
    def _is_valid_signal(data: dict[str, Any]) -> bool:
        required = {"agreement_ratio", "confidence_score", "source_quality"}
        if not required.issubset(data.keys()):
            return False
        return all(
            isinstance(data[key], (int, float)) and 0.0 <= float(data[key]) <= 1.0
            for key in required
        )
