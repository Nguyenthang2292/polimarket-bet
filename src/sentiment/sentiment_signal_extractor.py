from __future__ import annotations

from dataclasses import dataclass
import asyncio
import json
import re

import structlog

from src.sentiment.comprehend_client import AggregatedSentiment, ComprehendClient
from src.sentiment.protocols import GeminiLike

logger = structlog.get_logger()


@dataclass(frozen=True)
class SentimentSignalResult:
    predicted_yes_probability: float | None
    confidence_score: float | None
    bullish_ratio: float
    source_count: int
    enrichment_status: str
    fallback_used: bool
    reasoning: str | None = None
    raw_analysis: str | None = None


class SentimentSignalExtractor:
    def __init__(
        self,
        comprehend_client: ComprehendClient,
        gemini_client: GeminiLike,
    ) -> None:
        self.comprehend_client = comprehend_client
        self.gemini_client = gemini_client

    async def extract(
        self,
        market_question: str,
        implied_prob_yes: float,
        raw_texts: list[str],
    ) -> SentimentSignalResult:
        if not raw_texts:
            return SentimentSignalResult(
                predicted_yes_probability=None,
                confidence_score=None,
                bullish_ratio=0.0,
                source_count=0,
                enrichment_status="failed",
                fallback_used=True,
                reasoning="no raw texts available",
                raw_analysis=None,
            )

        sentiment_results = await asyncio.to_thread(self.comprehend_client.analyze_sentiment_batch, raw_texts)
        aggregated = self.comprehend_client.aggregate(sentiment_results, market_side="YES")
        if not sentiment_results:
            return SentimentSignalResult(
                predicted_yes_probability=None,
                confidence_score=None,
                bullish_ratio=aggregated.bullish_ratio,
                source_count=aggregated.source_count,
                enrichment_status="failed",
                fallback_used=True,
                reasoning="comprehend returned no sentiment results",
                raw_analysis=None,
            )
        prompt = self._build_prompt(market_question, implied_prob_yes, raw_texts, aggregated)

        try:
            response = await self.gemini_client.complete(prompt)
            payload = self._parse_json_payload(response)
            predicted = self._coerce_probability(payload.get("predicted_yes_probability"))
            confidence = self._coerce_probability(payload.get("confidence"))
            reasoning = str(payload.get("reasoning") or "").strip() or None
            if predicted is None:
                raise ValueError("predicted_yes_probability missing")
            return SentimentSignalResult(
                predicted_yes_probability=predicted,
                confidence_score=confidence,
                bullish_ratio=aggregated.bullish_ratio,
                source_count=aggregated.source_count,
                enrichment_status="success",
                fallback_used=aggregated.source_count < len(raw_texts),
                reasoning=reasoning,
                raw_analysis=response,
            )
        except Exception as exc:
            logger.warning("sentiment.extract_failed", error=str(exc))
            return SentimentSignalResult(
                predicted_yes_probability=None,
                confidence_score=None,
                bullish_ratio=aggregated.bullish_ratio,
                source_count=aggregated.source_count,
                enrichment_status="failed",
                fallback_used=True,
                reasoning=str(exc),
                raw_analysis=None,
            )

    @staticmethod
    def _build_prompt(
        market_question: str,
        implied_prob_yes: float,
        raw_texts: list[str],
        aggregated: AggregatedSentiment,
    ) -> str:
        snippets = "\n".join(f"- {text[:240]}" for text in raw_texts[:3])
        return (
            f'Market: "{market_question}"\n'
            f"Current market implied probability (YES): {implied_prob_yes:.2%}\n\n"
            f"Social media sentiment analysis ({aggregated.source_count} sources):\n"
            f"- Bullish ratio: {aggregated.bullish_ratio:.1%}\n"
            f"- Avg positive confidence: {aggregated.avg_positive_score:.2f}\n"
            f"- Avg negative confidence: {aggregated.avg_negative_score:.2f}\n\n"
            f"Top relevant snippets:\n{snippets}\n\n"
            "Based ONLY on this social sentiment data, estimate the TRUE probability this market resolves YES. "
            "Consider that strong sentiment often leads the market by 1-6 hours.\n\n"
            'Respond with JSON only:\n{"predicted_yes_probability": 0.XX, "confidence": 0.XX, "reasoning": "..."}'
        )

    @staticmethod
    def _parse_json_payload(response: str) -> dict[str, object]:
        text = str(response or "").strip()
        if not text:
            return {}
        try:
            return json.loads(text)
        except Exception:
            match = re.search(r"\{.*\}", text, re.DOTALL)
            if not match:
                return {}
            try:
                return json.loads(match.group(0))
            except Exception:
                return {}

    @staticmethod
    def _coerce_probability(value: object) -> float | None:
        try:
            parsed = float(value)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return None
        if parsed > 1.0:
            parsed = parsed / 100.0
        if parsed < 0.0:
            return None
        if parsed > 1.0:
            return 1.0
        return parsed
