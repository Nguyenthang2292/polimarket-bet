from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from src.sentiment.comprehend_client import AggregatedSentiment, ComprehendClient, SentimentResult


def _make_boto3_response(items: list[dict]) -> dict:
    """Build minimal boto3 batch_detect_sentiment response shape."""
    return {
        "ResultList": [
            {
                "Index": i,
                "Sentiment": item["Sentiment"],
                "SentimentScore": item["SentimentScore"],
            }
            for i, item in enumerate(items)
        ],
        "ErrorList": [],
    }


@pytest.fixture()
def mock_boto3():
    with patch("src.sentiment.comprehend_client.boto3") as mock:
        yield mock


class TestComprehendClientAnalyzeBatch:
    def test_empty_texts_returns_empty(self, mock_boto3):
        client = ComprehendClient()
        results = client.analyze_sentiment_batch([])
        assert results == []
        mock_boto3.client.return_value.batch_detect_sentiment.assert_not_called()

    def test_single_positive_text(self, mock_boto3):
        mock_boto3.client.return_value.batch_detect_sentiment.return_value = _make_boto3_response(
            [
                {
                    "Sentiment": "POSITIVE",
                    "SentimentScore": {
                        "Positive": 0.95,
                        "Negative": 0.01,
                        "Neutral": 0.03,
                        "Mixed": 0.01,
                    },
                }
            ]
        )
        client = ComprehendClient()
        results = client.analyze_sentiment_batch(["Great match today!"])

        assert len(results) == 1
        assert results[0].sentiment == "POSITIVE"
        assert results[0].positive_score == pytest.approx(0.95)
        assert results[0].text == "Great match today!"

    def test_circuit_breaker_open_returns_empty(self, mock_boto3):
        from src.enrichment.provider_circuit import ProviderCircuitBreaker

        breaker = ProviderCircuitBreaker(operator_ttl_sec=60.0, transient_ttl_sec=60.0)
        breaker.open("comprehend", kind="transient", reason="throttle", detail=None)
        client = ComprehendClient(provider_circuit=breaker)

        results = client.analyze_sentiment_batch(["some text"])

        assert results == []
        mock_boto3.client.return_value.batch_detect_sentiment.assert_not_called()

    def test_batch_chunking_calls_api_per_chunk(self, mock_boto3):
        """batch_size=2 → 3 texts need 2 API calls."""
        mock_boto3.client.return_value.batch_detect_sentiment.return_value = _make_boto3_response(
            [
                {"Sentiment": "NEUTRAL", "SentimentScore": {"Positive": 0.1, "Negative": 0.1, "Neutral": 0.7, "Mixed": 0.1}},
                {"Sentiment": "NEUTRAL", "SentimentScore": {"Positive": 0.1, "Negative": 0.1, "Neutral": 0.7, "Mixed": 0.1}},
            ]
        )
        client = ComprehendClient(batch_size=2)
        results = client.analyze_sentiment_batch(["a", "b", "c"])

        assert mock_boto3.client.return_value.batch_detect_sentiment.call_count == 2
        assert len(results) == 4  # 2 results × 2 chunks


class TestComprehendClientAggregate:
    def test_empty_results_returns_zeros(self, mock_boto3):
        client = ComprehendClient()
        agg = client.aggregate([], market_side="YES")

        assert isinstance(agg, AggregatedSentiment)
        assert agg.bullish_ratio == 0.0
        assert agg.source_count == 0
        assert agg.preliminary_probability == 0.0

    def test_all_positive_bullish_ratio_is_one(self, mock_boto3):
        results = [
            SentimentResult(text="t", sentiment="POSITIVE", positive_score=0.9, negative_score=0.05, neutral_score=0.03, mixed_score=0.02),
            SentimentResult(text="t", sentiment="POSITIVE", positive_score=0.8, negative_score=0.1, neutral_score=0.07, mixed_score=0.03),
        ]
        client = ComprehendClient()
        agg = client.aggregate(results, market_side="YES")

        assert agg.bullish_ratio == pytest.approx(1.0)
        assert agg.avg_positive_score == pytest.approx(0.85)
        assert agg.source_count == 2

    def test_no_side_yes_probability_formula(self, mock_boto3):
        """preliminary_probability = bullish_ratio × avg_positive_score for YES side."""
        results = [
            SentimentResult(text="t", sentiment="POSITIVE", positive_score=0.8, negative_score=0.1, neutral_score=0.07, mixed_score=0.03),
            SentimentResult(text="t", sentiment="NEGATIVE", positive_score=0.1, negative_score=0.8, neutral_score=0.07, mixed_score=0.03),
        ]
        client = ComprehendClient()
        agg = client.aggregate(results, market_side="YES")

        assert agg.bullish_ratio == pytest.approx(0.5)
        assert agg.preliminary_probability == pytest.approx(0.5 * 0.45)  # 0.5 × avg(0.8, 0.1)

    def test_no_side_inverted_for_no(self, mock_boto3):
        """For NO side, probability = 1 - (bullish_ratio × avg_positive_score)."""
        results = [
            SentimentResult(text="t", sentiment="POSITIVE", positive_score=0.9, negative_score=0.05, neutral_score=0.03, mixed_score=0.02),
        ]
        client = ComprehendClient()
        agg_yes = client.aggregate(results, market_side="YES")
        agg_no = client.aggregate(results, market_side="NO")

        assert agg_no.preliminary_probability == pytest.approx(1.0 - agg_yes.preliminary_probability)
