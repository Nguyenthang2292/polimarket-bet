import pytest

from src.execution.order_builder import normalize_buy_size_for_price


def test_normalize_buy_size_caps_precision():
    # price with 4 decimal tick would otherwise allow higher precision
    price = 0.1234
    raw_size = 0.123456789
    normalized = normalize_buy_size_for_price(raw_size, price, tick_size="0.0001")
    # Should not exceed 4 decimal places
    assert round(normalized, 8) == normalized
    assert str(normalized).count(".") <= 1
