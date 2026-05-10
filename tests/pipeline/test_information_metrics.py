from __future__ import annotations

import pytest
import math
from src.pipeline.information_metrics import (
    binary_entropy_bits,
    binary_kl_bits,
    clamp_probability,
    expected_value_per_share,
    resolve_information_side,
)


def test_clamp_probability():
    assert clamp_probability(0.5) == 0.5
    assert clamp_probability(0.001) == 0.01
    assert clamp_probability(0.999) == 0.99
    assert clamp_probability(-1.0) == 0.01
    assert clamp_probability(2.0) == 0.99


def test_binary_entropy_bits():
    # H(0.5) = 1.0
    assert pytest.approx(binary_entropy_bits(0.5)) == 1.0
    # H(p) == H(1-p)
    assert pytest.approx(binary_entropy_bits(0.1)) == pytest.approx(binary_entropy_bits(0.9))
    # Entropy decreases as p moves away from 0.5
    assert binary_entropy_bits(0.1) < binary_entropy_bits(0.5)
    # H(0) and H(1) should be 0 (due to clamping in the function)
    assert binary_entropy_bits(0.0) < 0.001
    assert binary_entropy_bits(1.0) < 0.001


def test_binary_kl_bits():
    # KL(p || p) = 0
    assert pytest.approx(binary_kl_bits(0.5, 0.5)) == 0.0
    assert pytest.approx(binary_kl_bits(0.1, 0.1)) == 0.0
    
    # KL example: p=0.55, q=0.35
    # KL = 0.55 * log2(0.55/0.35) + 0.45 * log2(0.45/0.65)
    kl = 0.55 * math.log2(0.55/0.35) + 0.45 * math.log2(0.45/0.65)
    assert pytest.approx(binary_kl_bits(0.55, 0.35)) == kl
    
    # KL is non-negative
    assert binary_kl_bits(0.6, 0.4) > 0


def test_resolve_information_side():
    assert resolve_information_side(0.6, 0.4) == "YES"
    assert resolve_information_side(0.4, 0.6) == "NO"
    assert resolve_information_side(0.5, 0.5) == "YES"


def test_expected_value_per_share():
    # Model 0.6, Market 0.4, Side YES
    # EV = 0.6 - 0.4 = 0.2
    assert pytest.approx(expected_value_per_share(0.6, 0.4, "YES")) == 0.2
    
    # Model 0.4, Market 0.6, Side NO
    # EV = (1-0.4) - (1-0.6) = 0.6 - 0.4 = 0.2
    assert pytest.approx(expected_value_per_share(0.4, 0.6, "NO")) == 0.2
    
    # Negative EV
    assert expected_value_per_share(0.4, 0.5, "YES") < 0
    assert expected_value_per_share(0.6, 0.5, "NO") < 0
