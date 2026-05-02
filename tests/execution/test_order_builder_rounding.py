from __future__ import annotations

from py_clob_client_v2.clob_types import RoundConfig  # type: ignore
from py_clob_client_v2.order_builder.constants import BUY, SELL  # type: ignore

from src.execution.order_builder import SignedOrderBuilder


def test_coerce_round_config_for_buy_uses_high_precision_size_low_precision_amount() -> None:
    raw = RoundConfig(price=2, size=2, amount=4)

    adjusted = SignedOrderBuilder.coerce_round_config_for_side(raw, BUY)

    assert adjusted.price == 2
    assert adjusted.size == 4
    assert adjusted.amount == 2


def test_coerce_round_config_for_sell_uses_low_precision_size_high_precision_amount() -> None:
    raw = RoundConfig(price=2, size=4, amount=2)

    adjusted = SignedOrderBuilder.coerce_round_config_for_side(raw, SELL)

    assert adjusted.price == 2
    assert adjusted.size == 2
    assert adjusted.amount == 4


def test_coerce_round_config_unknown_side_returns_original() -> None:
    raw = RoundConfig(price=2, size=3, amount=5)

    adjusted = SignedOrderBuilder.coerce_round_config_for_side(raw, "UNKNOWN")

    assert adjusted == raw
