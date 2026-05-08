from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_DOWN
from types import SimpleNamespace
from typing import Any

import pytest

from src.btc_auto import BTCAutoConfig, SignalResult
from src.btc_auto.candidate_selector import ArbOpportunity, DCAOpportunity, StrategyOpportunity
from src.btc_auto.executor import BTCExecutor, Position
from src.btc_auto.market_finder import Market
from src.btc_auto.resilience import OrderValidationError
from src.btc_auto.strategies.models import StrategyDecision
from src.execution.order_builder import OrderBuilderError


class _FakeTradesTable:
    def put_item(self, **_kwargs):
        return {}

    def update_item(self, **_kwargs):
        return {}


class _FakeDcaTable:
    def __init__(self) -> None:
        self.items: dict[tuple[str, str], dict[str, Any]] = {}

    def get_item(self, *, Key: dict[str, str]):
        item = self.items.get((Key["pk"], Key["sk"]))
        return {"Item": item} if item is not None else {}

    def put_item(self, *, Item: dict[str, Any]):
        self.items[(str(Item["pk"]), str(Item["sk"]))] = Item
        return {}


class _FakeCLOBClient:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.funder_address = "0xfunder"
        self.host = ""

    async def post_signed_order(
        self,
        payload,
        order_type: str = "GTC",
        post_only: bool = False,
        idempotency_key: str | None = None,
    ):
        call_payload = dict(payload)
        call_payload["__order_type"] = order_type
        call_payload["__post_only"] = post_only
        call_payload["__idempotency_key"] = idempotency_key
        self.calls.append(call_payload)
        return SimpleNamespace(success=True, order_id="order-1", error=None)

    async def cancel_all(self):
        return SimpleNamespace(success=True)


class _FakeCLOBClientMinSizeRejectOnce:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.funder_address = "0xfunder"
        self._rejected_once = False

    async def post_signed_order(
        self,
        payload,
        order_type: str = "GTC",
        post_only: bool = False,
        idempotency_key: str | None = None,
    ):
        call_payload = dict(payload)
        call_payload["__order_type"] = order_type
        call_payload["__post_only"] = post_only
        call_payload["__idempotency_key"] = idempotency_key
        self.calls.append(call_payload)
        size = float(call_payload.get("size") or 0.0)
        if not self._rejected_once and size < 5.0:
            self._rejected_once = True
            raise RuntimeError(
                "CLOB order failed: PolyApiException[status_code=400, error_message={'error': "
                "'order abc is invalid. Size (2.02) lower than the minimum: 5'}]"
            )
        return SimpleNamespace(success=True, order_id="order-1", error=None)

    async def cancel_all(self):
        return SimpleNamespace(success=True)


class _FakeOrderBuilder:
    def build_limit_order(self, request):  # noqa: ANN001 - test double
        return {
            "token_id": getattr(request, "token_id", ""),
            "side": getattr(request, "side", ""),
            "price": float(getattr(request, "price", 0.0)),
            "size": float(getattr(request, "size", 0.0)),
        }


class _FakeCLOBClientFailTwiceThenSuccess:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.funder_address = "0xfunder"
        self._attempt = 0

    async def post_signed_order(
        self,
        payload,
        order_type: str = "GTC",
        post_only: bool = False,
        idempotency_key: str | None = None,
    ):
        self._attempt += 1
        call_payload = dict(payload)
        call_payload["__order_type"] = order_type
        call_payload["__post_only"] = post_only
        call_payload["__idempotency_key"] = idempotency_key
        self.calls.append(call_payload)
        if self._attempt < 3:
            return SimpleNamespace(success=False, order_id="", error="no immediate match")
        return SimpleNamespace(success=True, order_id="order-3", error=None)

    async def cancel_all(self):
        return SimpleNamespace(success=True)


class _FakeOrderBuilderRoundPriceDown:
    def build_limit_order(self, request):  # noqa: ANN001 - test double
        raw_price = float(getattr(request, "price", 0.0))
        rounded_price = float(Decimal(str(raw_price)).quantize(Decimal("0.01"), rounding=ROUND_DOWN))
        return {
            "token_id": getattr(request, "token_id", ""),
            "side": getattr(request, "side", ""),
            "price": rounded_price,
            "size": float(getattr(request, "size", 0.0)),
        }


class _FakeCLOBClientBuyMinNotionalReject:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.funder_address = "0xfunder"

    async def post_signed_order(
        self,
        payload,
        order_type: str = "GTC",
        post_only: bool = False,
        idempotency_key: str | None = None,
    ):
        call_payload = dict(payload)
        call_payload["__order_type"] = order_type
        call_payload["__post_only"] = post_only
        call_payload["__idempotency_key"] = idempotency_key
        self.calls.append(call_payload)

        side = str(call_payload.get("side") or "").strip().upper()
        price = float(call_payload.get("price") or 0.0)
        size = float(call_payload.get("size") or 0.0)
        amount = price * size

        if side in {"YES", "NO", "BUY"} and amount < 1.0:
            raise RuntimeError(
                "CLOB order failed: PolyApiException[status_code=400, error_message={'error': "
                f"'invalid amount for a marketable BUY order (${amount:.4f}), min size: $1'"
                "}]"
            )
        return SimpleNamespace(success=True, order_id="order-1", error=None)

    async def cancel_all(self):
        return SimpleNamespace(success=True)


class _FakeCLOBClientSdkLikeBuyMinNotionalReject:
    """Reject when SDK/CLOB-like maker notional truncates below $1.

    SDK-like approximation used here:
    - size rounded down to 4 decimals
    - maker notional rounded down to 2 decimals
    """

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.funder_address = "0xfunder"

    async def post_signed_order(
        self,
        payload,
        order_type: str = "GTC",
        post_only: bool = False,
        idempotency_key: str | None = None,
    ):
        call_payload = dict(payload)
        call_payload["__order_type"] = order_type
        call_payload["__post_only"] = post_only
        call_payload["__idempotency_key"] = idempotency_key
        self.calls.append(call_payload)

        side = str(call_payload.get("side") or "").strip().upper()
        price_dec = Decimal(str(float(call_payload.get("price") or 0.0)))
        size_dec = Decimal(str(float(call_payload.get("size") or 0.0))).quantize(
            Decimal("0.0001"),
            rounding=ROUND_DOWN,
        )
        maker_notional = (size_dec * price_dec).quantize(Decimal("0.01"), rounding=ROUND_DOWN)

        if side in {"YES", "NO", "BUY"} and maker_notional < Decimal("1.00"):
            raise RuntimeError(
                "CLOB order failed: PolyApiException[status_code=400, error_message={'error': "
                f"'invalid amount for a marketable BUY order (${maker_notional:.2f}), min size: $1'"
                "}]"
            )
        return SimpleNamespace(success=True, order_id="order-1", error=None)

    async def cancel_all(self):
        return SimpleNamespace(success=True)


def _sdk_like_maker_notional(price: float, size: float) -> float:
    price_dec = Decimal(str(price))
    size_dec = Decimal(str(size)).quantize(Decimal("0.0001"), rounding=ROUND_DOWN)
    notional = (size_dec * price_dec).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
    return float(notional)


def _make_market() -> Market:
    return Market(
        market_id="m1",
        question="BTC up down 5 minute",
        yes_price=0.58,
        no_price=0.42,
        yes_ratio_pct=58.0,
        liquidity=200.0,
        closes_at=datetime.now(timezone.utc) + timedelta(minutes=4),
        yes_token="yes-token",
        no_token="no-token",
    )


