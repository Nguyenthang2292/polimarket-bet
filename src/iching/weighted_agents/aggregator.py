from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence

from src.iching.weighted_agents.models import SourceResult, WinnerPrediction


class WeightedAggregator:
    """Aggregate source predictions with fixed source weights."""

    def aggregate(self, sources: Sequence[SourceResult]) -> WinnerPrediction:
        all_sources = list(sources)
        successful = [item for item in all_sources if item.error is None and item.predicted_winner]
        if not successful:
            return WinnerPrediction(
                recommended_team="NO_DATA",
                weighted_score=0.0,
                sources=all_sources,
                sources_agreement="no_data",
            )

        total_weight = sum(max(item.weight, 0.0) for item in successful)
        if total_weight <= 0.0:
            total_weight = float(len(successful))

        scores: dict[str, float] = defaultdict(float)
        for item in successful:
            team = str(item.predicted_winner)
            weight = max(item.weight, 0.0)
            if weight <= 0.0:
                weight = 1.0
            scores[team] += weight

        recommended_team, winner_weight = max(scores.items(), key=lambda kv: kv[1])
        weighted_score = winner_weight / total_weight if total_weight > 0.0 else 0.0

        if len(scores) == 1:
            agreement = "unanimous"
        elif weighted_score >= 0.60:
            agreement = "majority"
        else:
            agreement = "split"

        return WinnerPrediction(
            recommended_team=recommended_team,
            weighted_score=max(0.0, min(1.0, weighted_score)),
            sources=all_sources,
            sources_agreement=agreement,
        )

