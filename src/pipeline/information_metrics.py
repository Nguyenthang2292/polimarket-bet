from __future__ import annotations

import math


def clamp_probability(p: float, min_prob: float = 0.01, max_prob: float = 0.99) -> float:
    """Clamps probability to [min_prob, max_prob] to avoid log(0) and numerical instability."""
    return max(min(p, max_prob), min_prob)


def binary_entropy_bits(p: float) -> float:
    """
    Computes binary entropy H(p) = -p*log2(p) - (1-p)*log2(1-p).
    Result is in bits. H(0.5) = 1.0.
    """
    p = clamp_probability(p, 1e-9, 1.0 - 1e-9)
    return -(p * math.log2(p) + (1.0 - p) * math.log2(1.0 - p))


def binary_kl_bits(p_model: float, p_market: float) -> float:
    """
    Computes KL Divergence D_KL(P_model || P_market) for binary distributions.
    Measures information gain of model over market in bits.
    D_KL = p*log2(p/q) + (1-p)*log2((1-p)/(1-q))
    """
    p = clamp_probability(p_model, 1e-9, 1.0 - 1e-9)
    q = clamp_probability(p_market, 1e-9, 1.0 - 1e-9)

    return p * math.log2(p / q) + (1.0 - p) * math.log2((1.0 - p) / (1.0 - q))


def resolve_information_side(p_model: float, p_market: float) -> str:
    """Determines the trade side based on model vs market probability."""
    return "YES" if p_model >= p_market else "NO"


def expected_value_per_share(p_model: float, p_market: float, side: str) -> float:
    """
    Computes expected value per share based on model probability and market price.
    EV = p_win * profit - p_loss * cost
    Profit/Cost are based on market price (p_market for YES, 1-p_market for NO).
    """
    if side.upper() == "YES":
        win_prob = p_model
        cost = p_market
    else:
        win_prob = 1.0 - p_model
        cost = 1.0 - p_market

    profit = 1.0 - cost
    # EV = win_prob * profit - (1 - win_prob) * cost
    #    = win_prob * (1 - cost) - (1 - win_prob) * cost
    #    = win_prob - win_prob * cost - cost + win_prob * cost
    #    = win_prob - cost
    return win_prob - cost
