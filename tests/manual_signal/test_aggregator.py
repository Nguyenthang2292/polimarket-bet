from __future__ import annotations

from src.iching.weighted_agents.aggregator import WeightedAggregator
from src.iching.weighted_agents.models import SourceResult


def test_aggregate_returns_no_data_when_all_sources_fail() -> None:
    aggregator = WeightedAggregator()
    prediction = aggregator.aggregate(
        [
            SourceResult("grok", 0.6, None, "", 0.0, "error"),
            SourceResult("gemini", 0.2, None, "", 0.0, "error"),
        ]
    )

    assert prediction.recommended_team == "NO_DATA"
    assert prediction.weighted_score == 0.0
    assert prediction.sources_agreement == "no_data"


def test_aggregate_returns_majority_with_weighted_vote() -> None:
    aggregator = WeightedAggregator()
    prediction = aggregator.aggregate(
        [
            SourceResult("grok", 0.6, "Team A", "reason", 0.8),
            SourceResult("gemini", 0.2, "Team B", "reason", 0.7),
            SourceResult("serp", 0.2, "Team A", "reason", 0.6),
        ]
    )

    assert prediction.recommended_team == "Team A"
    assert prediction.weighted_score == 0.8
    assert prediction.sources_agreement == "majority"


def test_aggregate_returns_unanimous_when_all_sources_agree() -> None:
    aggregator = WeightedAggregator()
    prediction = aggregator.aggregate(
        [
            SourceResult("grok", 0.6, "Draw", "reason", 0.8),
            SourceResult("gemini", 0.2, "Draw", "reason", 0.7),
        ]
    )

    assert prediction.recommended_team == "Draw"
    assert prediction.sources_agreement == "unanimous"

