from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from unittest.mock import MagicMock

import pytest
from py_clob_client_v2.clob_types import RoundConfig  # pyright: ignore[reportMissingTypeStubs]

import src.execution.order_builder as order_builder_module
from src.execution.order_builder import LimitOrderRequest, MarketOrderRequest, OrderBuilderError, SignedOrderBuilder


class FakeSDKClient:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.last_order_args = None
        self.last_market_order_args = None
        self.last_options = None

    def create_order(self, order_args, options):
        self.last_order_args = order_args
        self.last_options = options
        return {
            "signature": "0xsig",
            "timestamp": "1713398400000",
            "builder": "0x" + "0" * 64,
            "tokenId": str(order_args.token_id),
            "price": str(order_args.price),
            "size": str(order_args.size),
        }

    def create_market_order(self, order_args, options):
        self.last_market_order_args = order_args
        self.last_options = options
        return {
            "signature": "0xmarketsig",
            "timestamp": "1713398400000",
            "builder": "0x" + "0" * 64,
            "tokenId": str(order_args.token_id),
            "price": str(order_args.price),
            "amount": str(order_args.amount),
        }


class FakeSignedOrder:
    def dict(self) -> dict:
        return {
            "signature": "0xobjsig",
            "timestamp": "1713398400000",
            "builder": "0x" + "0" * 64,
            "tokenId": "123",
            "price": "0.5",
            "size": "10",
        }


@dataclass
class FakeDataclassSignedOrder:
    signature: str
    timestamp: str
    builder: str
    tokenId: str
    price: str
    size: str


def make_builder(monkeypatch: pytest.MonkeyPatch) -> tuple[SignedOrderBuilder, FakeSDKClient]:
    created = {}

    def fake_client_ctor(**kwargs):
        client = FakeSDKClient(**kwargs)
        created["client"] = client
        return client

    monkeypatch.setattr("src.execution.order_builder.ClobClient", fake_client_ctor)

    builder = SignedOrderBuilder(
        host="https://clob.polymarket.com",
        chain_id=137,
        private_key="0xpk",
        api_key="k",
        api_secret="s",
        api_passphrase="p",
        signature_type=2,
        funder_address="0xfunder",
    )
    return builder, created["client"]


def test_build_limit_order_success(monkeypatch: pytest.MonkeyPatch) -> None:
    builder, sdk_client = make_builder(monkeypatch)

    signed = builder.build_limit_order(
        LimitOrderRequest(
            token_id="123",
            side="YES",
            price=0.6549,
            size=100.0,
            tick_size="0.01",
            neg_risk=True,
        ),
    )

    assert signed["signature"] == "0xsig"
    assert "timestamp" in signed  # V2: timestamp replaces nonce/feeRateBps
    assert sdk_client.last_options is not None
    assert sdk_client.last_order_args is not None
    assert sdk_client.last_options.tick_size == "0.01"
    assert sdk_client.last_options.neg_risk is True
    assert float(sdk_client.last_order_args.price) == pytest.approx(0.65)


def test_build_limit_order_normalizes_buy_size_to_price_step(monkeypatch: pytest.MonkeyPatch) -> None:
    builder, sdk_client = make_builder(monkeypatch)

    builder.build_limit_order(
        LimitOrderRequest(
            token_id="123",
            side="BUY",
            price=0.22,
            size=2.075,
            tick_size="0.01",
        ),
    )

    assert sdk_client.last_order_args is not None
    assert float(sdk_client.last_order_args.price) == pytest.approx(0.22)
    assert float(sdk_client.last_order_args.size) == pytest.approx(2.0)


def test_build_limit_order_clamps_buy_size_precision_to_four_decimals(monkeypatch: pytest.MonkeyPatch) -> None:
    builder, _sdk_client = make_builder(monkeypatch)

    size_value = builder._normalize_size_for_price(  # noqa: SLF001 - regression test for internal precision cap
        size=1.234567,
        price=0.1234,
        tick_size="0.0001",
        side="BUY",
    )

    size_dec = Decimal(str(size_value))
    assert abs(size_dec.as_tuple().exponent) <= 4


def test_build_limit_order_normalizes_sell_size_to_sdk_precision(monkeypatch: pytest.MonkeyPatch) -> None:
    builder, sdk_client = make_builder(monkeypatch)

    builder.build_limit_order(
        LimitOrderRequest(
            token_id="123",
            side="SELL",
            price=0.22,
            size=2.075,
            tick_size="0.01",
        ),
    )

    assert sdk_client.last_order_args is not None
    assert float(sdk_client.last_order_args.price) == pytest.approx(0.22)
    assert float(sdk_client.last_order_args.size) == pytest.approx(2.07)


def test_build_limit_order_passes_sdk_options_object(monkeypatch: pytest.MonkeyPatch) -> None:
    builder, sdk_client = make_builder(monkeypatch)

    builder.build_limit_order(
        LimitOrderRequest(
            token_id="123",
            side="BUY",
            price=0.50,
            size=10.0,
            tick_size="0.01",
            neg_risk=False,
        ),
    )

    assert hasattr(sdk_client.last_options, "tick_size")
    assert hasattr(sdk_client.last_options, "neg_risk")


