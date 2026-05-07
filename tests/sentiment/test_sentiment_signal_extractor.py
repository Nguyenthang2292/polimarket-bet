import pytest

from src.sentiment.comprehend_client import AggregatedSentiment
from src.sentiment.sentiment_signal_extractor import SentimentSignalExtractor


class _EmptyComprehend:
    def analyze_sentiment_batch(self, texts: list[str]) -> list[object]:
        return []

    def aggregate(self, results: list[object], market_side: str) -> AggregatedSentiment:
        return AggregatedSentiment(
            bullish_ratio=0.0,
            avg_positive_score=0.0,
            avg_negative_score=0.0,
            preliminary_probability=0.0,
            source_count=0,
        )


class _TrackingGemini:
    def __init__(self) -> None:
        self.called = False

    async def complete(self, prompt: str) -> str:
        self.called = True
        return '{"predicted_yes_probability": 0.7, "confidence": 0.8}'


@pytest.mark.asyncio
async def test_extract_fails_without_comprehend_results():
    gemini = _TrackingGemini()
    extractor = SentimentSignalExtractor(
        comprehend_client=_EmptyComprehend(),  # type: ignore[arg-type]
        gemini_client=gemini,
    )

    result = await extractor.extract(
        market_question="Will Team A win?",
        implied_prob_yes=0.45,
        raw_texts=["Team A momentum is rising"],
    )

    assert result.enrichment_status == "failed"
    assert result.predicted_yes_probability is None
    assert result.source_count == 0
    assert gemini.called is False