def _make_market_price_0505() -> Market:
    return Market(
        market_id="m-round",
        question="BTC up down 5 minute",
        yes_price=0.505,
        no_price=0.495,
        yes_ratio_pct=50.5,
        liquidity=200.0,
        closes_at=datetime.now(timezone.utc) + timedelta(minutes=4),
        yes_token="yes-token",
        no_token="no-token",
    )


def _make_market_with_min_shares(min_shares: float):
    closes_at = datetime.now(timezone.utc) + timedelta(minutes=4)
    return SimpleNamespace(
        market_id="m-min-shares",
        question="BTC up down 5 minute",
        yes_price=0.58,
        no_price=0.42,
        yes_ratio_pct=58.0,
        liquidity=120.0,
        closes_at=closes_at,
        yes_token="yes-token",
        no_token="no-token",
        min_shares=float(min_shares),
    )


def test_fixed_sizing() -> None:
    config = BTCAutoConfig.from_mapping({"sizing": {"mode": "fixed", "fixed_amount_usdc": 12.0}})
    executor = BTCExecutor(config=config, trades_table=_FakeTradesTable())
    amount = executor._compute_order_amount(
        sizing_mode="fixed",
        signal=SignalResult(direction="UP", score=70, breakdown={}, timestamp=datetime.now(timezone.utc)),
        session_capital=100.0,
        entry_price=0.58,
    )
    assert amount == 12.0


def test_kelly_sizing_positive() -> None:
    config = BTCAutoConfig.from_mapping(
        {
            "sizing": {
                "mode": "kelly",
                "fixed_amount_usdc": 10.0,
                "kelly_fraction": 0.5,
                "max_single_bet_usdc": 100.0,
            }
        }
    )
    executor = BTCExecutor(config=config, trades_table=_FakeTradesTable())
    amount = executor._compute_order_amount(
        sizing_mode="kelly",
        signal=SignalResult(direction="UP", score=80, breakdown={}, timestamp=datetime.now(timezone.utc)),
        session_capital=200.0,
        entry_price=0.45,
    )
    assert amount > 10.0


def test_kelly_negative_fallback_fixed() -> None:
    config = BTCAutoConfig.from_mapping(
        {
            "sizing": {
                "mode": "kelly",
                "fixed_amount_usdc": 10.0,
                "kelly_fraction": 0.5,
                "max_single_bet_usdc": 100.0,
            }
        }
    )
    executor = BTCExecutor(config=config, trades_table=_FakeTradesTable())
    amount = executor._compute_order_amount(
        sizing_mode="kelly",
        signal=SignalResult(direction="DOWN", score=20, breakdown={}, timestamp=datetime.now(timezone.utc)),
        session_capital=200.0,
        entry_price=0.75,
    )
    assert amount == 10.0


def test_kelly_probability_source_prioritizes_primary_before_ml() -> None:
    config = BTCAutoConfig.from_mapping(
        {
            "sizing": {
                "mode": "kelly",
                "fixed_amount_usdc": 1.0,
                "kelly_fraction": 0.5,
                "max_single_bet_usdc": 100.0,
            }
        }
    )
    executor = BTCExecutor(config=config, trades_table=_FakeTradesTable())
    signal = SignalResult(
        direction="UP",
        score=5,
        breakdown={
            "primary_probability": 0.80,
            "ml_probability": 0.55,
        },
        timestamp=datetime.now(timezone.utc),
    )

    amount = executor._compute_order_amount(
        sizing_mode="kelly",
        signal=signal,
        session_capital=100.0,
        entry_price=0.50,
    )

    assert amount > 1.0


def test_direction_to_outcome_mapping() -> None:
    config = BTCAutoConfig.from_mapping({"sizing": {"fixed_amount_usdc": 10.0}})
    fake_clob = _FakeCLOBClient()
    executor = BTCExecutor(
        config=config,
        clob_client=fake_clob,
        order_builder=_FakeOrderBuilder(),  # type: ignore[arg-type]
        trades_table=_FakeTradesTable(),
    )
    market = _make_market()
    session = SimpleNamespace(capital_current=200.0)

    up_position = asyncio.run(
        executor.place_order(
            market=market,
            signal=SignalResult(direction="UP", score=70, breakdown={}, timestamp=datetime.now(timezone.utc)),
            sizing_mode="fixed",
            session=session,
        )
    )
    down_position = asyncio.run(
        executor.place_order(
            market=market,
            signal=SignalResult(direction="DOWN", score=30, breakdown={}, timestamp=datetime.now(timezone.utc)),
            sizing_mode="fixed",
            session=session,
        )
    )

    assert up_position is not None
    assert down_position is not None
    assert up_position.outcome == "YES"
    assert down_position.outcome == "NO"


def test_order_size_uses_notional_divided_by_price() -> None:
    config = BTCAutoConfig.from_mapping({"sizing": {"mode": "fixed", "fixed_amount_usdc": 10.0}})
    fake_clob = _FakeCLOBClient()
    executor = BTCExecutor(
        config=config,
        clob_client=fake_clob,
        order_builder=_FakeOrderBuilder(),  # type: ignore[arg-type]
        trades_table=_FakeTradesTable(),
    )
    market = _make_market()  # yes_price=0.58
    session = SimpleNamespace(capital_current=100.0)

    position = asyncio.run(
        executor.place_order(
            market=market,
            signal=SignalResult(direction="UP", score=70, breakdown={}, timestamp=datetime.now(timezone.utc)),
            sizing_mode="fixed",
            session=session,
        )
    )

    assert position is not None
    assert len(fake_clob.calls) == 1
    submitted_size = float(fake_clob.calls[0]["size"])
    assert abs(submitted_size - (10.0 / 0.58)) < 1e-6
    assert abs(position.amount_usdc - 10.0) < 1e-6


def test_allow_order_when_budget_is_one_usdc() -> None:
    config = BTCAutoConfig.from_mapping({"sizing": {"mode": "fixed", "fixed_amount_usdc": 1.0}})
    fake_clob = _FakeCLOBClient()
    executor = BTCExecutor(
        config=config,
        clob_client=fake_clob,
        order_builder=_FakeOrderBuilder(),  # type: ignore[arg-type]
        trades_table=_FakeTradesTable(),
    )
    market = _make_market()
    session = SimpleNamespace(capital_current=100.0)

    position = asyncio.run(
        executor.place_order(
            market=market,
            signal=SignalResult(direction="UP", score=70, breakdown={}, timestamp=datetime.now(timezone.utc)),
            sizing_mode="fixed",
            session=session,
        )
    )

    assert position is not None
    assert len(fake_clob.calls) == 1
    submitted_size = float(fake_clob.calls[0]["size"])
    assert submitted_size >= (1.0 / 0.58)
    assert _sdk_like_maker_notional(price=0.58, size=submitted_size) >= 1.0


def test_retry_with_exchange_min_size_when_clob_rejects() -> None:
    config = BTCAutoConfig.from_mapping({"sizing": {"mode": "fixed", "fixed_amount_usdc": 1.0}})
    fake_clob = _FakeCLOBClientMinSizeRejectOnce()
    executor = BTCExecutor(
        config=config,
        clob_client=fake_clob,
        order_builder=_FakeOrderBuilder(),  # type: ignore[arg-type]
        trades_table=_FakeTradesTable(),
    )
    market = _make_market()
    session = SimpleNamespace(capital_current=100.0)

    position = asyncio.run(
        executor.place_order(
            market=market,
            signal=SignalResult(direction="UP", score=70, breakdown={}, timestamp=datetime.now(timezone.utc)),
            sizing_mode="fixed",
            session=session,
        )
    )

    assert position is not None
    assert len(fake_clob.calls) == 2
    first_size = float(fake_clob.calls[0]["size"])
    second_size = float(fake_clob.calls[1]["size"])
    assert first_size >= (1.0 / 0.58)
    assert _sdk_like_maker_notional(price=0.58, size=first_size) >= 1.0
    assert second_size == 5.0
    assert abs(position.amount_usdc - (5.0 * 0.58)) < 1e-6