def test_build_limit_order_normalizes_sdk_signed_order_object(monkeypatch: pytest.MonkeyPatch) -> None:
    builder, sdk_client = make_builder(monkeypatch)
    sdk_client.create_order = MagicMock(return_value=FakeSignedOrder())

    signed = builder.build_limit_order(
        LimitOrderRequest(
            token_id="123",
            side="BUY",
            price=0.5,
            size=10.0,
        ),
    )

    assert signed["signature"] == "0xobjsig"
    assert "timestamp" in signed  # V2: no feeRateBps in order struct


def test_build_limit_order_normalizes_v2_dataclass_signed_order(monkeypatch: pytest.MonkeyPatch) -> None:
    builder, sdk_client = make_builder(monkeypatch)
    sdk_client.create_order = MagicMock(
        return_value=FakeDataclassSignedOrder(
            signature="0xdataclasssig",
            timestamp="1713398400000",
            builder="0x" + "0" * 64,
            tokenId="123",
            price="0.5",
            size="10",
        ),
    )

    signed = builder.build_limit_order(
        LimitOrderRequest(
            token_id="123",
            side="BUY",
            price=0.5,
            size=10.0,
        ),
    )

    assert signed["signature"] == "0xdataclasssig"
    assert signed["timestamp"] == "1713398400000"
    assert "feeRateBps" not in signed


def test_build_limit_order_invalid_side(monkeypatch: pytest.MonkeyPatch) -> None:
    builder, _ = make_builder(monkeypatch)

    with pytest.raises(OrderBuilderError, match="Unsupported side"):
        builder.build_limit_order(
            LimitOrderRequest(
                token_id="123",
                side="HOLD",
                price=0.5,
                size=100,
            ),
        )


def test_build_limit_order_maps_no_to_buy(monkeypatch: pytest.MonkeyPatch) -> None:
    builder, sdk_client = make_builder(monkeypatch)

    builder.build_limit_order(
        LimitOrderRequest(
            token_id="123",
            side="NO",
            price=0.41,
            size=3.0,
        ),
    )

    # Opening a bearish position buys NO token.
    assert sdk_client.last_order_args is not None
    assert sdk_client.last_order_args.side == "BUY"


def test_build_limit_order_maps_down_to_buy(monkeypatch: pytest.MonkeyPatch) -> None:
    builder, sdk_client = make_builder(monkeypatch)

    builder.build_limit_order(
        LimitOrderRequest(
            token_id="123",
            side="DOWN",
            price=0.41,
            size=3.0,
        ),
    )

    assert sdk_client.last_order_args is not None
    assert sdk_client.last_order_args.side == "BUY"


def test_builder_preserves_valid_sdk_rounding_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(
        order_builder_module.sdk_order_builder_module.ROUNDING_CONFIG,
        "0.01",
        RoundConfig(price=2, size=2, amount=4),
    )

    _builder, _sdk_client = make_builder(monkeypatch)

    patched = order_builder_module.sdk_order_builder_module.ROUNDING_CONFIG["0.01"]
    assert int(patched.price) == 2
    assert int(patched.size) == 2
    assert int(patched.amount) == 4


def test_builder_patches_inverted_sdk_rounding_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(
        order_builder_module.sdk_order_builder_module.ROUNDING_CONFIG,
        "0.01",
        RoundConfig(price=2, size=4, amount=2),
    )

    _builder, _sdk_client = make_builder(monkeypatch)

    patched = order_builder_module.sdk_order_builder_module.ROUNDING_CONFIG["0.01"]
    assert int(patched.price) == 2
    assert int(patched.size) == 2
    assert int(patched.amount) == 4


def test_builder_coerces_round_config_to_side_aware_buy_precision() -> None:
    coerced = SignedOrderBuilder.coerce_round_config_for_side(
        RoundConfig(price=2, size=4, amount=2),
        "BUY",
    )

    assert int(coerced.price) == 2
    assert int(coerced.size) == 4
    assert int(coerced.amount) == 2


def test_build_market_order_uses_market_order_args_with_builder_code(monkeypatch: pytest.MonkeyPatch) -> None:
    builder, sdk_client = make_builder(monkeypatch)

    signed = builder.build_market_order(
        MarketOrderRequest(
            token_id="123",
            side="BUY",
            amount_usdc=5.559,
            price=0.77,
        ),
    )

    assert signed["signature"] == "0xmarketsig"
    assert sdk_client.last_market_order_args is not None
    assert sdk_client.last_market_order_args.amount == pytest.approx(5.55)
    assert hasattr(sdk_client.last_market_order_args, "builder_code")
    assert hasattr(sdk_client.last_market_order_args, "metadata")


def test_build_limit_order_v2_succeeds_without_fee_rate_bps(monkeypatch: pytest.MonkeyPatch) -> None:
    """V2: SDK no longer returns feeRateBps — build_limit_order must not raise."""
    builder, sdk_client = make_builder(monkeypatch)

    def no_fee_v2(*args, **kwargs):
        # V2 SDK returns timestamp + builder but no feeRateBps
        return {"signature": "0xsig", "timestamp": "1713398400000", "builder": "0x" + "0" * 64}

    sdk_client.create_order = no_fee_v2

    signed = builder.build_limit_order(
        LimitOrderRequest(token_id="123", side="BUY", price=0.5, size=100),
    )

    assert signed["signature"] == "0xsig"
    assert "feeRateBps" not in signed
