from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

from src.config import settings


DEFAULT_CONFIDENCE_GATE = 0.60
DEFAULT_EDGE_SCORE_GATE = 0.035  # minimum 3.5 % absolute edge versus market-implied probability

W_AGREEMENT = 0.35
W_SOURCE_QUALITY = 0.25
W_SIGNAL_STABILITY = 0.25
W_LIQUIDITY_QUALITY = 0.15

LIQUIDITY_MIDPOINT = 50_000


@dataclass
class OpportunityScore:
    market_id: str
    edge_score: float
    final_confidence: float
    passes_gate: bool
    meets_edge_gate: bool
    meets_confidence_gate: bool
    edge_score_gate: float
    confidence_gate: float
    side: Literal["YES", "NO"]


def _liquidity_quality(liquidity: float) -> float:
    """Sigmoid-normalized liquidity score in [0, 1]."""
    x = liquidity / LIQUIDITY_MIDPOINT
    return 1 / (1 + math.exp(-3 * (x - 1)))


class ScoringEngine:
    def __init__(
        self,
        confidence_gate: float | None = None,
        edge_score_gate: float | None = None,
    ) -> None:
        configured_confidence = (
            getattr(settings, "confidence_threshold", DEFAULT_CONFIDENCE_GATE)
            if confidence_gate is None
            else confidence_gate
        )
        configured_edge = (
            getattr(settings, "edge_score_gate", DEFAULT_EDGE_SCORE_GATE)
            if edge_score_gate is None
            else edge_score_gate
        )
        self.confidence_gate = max(min(float(configured_confidence), 1.0), 0.0)
        self.edge_score_gate = max(float(configured_edge), 0.0)

    def compute(
        self,
        market_id: str,
        implied_prob_market: float,
        implied_prob_grok: float,
        agreement_ratio: float,
        source_quality: float,
        signal_stability: float,
        liquidity: float,
    ) -> OpportunityScore:
        edge_score = implied_prob_grok - implied_prob_market
        liquidity_quality = _liquidity_quality(liquidity)

        final_confidence = (
            W_AGREEMENT * agreement_ratio
            + W_SOURCE_QUALITY * source_quality
            + W_SIGNAL_STABILITY * signal_stability
            + W_LIQUIDITY_QUALITY * liquidity_quality
        )

        meets_edge_gate = abs(edge_score) >= self.edge_score_gate
        meets_confidence_gate = final_confidence >= self.confidence_gate
        passes_gate = meets_edge_gate and meets_confidence_gate

        return OpportunityScore(
            market_id=market_id,
            edge_score=edge_score,
            final_confidence=final_confidence,
            passes_gate=passes_gate,
            meets_edge_gate=meets_edge_gate,
            meets_confidence_gate=meets_confidence_gate,
            edge_score_gate=self.edge_score_gate,
            confidence_gate=self.confidence_gate,
            side="YES" if edge_score >= 0 else "NO",
        )