def test_one_usdc_order_survives_sdk_like_buy_min_notional_rounding() -> None:
    config = BTCAutoConfig.from_mapping({"sizing": {"mode": "fixed", "fixed_amount_usdc": 1.0}})
    fake_clob = _FakeCLOBClientSdkLikeBuyMinNotionalReject()
    executor = BTCExecutor(
        config=config,
        clob_client=fake_clob,
        order_builder=_FakeOrderBuilder(),  # type: ignore[arg-type]
        trades_table=_FakeTradesTable(),
    )
    market = _make_market()
    session = SimpleNamespace(capital_current=100.0)

    position = asyncio.run(
        executor.place_order(
            market=market,
            signal=SignalResult(direction="DOWN", score=57, breakdown={}, timestamp=datetime.now(timezone.utc)),
            sizing_mode="fixed",
            session=session,
        )
    )

    assert position is not None
    assert len(fake_clob.calls) == 1
    submitted_price = float(fake_clob.calls[0]["price"])
    submitted_size = float(fake_clob.calls[0]["size"])
    assert _sdk_like_maker_notional(price=submitted_price, size=submitted_size) >= 1.0


def test_one_usdc_order_survives_price_round_down_to_tick() -> None:
    config = BTCAutoConfig.from_mapping({"sizing": {"mode": "fixed", "fixed_amount_usdc": 1.0}})
    fake_clob = _FakeCLOBClientBuyMinNotionalReject()
    executor = BTCExecutor(
        config=config,
        clob_client=fake_clob,
        order_builder=_FakeOrderBuilderRoundPriceDown(),  # type: ignore[arg-type]
        trades_table=_FakeTradesTable(),
    )
    market = _make_market_price_0505()
    session = SimpleNamespace(capital_current=100.0)

    position = asyncio.run(
        executor.place_order(
            market=market,
            signal=SignalResult(direction="UP", score=70, breakdown={}, timestamp=datetime.now(timezone.utc)),
            sizing_mode="fixed",
            session=session,
        )
    )

    assert position is not None
    assert len(fake_clob.calls) == 1
    submitted_price = float(fake_clob.calls[0]["price"])
    submitted_size = float(fake_clob.calls[0]["size"])
    assert submitted_price == 0.50
    assert (submitted_price * submitted_size) >= 1.0


def test_market_like_mode_uses_fok_with_configured_retry_window() -> None:
    class _FakeCLOBClientFailFourThenSuccess:
        def __init__(self) -> None:
            self.calls: list[dict[str, Any]] = []
            self.funder_address = "0xfunder"
            self._attempt = 0

        async def post_signed_order(
            self,
            payload,
            order_type: str = "GTC",
            post_only: bool = False,
            idempotency_key: str | None = None,
        ):
            self._attempt += 1
            call_payload = dict(payload)
            call_payload["__order_type"] = order_type
            call_payload["__post_only"] = post_only
            call_payload["__idempotency_key"] = idempotency_key
            self.calls.append(call_payload)
            if self._attempt < 5:
                return SimpleNamespace(success=False, order_id="", error="no immediate match")
            return SimpleNamespace(success=True, order_id="order-5", error=None)

        async def cancel_all(self):
            return SimpleNamespace(success=True)

    config = BTCAutoConfig.from_mapping(
        {
            "entry": {
                "execution_mode": "market_like_fok",
                "market_like_fok_retry_attempts": 5,
                "market_like_fok_retry_delay_ms": 0,
            },
            "nash": {"force_mode": "market_like_fok"},
            "sizing": {"mode": "fixed", "fixed_amount_usdc": 1.0},
        }
    )
    fake_clob = _FakeCLOBClientFailFourThenSuccess()
    executor = BTCExecutor(
        config=config,
        clob_client=fake_clob,
        order_builder=_FakeOrderBuilder(),  # type: ignore[arg-type]
        trades_table=_FakeTradesTable(),
    )
    market = _make_market()
    session = SimpleNamespace(capital_current=100.0)

    position = asyncio.run(
        executor.place_order(
            market=market,
            signal=SignalResult(direction="UP", score=70, breakdown={}, timestamp=datetime.now(timezone.utc)),
            sizing_mode="fixed",
            session=session,
        )
    )

    assert position is not None
    assert len(fake_clob.calls) == 5
    assert all(str(call.get("__order_type")) == "FOK" for call in fake_clob.calls)


def test_market_like_mode_prices_from_best_ask_plus_buffer() -> None:
    config = BTCAutoConfig.from_mapping(
        {
            "entry": {
                "execution_mode": "market_like_fok",
                "market_like_best_ask_buffer_ticks": 4,
                "market_like_fok_retry_attempts": 1,
                "market_like_fok_retry_delay_ms": 0,
            },
            "nash": {"force_mode": "market_like_fok"},
            "sizing": {"mode": "fixed", "fixed_amount_usdc": 1.0},
        }
    )
    fake_clob = _FakeCLOBClient()
    executor = BTCExecutor(
        config=config,
        clob_client=fake_clob,
        order_builder=_FakeOrderBuilder(),  # type: ignore[arg-type]
        trades_table=_FakeTradesTable(),
    )

    async def _fake_fetch_best_ask(*, token_id: str | None) -> float | None:
        if token_id is None:
            return None
        return 0.61

    executor._fetch_best_ask = _fake_fetch_best_ask  # type: ignore[method-assign]

    market = _make_market()  # fallback yes price = 0.58, best ask + 4 ticks => 0.65
    session = SimpleNamespace(capital_current=100.0)

    position = asyncio.run(
        executor.place_order(
            market=market,
            signal=SignalResult(direction="UP", score=70, breakdown={}, timestamp=datetime.now(timezone.utc)),
            sizing_mode="fixed",
            session=session,
        )
    )

    assert position is not None
    assert len(fake_clob.calls) == 1
    submitted_price = float(fake_clob.calls[0]["price"])
    assert submitted_price == 0.65


def test_market_like_mode_uses_resolved_clob_tick_for_buffer() -> None:
    config = BTCAutoConfig.from_mapping(
        {
            "entry": {
                "execution_mode": "market_like_fok",
                "market_like_best_ask_buffer_ticks": 4,
                "market_like_fok_retry_attempts": 1,
                "market_like_fok_retry_delay_ms": 0,
            },
            "nash": {"force_mode": "market_like_fok"},
            "sizing": {"mode": "fixed", "fixed_amount_usdc": 1.0},
        }
    )
    fake_clob = _FakeCLOBClient()
    executor = BTCExecutor(
        config=config,
        clob_client=fake_clob,
        order_builder=_FakeOrderBuilder(),  # type: ignore[arg-type]
        trades_table=_FakeTradesTable(),
    )

    async def _fake_fetch_best_ask(*, token_id: str | None) -> float | None:
        if token_id is None:
            return None
        return 0.611

    executor._fetch_best_ask = _fake_fetch_best_ask  # type: ignore[method-assign]

    market = _make_market()
    market.minimum_tick_size = 0.001
    session = SimpleNamespace(capital_current=100.0)

    position = asyncio.run(
        executor.place_order(
            market=market,
            signal=SignalResult(direction="UP", score=70, breakdown={}, timestamp=datetime.now(timezone.utc)),
            sizing_mode="fixed",
            session=session,
        )
    )

    assert position is not None
    assert len(fake_clob.calls) == 1
    submitted_price = float(fake_clob.calls[0]["price"])
    assert submitted_price == pytest.approx(0.615)


