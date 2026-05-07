from __future__ import annotations

from dataclasses import dataclass

import boto3
import structlog

from src.enrichment.provider_circuit import ProviderCircuitBreaker

logger = structlog.get_logger()


@dataclass(frozen=True)
class SentimentResult:
    text: str
    sentiment: str
    positive_score: float
    negative_score: float
    neutral_score: float
    mixed_score: float


@dataclass(frozen=True)
class AggregatedSentiment:
    bullish_ratio: float
    avg_positive_score: float
    avg_negative_score: float
    preliminary_probability: float
    source_count: int


class ComprehendClient:
    def __init__(
        self,
        region: str = "us-east-1",
        language_code: str = "en",
        batch_size: int = 25,
        provider_circuit: ProviderCircuitBreaker | None = None,
    ) -> None:
        self._client = boto3.client("comprehend", region_name=region)
        self.language_code = language_code
        self.batch_size = max(int(batch_size), 1)
        self.provider_circuit = provider_circuit

    def analyze_sentiment_batch(self, texts: list[str]) -> list[SentimentResult]:
        if not texts:
            return []
        if self.provider_circuit is not None and self.provider_circuit.get("comprehend") is not None:
            logger.info("sentiment.comprehend_circuit_open", provider="comprehend")
            return []

        results: list[SentimentResult] = []
        for start in range(0, len(texts), self.batch_size):
            batch = [text for text in texts[start : start + self.batch_size] if str(text).strip()]
            if not batch:
                continue
            response = self._client.batch_detect_sentiment(TextList=batch, LanguageCode=self.language_code)
            for payload in response.get("ResultList", []):
                index = int(payload.get("Index", 0))
                text = batch[index] if 0 <= index < len(batch) else ""
                scores = payload.get("SentimentScore") or {}
                results.append(
                    SentimentResult(
                        text=text,
                        sentiment=str(payload.get("Sentiment", "NEUTRAL")),
                        positive_score=float(scores.get("Positive", 0.0) or 0.0),
                        negative_score=float(scores.get("Negative", 0.0) or 0.0),
                        neutral_score=float(scores.get("Neutral", 0.0) or 0.0),
                        mixed_score=float(scores.get("Mixed", 0.0) or 0.0),
                    )
                )
        return results

    def aggregate(self, results: list[SentimentResult], market_side: str) -> AggregatedSentiment:
        if not results:
            return AggregatedSentiment(
                bullish_ratio=0.0,
                avg_positive_score=0.0,
                avg_negative_score=0.0,
                preliminary_probability=0.0,
                source_count=0,
            )

        bullish = [result for result in results if result.sentiment.upper() == "POSITIVE"]
        bullish_ratio = len(bullish) / len(results)
        avg_positive_score = sum(result.positive_score for result in results) / len(results)
        avg_negative_score = sum(result.negative_score for result in results) / len(results)
        market_side_norm = str(market_side or "YES").strip().upper()
        if market_side_norm == "NO":
            preliminary_probability = max(0.0, min(1.0, 1.0 - (bullish_ratio * avg_positive_score)))
        else:
            preliminary_probability = max(0.0, min(1.0, bullish_ratio * avg_positive_score))
        return AggregatedSentiment(
            bullish_ratio=bullish_ratio,
            avg_positive_score=avg_positive_score,
            avg_negative_score=avg_negative_score,
            preliminary_probability=preliminary_probability,
            source_count=len(results),
        )