from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_DOWN
from types import SimpleNamespace

from src.btc_auto import BTCAutoConfig, SignalResult
from src.btc_auto.executor import BTCExecutor
from src.btc_auto.market_finder import Market


class _FakeTradesTable:
    def put_item(self, **_kwargs):
        return {}

    def update_item(self, **_kwargs):
        return {}


class _FakeCLOBClient:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []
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
        return SimpleNamespace(success=True, order_id="order-1", error=None)

    async def cancel_all(self):
        return SimpleNamespace(success=True)


class _FakeCLOBClientMinSizeRejectOnce:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []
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
        self.calls: list[dict[str, object]] = []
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
        self.calls: list[dict[str, object]] = []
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
    assert abs(submitted_size - (1.0 / 0.58)) < 1e-6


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
    assert abs(first_size - (1.0 / 0.58)) < 1e-6
    assert second_size == 5.0
    assert abs(position.amount_usdc - (5.0 * 0.58)) < 1e-6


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


def test_market_like_mode_uses_fok_and_short_retry() -> None:
    config = BTCAutoConfig.from_mapping(
        {
            "entry": {
                "execution_mode": "market_like_fok",
                "market_like_fok_retry_attempts": 3,
                "market_like_fok_retry_delay_ms": 0,
            },
            "sizing": {"mode": "fixed", "fixed_amount_usdc": 1.0},
        }
    )
    fake_clob = _FakeCLOBClientFailTwiceThenSuccess()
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
    assert len(fake_clob.calls) == 3
    assert all(str(call.get("__order_type")) == "FOK" for call in fake_clob.calls)


def test_market_like_mode_prices_from_best_ask_plus_buffer() -> None:
    config = BTCAutoConfig.from_mapping(
        {
            "entry": {
                "execution_mode": "market_like_fok",
                "market_like_best_ask_buffer_ticks": 1,
                "market_like_fok_retry_attempts": 1,
                "market_like_fok_retry_delay_ms": 0,
            },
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

    market = _make_market()  # fallback yes price = 0.58, best ask + 1 tick => 0.62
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
    assert submitted_price == 0.62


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
    assert str(skip_info.get("message") or "").strip() == "budget không đủ min shares"


def test_skip_info_for_market_like_no_match_after_retries() -> None:
    config = BTCAutoConfig.from_mapping(
        {
            "entry": {
                "execution_mode": "market_like_fok",
                "market_like_fok_retry_attempts": 2,
                "market_like_fok_retry_delay_ms": 0,
            },
            "sizing": {"mode": "fixed", "fixed_amount_usdc": 1.0},
        }
    )
    fake_clob = _FakeCLOBClientFailTwiceThenSuccess()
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
    skip_info = executor.get_last_skip_info()
    assert skip_info.get("code") == "MARKET_LIKE_NO_MATCH"