def test_place_order_skips_when_clob_market_info_not_accepting() -> None:
    config = BTCAutoConfig.from_mapping({"sizing": {"mode": "fixed", "fixed_amount_usdc": 1.0}})
    fake_clob = _FakeCLOBClient()
    executor = BTCExecutor(
        config=config,
        clob_client=fake_clob,
        order_builder=_FakeOrderBuilder(),  # type: ignore[arg-type]
        trades_table=_FakeTradesTable(),
    )

    async def _fake_fetch_clob_market_info(market: object) -> dict[str, object] | None:
        _ = market
        return {
            "closed": True,
            "active": True,
            "accepting_orders": False,
            "enable_order_book": False,
        }

    executor._fetch_clob_market_info = _fake_fetch_clob_market_info  # type: ignore[method-assign]
    market = _make_market()
    market.condition_id = "0xcondition"
    session = SimpleNamespace(capital_current=100.0)

    position = asyncio.run(
        executor.place_order(
            market=market,
            signal=SignalResult(direction="UP", score=70, breakdown={}, timestamp=datetime.now(timezone.utc)),
            sizing_mode="fixed",
            session=session,
        )
    )

    assert position is None
    assert fake_clob.calls == []
    assert executor.get_last_skip_info()["code"] == "CLOB_MARKET_NOT_ACCEPTING"
    assert executor.get_last_skip_info()["reason"] == "closed"


def test_skip_info_for_budget_below_market_min_shares() -> None:
    config = BTCAutoConfig.from_mapping({"sizing": {"mode": "fixed", "fixed_amount_usdc": 1.0}})
    fake_clob = _FakeCLOBClient()
    executor = BTCExecutor(
        config=config,
        clob_client=fake_clob,
        order_builder=_FakeOrderBuilder(),  # type: ignore[arg-type]
        trades_table=_FakeTradesTable(),
    )
    market = _make_market_with_min_shares(100.0)
    session = SimpleNamespace(capital_current=100.0)

    position = asyncio.run(
        executor.place_order(
            market=market,
            signal=SignalResult(direction="UP", score=70, breakdown={}, timestamp=datetime.now(timezone.utc)),
            sizing_mode="fixed",
            session=session,
        )
    )

    assert position is None
    skip_info = executor.get_last_skip_info()
    assert skip_info.get("code") == "BUDGET_BELOW_MARKET_MIN_SHARES"
    assert str(skip_info.get("message") or "").strip() == "budget below minimum shares"


def test_skip_info_for_market_like_no_match_after_retries() -> None:
    class _AlwaysNoMatchCLOB:
        def __init__(self) -> None:
            self.calls: list[dict[str, Any]] = []
            self.funder_address = "0xfunder"

        async def post_signed_order(
            self,
            payload,
            order_type: str = "GTC",
            post_only: bool = False,
            idempotency_key: str | None = None,
        ):
            call_payload = dict(payload)
            call_payload["__order_type"] = order_type
            call_payload["__post_only"] = post_only
            call_payload["__idempotency_key"] = idempotency_key
            self.calls.append(call_payload)
            return SimpleNamespace(success=False, order_id="", error="no immediate match")

        async def cancel_all(self):
            return SimpleNamespace(success=True)

    config = BTCAutoConfig.from_mapping(
        {
            "entry": {
                "execution_mode": "market_like_fok",
                "market_like_fok_retry_attempts": 5,
                "market_like_fok_retry_delay_ms": 0,
            },
            "nash": {"force_mode": "market_like_fok"},
            "sizing": {"mode": "fixed", "fixed_amount_usdc": 1.0},
        }
    )
    fake_clob = _AlwaysNoMatchCLOB()
    executor = BTCExecutor(
        config=config,
        clob_client=fake_clob,
        order_builder=_FakeOrderBuilder(),  # type: ignore[arg-type]
        trades_table=_FakeTradesTable(),
    )
    market = _make_market()
    session = SimpleNamespace(capital_current=100.0)

    position = asyncio.run(
        executor.place_order(
            market=market,
            signal=SignalResult(direction="UP", score=70, breakdown={}, timestamp=datetime.now(timezone.utc)),
            sizing_mode="fixed",
            session=session,
        )
    )

    assert position is None
    assert len(fake_clob.calls) == 5
    skip_info = executor.get_last_skip_info()
    assert skip_info.get("code") == "MARKET_LIKE_NO_MATCH"
    assert str(skip_info.get("message") or "").strip() == "market-like did not match after retries"


def test_skip_info_for_market_like_invalid_amounts_error() -> None:
    class _InvalidAmountsCLOB:
        def __init__(self) -> None:
            self.calls: list[dict[str, Any]] = []
            self.funder_address = "0xfunder"

        async def post_signed_order(
            self,
            payload,
            order_type: str = "GTC",
            post_only: bool = False,
            idempotency_key: str | None = None,
        ):
            call_payload = dict(payload)
            call_payload["__order_type"] = order_type
            call_payload["__post_only"] = post_only
            call_payload["__idempotency_key"] = idempotency_key
            self.calls.append(call_payload)
            raise RuntimeError(
                "CLOB order failed: PolyApiException[status_code=400, error_message={'error': "
                "'invalid amounts, the market buy orders maker amount supports a max accuracy of 2 decimals, "
                "taker amount a max of 4 decimals'}]"
            )

        async def cancel_all(self):
            return SimpleNamespace(success=True)

    config = BTCAutoConfig.from_mapping(
        {
            "entry": {
                "execution_mode": "market_like_fok",
                "market_like_fok_retry_attempts": 5,
                "market_like_fok_retry_delay_ms": 0,
            },
            "nash": {"force_mode": "market_like_fok"},
            "sizing": {"mode": "fixed", "fixed_amount_usdc": 1.0},
        }
    )
    fake_clob = _InvalidAmountsCLOB()
    executor = BTCExecutor(
        config=config,
        clob_client=fake_clob,
        order_builder=_FakeOrderBuilder(),  # type: ignore[arg-type]
        trades_table=_FakeTradesTable(),
    )
    market = _make_market()
    session = SimpleNamespace(capital_current=100.0)

    position = asyncio.run(
        executor.place_order(
            market=market,
            signal=SignalResult(direction="DOWN", score=57, breakdown={}, timestamp=datetime.now(timezone.utc)),
            sizing_mode="fixed",
            session=session,
        )
    )

    assert position is None
    assert len(fake_clob.calls) == 1
    skip_info = executor.get_last_skip_info()
    assert skip_info.get("code") == "MARKET_LIKE_INVALID_ORDER_AMOUNT"
    assert str(skip_info.get("message") or "").strip() == "market-like order rejected: invalid amount precision"
    assert "invalid amounts" in str(skip_info.get("error") or "")


