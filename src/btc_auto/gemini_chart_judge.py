from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast


_PROMPT_TEMPLATE = """You are validating a short-term trading chart.
Look only at the provided 1-minute candlestick chart with 60 candles.

Return strict JSON only:
{
  "direction": "UP" | "DOWN" | "NEUTRAL",
  "confidence": 0.0 to 1.0,
  "reason": "short explanation"
}

Rules:
- direction means probable next short-term move after the last candle
- confidence must reflect chart-only conviction
- no markdown
- no extra text
- keep reason under 20 words
"""

_AUTO_MODEL_VALUES = {"", "auto", "latest"}
_FALLBACK_IMAGE_MODEL = "gemini-2.5-flash"


@dataclass(slots=True)
class GeminiChartJudgement:
    direction: str
    confidence: float
    reason: str


class GeminiChartJudge:
    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        client: Any | None = None,
    ) -> None:
        self._api_key = api_key.strip()
        requested_model = model.strip()
        self._model = _FALLBACK_IMAGE_MODEL if requested_model.lower() in _AUTO_MODEL_VALUES else requested_model
        self._client = client or self._build_client(self._api_key)

    @staticmethod
    def _build_client(api_key: str) -> Any:
        try:
            from google import genai  # type: ignore[import-not-found]
        except ImportError as exc:  # pragma: no cover - exercised by import environment
            raise ImportError("google-genai package is required for GeminiChartJudge") from exc
        return genai.Client(api_key=api_key)

    def judge_image(self, image_path: Path) -> GeminiChartJudgement:
        payload = self._parse_json(
            self._read_response_text(
                self._client.models.generate_content(
                    model=self._model,
                    contents=[_PROMPT_TEMPLATE, self._build_image_part(image_path)],
                )
            )
        )
        direction = str(payload.get("direction") or "").strip().upper()
        if direction not in {"UP", "DOWN", "NEUTRAL"}:
            raise ValueError("Gemini chart response direction is invalid")
        if "confidence" not in payload:
            raise ValueError("Gemini chart response confidence is missing")
        raw_confidence = payload["confidence"]
        try:
            confidence = float(raw_confidence)
        except (TypeError, ValueError) as exc:
            raise ValueError("Gemini chart response confidence is invalid") from exc
        if not 0.0 <= confidence <= 1.0:
            raise ValueError("Gemini chart response confidence is outside [0,1]")
        reason = str(payload.get("reason") or "").strip()
        return GeminiChartJudgement(direction=direction, confidence=confidence, reason=reason)

    @staticmethod
    def _build_image_part(image_path: Path) -> Any:
        from google.genai import types  # type: ignore[import-not-found]

        return types.Part.from_bytes(data=image_path.read_bytes(), mime_type="image/png")

    @staticmethod
    def _read_response_text(response: Any) -> str:
        text = getattr(response, "text", None)
        if isinstance(text, str) and text.strip():
            return text.strip()

        candidates = getattr(response, "candidates", None)
        if isinstance(candidates, list):
            chunks: list[str] = []
            for candidate in cast(list[Any], candidates):
                content = getattr(candidate, "content", None)
                parts = getattr(content, "parts", None)
                if not isinstance(parts, list):
                    continue
                for part in cast(list[Any], parts):
                    part_text = getattr(part, "text", None)
                    if isinstance(part_text, str) and part_text.strip():
                        chunks.append(part_text.strip())
            if chunks:
                return "\n".join(chunks)

        raise ValueError("Gemini chart response does not contain text")

    @staticmethod
    def _parse_json(raw_text: str) -> dict[str, Any]:
        text = raw_text.strip()
        if text.startswith("```"):
            lines = text.splitlines()
            if len(lines) >= 3:
                text = "\n".join(lines[1:-1]).strip()

        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            start = text.find("{")
            end = text.rfind("}")
            if start < 0 or end <= start:
                raise ValueError("Gemini chart response is not valid JSON") from None
            payload = json.loads(text[start : end + 1])

        if not isinstance(payload, dict):
            raise ValueError("Gemini chart response must be a JSON object")
        return cast(dict[str, Any], payload)
