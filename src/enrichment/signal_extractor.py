from __future__ import annotations

from dataclasses import dataclass
import json
import re
import time
from typing import Any, cast

import structlog

from src.config import settings
from src.enrichment.call_telemetry import current_call_source
from src.enrichment.data_gatherer import GatheredData
from src.enrichment.exceptions import (
    ExtractionFailedError,
    GeminiBrowserRateLimitError,
    GeminiRateLimitError,
)
from src.enrichment.gemini_text_client import GeminiTextClient
from src.enrichment.prompt_builder import MarketPromptBuilder
from src.enrichment.provider_circuit import (
    CircuitKind,
    ProviderCircuitBreaker,
    ProviderCircuitOpenError,
    classify_provider_operator_reason,
    is_provider_operator_error,
)
from src.events.schemas import MarketCandidateEvent

logger = structlog.get_logger()


@dataclass(frozen=True)
class ExtractedSignal:
    agreement_ratio: float
    confidence_score: float
    predicted_yes_probability: float
    source_quality: float


from src.enrichment.protocols import GeminiLike


class SignalExtractor:
    def __init__(
        self,
        gemini_client: GeminiLike,
        provider_circuit: ProviderCircuitBreaker | None = None,
    ):
        self.gemini_client = gemini_client
        self.provider_circuit = provider_circuit or ProviderCircuitBreaker(operator_ttl_sec=0)

    async def extract(self, gathered_data: GatheredData, event: MarketCandidateEvent) -> ExtractedSignal:
        state = self.provider_circuit.get("gemini")
        if state is not None:
            raise ProviderCircuitOpenError(provider="gemini", state=state)

        # Handle transport pinning if client supports it
        reset_pin = getattr(self.gemini_client, "reset_pin", None)
        if callable(reset_pin):
            reset_pin()

        try:
            synthesis_prompt = MarketPromptBuilder.build_synthesis_prompt(
                event=event,
                serp_results=gathered_data.serp_results,
                trend_context=gathered_data.trend_context,
                narrative=gathered_data.narrative,
                source_used=gathered_data.source_used,
            )
            logger.info(
                "gemini_api_call.started",
                provider="gemini",
                operation="synthesis",
                call_source=current_call_source(),
                market_id=event.market_id,
            )
            narrative = await self.gemini_client.complete(synthesis_prompt)
        except Exception as exc:
            if bool(settings.gemini_disable_on_operator_error) and is_provider_operator_error(exc):
                kind: CircuitKind = "transient" if isinstance(exc, (GeminiBrowserRateLimitError, GeminiRateLimitError)) else "operator"
                state = self.provider_circuit.open(
                    "gemini",
                    kind=kind,
                    reason=classify_provider_operator_reason(exc),
                    detail=str(exc),
                )
                if state is not None:
                    logger.error(
                        "provider_circuit.opened",
                        provider="gemini",
                        kind=state.kind,
                        reason=state.reason,
                        retry_after_sec=max(state.retry_at - time.monotonic(), 0.0),
                        error=str(exc),
                    )
            raise ExtractionFailedError("Gemini synthesis failed") from exc

        try:
            extraction_messages = MarketPromptBuilder.build_extraction_prompt(narrative)
            extraction_prompt = "\n\n".join(message["content"] for message in extraction_messages)
            logger.info(
                "gemini_api_call.started",
                provider="gemini",
                operation="extraction",
                call_source=current_call_source(),
                market_id=event.market_id,
            )
            payload = await self.gemini_client.complete(extraction_prompt)
            parsed_signal = self._parse_signal_payload(payload)
        except Exception as exc:
            if bool(settings.gemini_disable_on_operator_error) and is_provider_operator_error(exc):
                kind = "transient" if isinstance(exc, (GeminiBrowserRateLimitError, GeminiRateLimitError)) else "operator"
                state = self.provider_circuit.open(
                    "gemini",
                    kind=kind,
                    reason=classify_provider_operator_reason(exc),
                    detail=str(exc),
                )
                if state is not None:
                    logger.error(
                        "provider_circuit.opened",
                        provider="gemini",
                        kind=state.kind,
                        reason=state.reason,
                        retry_after_sec=max(state.retry_at - time.monotonic(), 0.0),
                        error=str(exc),
                    )
            raise ExtractionFailedError("Gemini extraction failed") from exc
        finally:
            # Reset pin after the request scope
            reset_pin = getattr(self.gemini_client, "reset_pin", None)
            if callable(reset_pin):
                reset_pin()

        if not self._is_valid_signal(parsed_signal):
            raise ExtractionFailedError("Gemini extraction returned invalid signal values")

        return ExtractedSignal(**parsed_signal)

    @staticmethod
    def _parse_signal_payload(payload: str) -> dict[str, float]:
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

        required = ("agreement_ratio", "confidence_score", "predicted_yes_probability", "source_quality")
        normalized: dict[str, float] = {}
        for field in required:
            value = parsed_payload.get(field)
            if not isinstance(value, (int, float)):
                raise ValueError(f"Signal field {field} must be numeric")
            normalized[field] = float(value)

        return normalized

    @staticmethod
    def _is_valid_signal(data: dict[str, Any]) -> bool:
        required = {"agreement_ratio", "confidence_score", "predicted_yes_probability", "source_quality"}
        if not required.issubset(data.keys()):
            return False
        return all(
            isinstance(data[key], (int, float)) and 0.0 <= float(data[key]) <= 1.0
            for key in required
        )