def test_skip_info_for_market_like_unknown_failure_uses_fallback_code() -> None:
    class _UnknownFailureCLOB:
        def __init__(self) -> None:
            self.calls: list[dict[str, Any]] = []
            self.funder_address = "0xfunder"

        async def post_signed_order(
            self,
            payload,
            order_type: str = "GTC",
            post_only: bool = False,
            idempotency_key: str | None = None,
        ):
            call_payload = dict(payload)
            call_payload["__order_type"] = order_type
            call_payload["__post_only"] = post_only
            call_payload["__idempotency_key"] = idempotency_key
            self.calls.append(call_payload)
            raise RuntimeError("CLOB order failed: upstream gateway timeout while posting order")

        async def cancel_all(self):
            return SimpleNamespace(success=True)

    config = BTCAutoConfig.from_mapping(
        {
            "entry": {
                "execution_mode": "market_like_fok",
                "market_like_fok_retry_attempts": 5,
                "market_like_fok_retry_delay_ms": 0,
            },
            "nash": {"force_mode": "market_like_fok"},
            "sizing": {"mode": "fixed", "fixed_amount_usdc": 1.0},
        }
    )
    fake_clob = _UnknownFailureCLOB()
    executor = BTCExecutor(
        config=config,
        clob_client=fake_clob,
        order_builder=_FakeOrderBuilder(),  # type: ignore[arg-type]
        trades_table=_FakeTradesTable(),
    )
    market = _make_market()
    session = SimpleNamespace(capital_current=100.0)

    position = asyncio.run(
        executor.place_order(
            market=market,
            signal=SignalResult(direction="UP", score=64, breakdown={}, timestamp=datetime.now(timezone.utc)),
            sizing_mode="fixed",
            session=session,
        )
    )

    assert position is None
    assert len(fake_clob.calls) == 1
    skip_info = executor.get_last_skip_info()
    assert skip_info.get("code") == "MARKET_LIKE_ORDER_FAILED"
    assert str(skip_info.get("message") or "").strip() == "market-like entry failed"
    assert "gateway timeout" in str(skip_info.get("error") or "")


def test_place_order_rejects_invalid_entry_price() -> None:
    executor = BTCExecutor(config=BTCAutoConfig(), trades_table=_FakeTradesTable())
    market = _make_market()
    market.yes_price = 0.0
    session = SimpleNamespace(capital_current=100.0)

    with pytest.raises(RuntimeError, match="Invalid entry price"):
        asyncio.run(
            executor.place_order(
                market=market,
                signal=SignalResult(direction="UP", score=70, breakdown={}, timestamp=datetime.now(timezone.utc)),
                sizing_mode="fixed",
                session=session,
            )
        )


def test_place_order_rejects_non_positive_normalized_price(monkeypatch: pytest.MonkeyPatch) -> None:
    executor = BTCExecutor(config=BTCAutoConfig(), trades_table=_FakeTradesTable())
    monkeypatch.setattr(executor, "_normalize_order_price", lambda _price, **_kwargs: 0.0)
    session = SimpleNamespace(capital_current=100.0)

    with pytest.raises(RuntimeError, match="Invalid normalized entry price"):
        asyncio.run(
            executor.place_order(
                market=_make_market(),
                signal=SignalResult(direction="UP", score=70, breakdown={}, timestamp=datetime.now(timezone.utc)),
                sizing_mode="fixed",
                session=session,
            )
        )


def test_place_order_rejects_non_positive_amount(monkeypatch: pytest.MonkeyPatch) -> None:
    executor = BTCExecutor(config=BTCAutoConfig(), trades_table=_FakeTradesTable())
    monkeypatch.setattr(executor, "_compute_order_amount", lambda **_kwargs: 0.0)
    session = SimpleNamespace(capital_current=100.0)

    with pytest.raises(RuntimeError, match="Computed order amount is not positive"):
        asyncio.run(
            executor.place_order(
                market=_make_market(),
                signal=SignalResult(direction="UP", score=70, breakdown={}, timestamp=datetime.now(timezone.utc)),
                sizing_mode="fixed",
                session=session,
            )
        )


# ── Low-balance guard ─────────────────────────────────────────────────────────


def _signal(score: int = 70) -> SignalResult:
    return SignalResult(direction="UP", score=score, breakdown={}, timestamp=datetime.now(timezone.utc))


def _kelly_config(
    *,
    threshold: float = 20.0,
    safe_amount: float = 1.0,
    fixed_fallback: float = 1.0,
    max_bet: float = 100.0,
) -> BTCAutoConfig:
    return BTCAutoConfig.from_mapping(
        {
            "sizing": {
                "mode": "kelly",
                "fixed_amount_usdc": fixed_fallback,
                "kelly_fraction": 0.5,
                "max_single_bet_usdc": max_bet,
                "low_balance_threshold_usdc": threshold,
                "low_balance_fixed_usdc": safe_amount,
            }
        }
    )


def test_low_balance_guard_fires_for_kelly_below_threshold() -> None:
    """Kelly mode: balance below threshold → guard returns safe amount."""
    config = _kelly_config(threshold=20.0, safe_amount=1.0)
    executor = BTCExecutor(config=config, trades_table=_FakeTradesTable())
    amount = executor._compute_order_amount(
        sizing_mode="kelly",
        signal=_signal(score=80),
        session_capital=15.0,
        entry_price=0.55,
    )
    assert amount == 1.0


def test_low_balance_guard_fires_for_fixed_mode_above_safe_amount() -> None:
    """Fixed mode with amount > safe: balance below threshold → guard wins."""
    config = BTCAutoConfig.from_mapping(
        {
            "sizing": {
                "mode": "fixed",
                "fixed_amount_usdc": 5.0,
                "low_balance_threshold_usdc": 20.0,
                "low_balance_fixed_usdc": 1.0,
            }
        }
    )
    executor = BTCExecutor(config=config, trades_table=_FakeTradesTable())
    amount = executor._compute_order_amount(
        sizing_mode="fixed",
        signal=_signal(),
        session_capital=10.0,
        entry_price=0.55,
    )
    assert amount == 1.0


def test_low_balance_guard_does_not_fire_at_exact_threshold() -> None:
    """Guard is strict-less-than: balance == threshold → normal kelly runs."""
    config = _kelly_config(threshold=20.0, safe_amount=1.0, fixed_fallback=1.0, max_bet=500.0)
    executor = BTCExecutor(config=config, trades_table=_FakeTradesTable())
    amount = executor._compute_order_amount(
        sizing_mode="kelly",
        signal=SignalResult(
            direction="UP",
            score=80,
            breakdown={"posterior_probability": 0.72},
            timestamp=datetime.now(timezone.utc),
        ),
        session_capital=20.0,
        entry_price=0.45,
    )
    # Kelly with p=0.72, price=0.45, capital=20 produces > 1$
    assert amount > 1.0


def test_low_balance_guard_does_not_fire_above_threshold() -> None:
    """Balance above threshold → normal kelly is used, not the safe amount."""
    config = _kelly_config(threshold=20.0, safe_amount=1.0, fixed_fallback=1.0, max_bet=500.0)
    executor = BTCExecutor(config=config, trades_table=_FakeTradesTable())
    amount = executor._compute_order_amount(
        sizing_mode="kelly",
        signal=SignalResult(
            direction="UP",
            score=80,
            breakdown={"posterior_probability": 0.72},
            timestamp=datetime.now(timezone.utc),
        ),
        session_capital=200.0,
        entry_price=0.45,
    )
    assert amount > 1.0


def test_low_balance_guard_uses_configurable_safe_amount() -> None:
    """safe_amount is respected when configured to a non-default value."""
    config = _kelly_config(threshold=50.0, safe_amount=2.5)
    executor = BTCExecutor(config=config, trades_table=_FakeTradesTable())
    amount = executor._compute_order_amount(
        sizing_mode="kelly",
        signal=_signal(),
        session_capital=30.0,
        entry_price=0.55,
    )
    assert amount == 2.5


def test_default_max_single_bet_usdc_is_50() -> None:
    """Default max_single_bet_usdc changed from 100 to 50."""
    config = BTCAutoConfig.from_mapping({})
    assert config.sizing.max_single_bet_usdc == 50.0


