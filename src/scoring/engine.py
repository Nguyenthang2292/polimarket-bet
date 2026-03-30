from __future__ import annotations

import math
from dataclasses import dataclass


AGREEMENT_GATE = 0.60
EDGE_SCORE_GATE = 0.05   # minimum 5 % edge over the market-implied probability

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
    side: str


def _liquidity_quality(liquidity: float) -> float:
    """Sigmoid-normalized liquidity score in [0, 1]."""
    x = liquidity / LIQUIDITY_MIDPOINT
    return 1 / (1 + math.exp(-3 * (x - 1)))


class ScoringEngine:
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

        passes_gate = (
            agreement_ratio >= AGREEMENT_GATE
            and edge_score >= EDGE_SCORE_GATE
        )

        return OpportunityScore(
            market_id=market_id,
            edge_score=edge_score,
            final_confidence=final_confidence,
            passes_gate=passes_gate,
            side="YES" if edge_score >= 0 else "NO",
        )