def test_sizing_config_new_fields_parse_from_mapping() -> None:
    """low_balance_threshold_usdc and low_balance_fixed_usdc parse correctly."""
    config = BTCAutoConfig.from_mapping(
        {
            "sizing": {
                "low_balance_threshold_usdc": 30.0,
                "low_balance_fixed_usdc": 2.0,
            }
        }
    )
    assert config.sizing.low_balance_threshold_usdc == 30.0
    assert config.sizing.low_balance_fixed_usdc == 2.0


def test_sizing_config_new_fields_clamp_invalid() -> None:
    """Negative threshold clamps to 0; sub-1 safe amount clamps to 1."""
    config = BTCAutoConfig.from_mapping(
        {
            "sizing": {
                "low_balance_threshold_usdc": -5.0,
                "low_balance_fixed_usdc": 0.1,
            }
        }
    )
    assert config.sizing.low_balance_threshold_usdc == 0.0
    assert config.sizing.low_balance_fixed_usdc == 1.0


def test_sizing_config_new_fields_round_trip_as_dict() -> None:
    """New fields survive as_dict → from_mapping round-trip."""
    original = BTCAutoConfig.from_mapping(
        {
            "sizing": {
                "low_balance_threshold_usdc": 25.0,
                "low_balance_fixed_usdc": 1.5,
                "max_single_bet_usdc": 50.0,
            }
        }
    )
    reloaded = BTCAutoConfig.from_mapping(original.as_dict())
    assert reloaded.sizing.low_balance_threshold_usdc == 25.0
    assert reloaded.sizing.low_balance_fixed_usdc == 1.5
    assert reloaded.sizing.max_single_bet_usdc == 50.0


# ── Original tests ─────────────────────────────────────────────────────────────


def test_place_order_skips_when_capital_below_exchange_min_size() -> None:
    config = BTCAutoConfig.from_mapping({"sizing": {"mode": "fixed", "fixed_amount_usdc": 1.0}})
    executor = BTCExecutor(
        config=config,
        clob_client=_FakeCLOBClientMinSizeRejectOnce(),
        order_builder=_FakeOrderBuilder(),  # type: ignore[arg-type]
        trades_table=_FakeTradesTable(),
    )
    session = SimpleNamespace(capital_current=2.0)

    result = asyncio.run(
        executor.place_order(
            market=_make_market(),
            signal=SignalResult(direction="UP", score=70, breakdown={}, timestamp=datetime.now(timezone.utc)),
            sizing_mode="fixed",
            session=session,
        )
    )

    assert result is None
    assert executor.get_last_skip_info().get("code") == "CAPITAL_BELOW_EXCHANGE_MIN_SIZE"


def test_submit_order_without_clob_returns_local_fallback_ids() -> None:
    executor = BTCExecutor(config=BTCAutoConfig(), trades_table=_FakeTradesTable())
    first = asyncio.run(
        executor._submit_order(
            market_id="m1",
            outcome="YES",
            size_shares=1.0,
            price=0.5,
            token_id="t1",
        )
    )
    second = asyncio.run(
        executor._submit_order(
            market_id="m1",
            outcome="YES",
            size_shares=1.0,
            price=0.5,
            token_id="t1",
        )
    )
    assert first == "btc-auto-1"
    assert second == "btc-auto-2"


def test_submit_order_requires_order_builder_when_live_client_present() -> None:
    executor = BTCExecutor(config=BTCAutoConfig(), clob_client=_FakeCLOBClient(), trades_table=_FakeTradesTable())
    with pytest.raises(RuntimeError, match="requires a SignedOrderBuilder"):
        asyncio.run(
            executor._submit_order(
                market_id="m1",
                outcome="YES",
                size_shares=1.0,
                price=0.5,
                token_id="t1",
            )
        )


def test_submit_order_wraps_order_builder_error() -> None:
    class _BrokenBuilder:
        def build_limit_order(self, _request):  # noqa: ANN001
            raise OrderBuilderError("cannot build")

    executor = BTCExecutor(
        config=BTCAutoConfig(),
        clob_client=_FakeCLOBClient(),
        order_builder=_BrokenBuilder(),  # type: ignore[arg-type]
        trades_table=_FakeTradesTable(),
    )
    with pytest.raises(RuntimeError, match="Failed to build signed order"):
        asyncio.run(
            executor._submit_order(
                market_id="m1",
                outcome="YES",
                size_shares=1.0,
                price=0.5,
                token_id="t1",
            )
        )


def test_submit_order_raises_after_exhausting_retries() -> None:
    class _AlwaysFailCLOB:
        async def post_signed_order(self, *_args, **_kwargs):  # noqa: ANN002
            return SimpleNamespace(success=False, order_id="", error="not matched")

    config = BTCAutoConfig.from_mapping(
        {
            "entry": {
                "execution_mode": "market_like_fok",
                "market_like_fok_retry_attempts": 2,
                "market_like_fok_retry_delay_ms": 0,
            }
        }
    )
    executor = BTCExecutor(
        config=config,
        clob_client=_AlwaysFailCLOB(),  # type: ignore[arg-type]
        order_builder=_FakeOrderBuilder(),  # type: ignore[arg-type]
        trades_table=_FakeTradesTable(),
    )
    with pytest.raises(RuntimeError, match="not matched"):
        asyncio.run(
            executor._submit_order(
                market_id="m1",
                outcome="YES",
                size_shares=1.0,
                price=0.5,
                token_id="t1",
            )
        )


def test_get_position_result_returns_none_when_market_not_resolved(monkeypatch: pytest.MonkeyPatch) -> None:
    executor = BTCExecutor(config=BTCAutoConfig(), trades_table=_FakeTradesTable())
    position = Position(
        market_id="m1",
        outcome="YES",
        amount_usdc=10.0,
        entry_price=0.5,
        closes_at=datetime.now(timezone.utc),
        order_id="o1",
        status="PENDING",
    )

    async def _snapshot(_market_id: str):  # noqa: ANN202
        return {"winner": ""}

    monkeypatch.setattr(executor, "_fetch_market_snapshot", _snapshot)
    assert asyncio.run(executor.get_position_result(position)) is None


def test_get_position_result_computes_profit_and_loss(monkeypatch: pytest.MonkeyPatch) -> None:
    executor = BTCExecutor(config=BTCAutoConfig(), trades_table=_FakeTradesTable())
    settled: list[tuple[float, str]] = []

    def _persist_settlement(*, position, pnl_usdc, winner):  # noqa: ANN001, ANN202
        _ = position
        settled.append((float(pnl_usdc), str(winner)))

    monkeypatch.setattr(executor, "_persist_settlement", _persist_settlement)

    async def _snapshot_yes(_market_id: str):  # noqa: ANN202
        return {"winner": "yes"}

    async def _snapshot_no(_market_id: str):  # noqa: ANN202
        return {"winner": "no"}

    win_position = Position(
        market_id="m1",
        outcome="YES",
        amount_usdc=10.0,
        entry_price=0.5,
        closes_at=datetime.now(timezone.utc),
        order_id="o1",
        status="PENDING",
    )
    lose_position = Position(
        market_id="m1",
        outcome="YES",
        amount_usdc=10.0,
        entry_price=0.5,
        closes_at=datetime.now(timezone.utc),
        order_id="o2",
        status="PENDING",
    )

    monkeypatch.setattr(executor, "_fetch_market_snapshot", _snapshot_yes)
    assert asyncio.run(executor.get_position_result(win_position)) == pytest.approx(10.0)
    monkeypatch.setattr(executor, "_fetch_market_snapshot", _snapshot_no)
    assert asyncio.run(executor.get_position_result(lose_position)) == pytest.approx(-10.0)
    assert settled[0][1] == "YES"
    assert settled[1][1] == "NO"


@pytest.mark.parametrize(
    "snapshot,expected",
    [
        ({"winner": "up"}, "YES"),
        ({"winner": "down"}, "NO"),
        ({"outcomes": '["Up","Down"]', "outcomePrices": "[0.99,0.01]"}, "YES"),
        ({"outcomes": '["Yes","No"]', "outcomePrices": "[0.01,0.99]"}, "NO"),
    ],
)
def test_resolve_winner_supports_multiple_snapshot_shapes(snapshot: dict[str, object], expected: str) -> None:
    executor = BTCExecutor(config=BTCAutoConfig(), trades_table=_FakeTradesTable())
    assert executor._resolve_winner(snapshot) == expected


def test_fetch_best_ask_parses_orderbook_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Response:
        status_code = 200

        @staticmethod
        def json() -> list[dict[str, object]]:
            return [
                {"asset_id": "other", "asks": [{"price": "0.80"}]},
                {"asset_id": "yes-token", "asks": [{"price": "0.61"}, {"price": 0.62}]},
            ]

    class _AsyncClient:
        def __init__(self, *args, **kwargs) -> None:  # noqa: ANN003
            _ = (args, kwargs)

        async def __aenter__(self):  # noqa: ANN204
            return self

        async def __aexit__(self, exc_type, exc, tb) -> None:  # noqa: ANN001
            _ = (exc_type, exc, tb)

        async def post(self, url: str, json: object):  # noqa: ANN401
            _ = (url, json)
            return _Response()

    monkeypatch.setattr("src.btc_auto.executor.httpx.AsyncClient", _AsyncClient)
    clob = _FakeCLOBClient()
    clob.host = "https://clob.example"
    executor = BTCExecutor(config=BTCAutoConfig(), clob_client=clob, trades_table=_FakeTradesTable())
    best_ask = asyncio.run(executor._fetch_best_ask(token_id="yes-token"))
    assert best_ask == pytest.approx(0.61)


def test_parse_json_list_and_extract_min_size_helpers() -> None:
    executor = BTCExecutor(config=BTCAutoConfig(), trades_table=_FakeTradesTable())
    assert executor._parse_json_list(None) == []
    assert executor._parse_json_list("") == []
    assert executor._parse_json_list("not-json") == []
    assert executor._parse_json_list("[1, 2]") == [1, 2]
    assert executor._extract_min_size_from_error(RuntimeError("no match")) is None
    assert executor._extract_min_size_from_error(RuntimeError("Size (1.2) lower than the minimum: 5")) == 5.0


def test_persist_trade_and_settlement_disable_storage_after_errors() -> None:
    class _BrokenTable:
        def put_item(self, **_kwargs):
            raise RuntimeError("ResourceNotFoundException")

        def update_item(self, **_kwargs):
            raise RuntimeError("ResourceNotFoundException")

    executor = BTCExecutor(config=BTCAutoConfig(), trades_table=_BrokenTable())
    position = Position(
        market_id="m1",
        outcome="YES",
        amount_usdc=5.0,
        entry_price=0.5,
        closes_at=datetime.now(timezone.utc),
        order_id="o1",
        status="PENDING",
    )
    signal = SignalResult(direction="UP", score=70, breakdown={}, timestamp=datetime.now(timezone.utc))

    executor._persist_trade(position=position, signal=signal, status="PENDING", session_id="s1")
    assert executor._trades_storage_available is False  # noqa: SLF001
    executor._persist_settlement(position=position, pnl_usdc=2.0, winner="YES")
    assert executor._trades_storage_available is False  # noqa: SLF001


def test_cancel_all_is_noop_without_clob_client() -> None:
    executor = BTCExecutor(config=BTCAutoConfig(), trades_table=_FakeTradesTable())
    asyncio.run(executor.cancel_all())


def test_place_arb_order_places_two_legs() -> None:
    config = BTCAutoConfig.from_mapping({"sizing": {"fixed_amount_usdc": 10.0, "max_single_bet_usdc": 50.0}})
    fake_clob = _FakeCLOBClient()
    executor = BTCExecutor(
        config=config,
        clob_client=fake_clob,
        order_builder=_FakeOrderBuilder(),  # type: ignore[arg-type]
        trades_table=_FakeTradesTable(),
    )
    market = _make_market()
    opportunity = ArbOpportunity(
        market=market,
        yes_price=market.yes_price,
        no_price=market.no_price,
        combined_price=1.0,
        fee_rate=0.02,
        expected_profit_usdc=0.0,
    )

    yes_pos, no_pos = asyncio.run(executor.place_arb_order(opportunity, SimpleNamespace(capital_current=100.0)))

    assert yes_pos is not None
    assert no_pos is not None
    assert {call["side"] for call in fake_clob.calls} == {"YES", "NO"}


def test_place_arb_order_caps_each_leg_at_max_bet() -> None:
    config = BTCAutoConfig.from_mapping({"sizing": {"fixed_amount_usdc": 100.0, "max_single_bet_usdc": 20.0}})
    executor = BTCExecutor(config=config, trades_table=_FakeTradesTable())

    amount = executor._compute_arb_leg_amount(SimpleNamespace(capital_current=1_000.0))

    assert amount == 20.0


def test_place_arb_order_caps_each_leg_at_half_capital() -> None:
    config = BTCAutoConfig.from_mapping({"sizing": {"fixed_amount_usdc": 100.0, "max_single_bet_usdc": 100.0}})
    executor = BTCExecutor(config=config, trades_table=_FakeTradesTable())

    amount = executor._compute_arb_leg_amount(SimpleNamespace(capital_current=30.0))

    assert amount == 15.0


def test_place_arb_order_partial_fill_returns_available_positions(monkeypatch: pytest.MonkeyPatch) -> None:
    executor = BTCExecutor(config=BTCAutoConfig(), trades_table=_FakeTradesTable())
    market = _make_market()
    opportunity = ArbOpportunity(market, 0.58, 0.42, 1.0, 0.02, 0.0)
    no_position = Position(
        market_id=market.market_id,
        outcome="NO",
        amount_usdc=1.0,
        entry_price=0.42,
        closes_at=market.closes_at,
        order_id="no-1",
        status="PENDING",
    )

    async def _single_leg(**kwargs):  # noqa: ANN003
        if kwargs["outcome"] == "YES":
            raise RuntimeError("yes failed")
        return no_position

    monkeypatch.setattr(executor, "_place_single_leg", _single_leg)

    yes_pos, no_pos = asyncio.run(executor.place_arb_order(opportunity, SimpleNamespace(capital_current=100.0)))

    assert yes_pos is None
    assert no_pos is no_position


def test_write_dca_state_increments_entries() -> None:
    dca_table = _FakeDcaTable()
    executor = BTCExecutor(config=BTCAutoConfig(), trades_table=_FakeTradesTable(), dca_table=dca_table)
    closes_at = datetime.now(timezone.utc) + timedelta(minutes=5)

    asyncio.run(executor._write_dca_state("m1", "YES", 0.30, 2.0, closes_at))
    asyncio.run(executor._write_dca_state("m1", "YES", 0.20, 3.0, closes_at))

    state = asyncio.run(executor._read_dca_state("m1", "YES"))
    assert state is not None
    assert int(state["entries"]) == 2


def test_write_dca_state_updates_avg_cost() -> None:
    dca_table = _FakeDcaTable()
    executor = BTCExecutor(config=BTCAutoConfig(), trades_table=_FakeTradesTable(), dca_table=dca_table)
    closes_at = datetime.now(timezone.utc) + timedelta(minutes=5)

    asyncio.run(executor._write_dca_state("m1", "YES", 0.30, 2.0, closes_at))
    asyncio.run(executor._write_dca_state("m1", "YES", 0.20, 3.0, closes_at))

    state = asyncio.run(executor._read_dca_state("m1", "YES"))
    assert state is not None
    avg_cost = float(state["total_cost"]) / float(state["total_size"])
    assert avg_cost == pytest.approx(0.24)


def test_write_dca_state_sets_ttl_from_closes_at() -> None:
    dca_table = _FakeDcaTable()
    executor = BTCExecutor(config=BTCAutoConfig(), trades_table=_FakeTradesTable(), dca_table=dca_table)
    closes_at = datetime.now(timezone.utc) + timedelta(minutes=5)

    asyncio.run(executor._write_dca_state("m1", "YES", 0.30, 2.0, closes_at))

    state = asyncio.run(executor._read_dca_state("m1", "YES"))
    assert state is not None
    assert int(state["ttl"]) == int(closes_at.timestamp())


def test_read_dca_state_returns_none_on_missing() -> None:
    executor = BTCExecutor(config=BTCAutoConfig(), trades_table=_FakeTradesTable(), dca_table=_FakeDcaTable())

    assert asyncio.run(executor._read_dca_state("missing", "YES")) is None


def test_place_dca_order_writes_state() -> None:
    config = BTCAutoConfig.from_mapping({"sizing": {"mode": "fixed", "fixed_amount_usdc": 2.0}})
    dca_table = _FakeDcaTable()
    fake_clob = _FakeCLOBClient()
    executor = BTCExecutor(
        config=config,
        clob_client=fake_clob,
        order_builder=_FakeOrderBuilder(),  # type: ignore[arg-type]
        trades_table=_FakeTradesTable(),
        dca_table=dca_table,
    )
    market = _make_market()
    market.yes_price = 0.30
    opportunity = DCAOpportunity(
        market=market,
        side="YES",
        current_price=0.30,
        existing_entries=0,
        current_avg_cost=0.0,
        fee_rate=0.02,
    )

    position = asyncio.run(executor.place_dca_order(opportunity, SimpleNamespace(capital_current=100.0)))

    assert position is not None
    state = asyncio.run(executor._read_dca_state(market.market_id, "YES"))
    assert state is not None
    assert int(state["entries"]) == 1


def test_place_strategy_order_uses_decision_contract_for_neutral_decision() -> None:
    config = BTCAutoConfig.from_mapping(
        {"sizing": {"fixed_amount_usdc": 2.0, "max_single_bet_usdc": 50.0}}
    )
    fake_clob = _FakeCLOBClient()
    executor = BTCExecutor(
        config=config,
        clob_client=fake_clob,
        order_builder=_FakeOrderBuilder(),  # type: ignore[arg-type]
        trades_table=_FakeTradesTable(),
    )
    market = _make_market()
    decision = StrategyDecision(
        strategy="pair_accumulator",
        direction="NEUTRAL",
        outcome="NO",
        token_id="strategy-no-token",
        price=0.33,
        amount_usdc=7.0,
        score=80,
        confidence=0.2,
        priority=2,
        reason="contract test",
        metadata={"source": "unit"},
    )
    opportunity = StrategyOpportunity(market=market, decision=decision, fee_rate=0.02)

    position = asyncio.run(executor.place_strategy_order(opportunity, SimpleNamespace(capital_current=100.0)))

    assert position is not None
    assert position.outcome == "NO"
    assert position.entry_price == 0.33
    assert position.amount_usdc == pytest.approx(7.0)
    assert fake_clob.calls[0]["token_id"] == "strategy-no-token"
    assert fake_clob.calls[0]["side"] == "NO"
    assert fake_clob.calls[0]["price"] == 0.33
    assert fake_clob.calls[0]["size"] == pytest.approx(7.0 / 0.33)


def test_place_opportunity_dispatches_strategy_path() -> None:
    config = BTCAutoConfig.from_mapping(
        {"sizing": {"fixed_amount_usdc": 2.0, "max_single_bet_usdc": 50.0}}
    )
    fake_clob = _FakeCLOBClient()
    executor = BTCExecutor(
        config=config,
        clob_client=fake_clob,
        order_builder=_FakeOrderBuilder(),  # type: ignore[arg-type]
        trades_table=_FakeTradesTable(),
    )
    market = _make_market()
    decision = StrategyDecision(
        strategy="pair_accumulator",
        direction="NEUTRAL",
        outcome="YES",
        token_id="strategy-yes-token",
        price=0.42,
        amount_usdc=6.0,
        score=80,
        confidence=0.2,
        priority=2,
        reason="dispatch test",
    )
    opportunity = StrategyOpportunity(market=market, decision=decision, fee_rate=0.02)

    result = asyncio.run(executor.place_opportunity(opportunity, SimpleNamespace(capital_current=100.0)))

    assert isinstance(result, Position)
    assert result.outcome == "YES"
    assert fake_clob.calls[0]["token_id"] == "strategy-yes-token"


def test_submit_order_resilience_validator_blocks_live_order_before_submit() -> None:
    class _RecordingOrderBuilder(_FakeOrderBuilder):
        def __init__(self) -> None:
            self.calls = 0

        def build_limit_order(self, request):  # noqa: ANN001
            self.calls += 1
            return super().build_limit_order(request)

    config = BTCAutoConfig.from_mapping(
        {"resilience": {"enabled": True, "max_order_usdc": 2.0, "min_order_usdc": 0.0}}
    )
    fake_clob = _FakeCLOBClient()
    builder = _RecordingOrderBuilder()
    executor = BTCExecutor(
        config=config,
        clob_client=fake_clob,
        order_builder=builder,  # type: ignore[arg-type]
        trades_table=_FakeTradesTable(),
    )

    with pytest.raises(OrderValidationError):
        asyncio.run(
            executor._submit_order(
                market_id="m1",
                outcome="YES",
                size_shares=10.0,
                price=0.50,
                token_id="t1",
            )
        )

    assert builder.calls == 0
    assert fake_clob.calls == []


def test_submit_order_resilience_circuit_blocks_after_failure() -> None:
    class _AlwaysFailCLOB:
        def __init__(self) -> None:
            self.calls = 0

        async def post_signed_order(self, *_args, **_kwargs):  # noqa: ANN002
            self.calls += 1
            return SimpleNamespace(success=False, order_id="", error="not matched")

    config = BTCAutoConfig.from_mapping(
        {
            "entry": {"execution_mode": "limit_gtc"},
            "resilience": {
                "enabled": True,
                "circuit_failure_threshold": 1,
                "circuit_success_threshold": 1,
                "circuit_timeout_sec": 30.0,
                "min_order_usdc": 0.0,
            }
        }
    )
    fake_clob = _AlwaysFailCLOB()
    executor = BTCExecutor(
        config=config,
        clob_client=fake_clob,  # type: ignore[arg-type]
        order_builder=_FakeOrderBuilder(),  # type: ignore[arg-type]
        trades_table=_FakeTradesTable(),
    )

    with pytest.raises(RuntimeError, match="not matched"):
        asyncio.run(
            executor._submit_order(
                market_id="m1",
                outcome="YES",
                size_shares=2.0,
                price=0.50,
                token_id="t1",
            )
        )

    with pytest.raises(RuntimeError, match="OPEN"):
        asyncio.run(
            executor._submit_order(
                market_id="m1",
                outcome="YES",
                size_shares=2.0,
                price=0.50,
                token_id="t1",
            )
        )

    assert fake_clob.calls == 1
