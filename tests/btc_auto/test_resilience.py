from __future__ import annotations

from datetime import datetime, timezone

from src.btc_auto.resilience import (
    CircuitBreaker,
    CircuitState,
    OrderValidationError,
    OrderValidator,
    retry_async,
)


class TestOrderValidator:
    def test_valid_order(self) -> None:
        v = OrderValidator(enabled=True)
        v.validate(price=0.50, qty=10.0)

    def test_price_out_of_range(self) -> None:
        v = OrderValidator(enabled=True)
        try:
            v.validate(price=1.50, qty=10.0)
            assert False, "should raise"
        except OrderValidationError as e:
            assert any("price out of range" in err for err in e.errors)

    def test_order_too_small(self) -> None:
        v = OrderValidator(enabled=True, min_order_usdc=5.0)
        try:
            v.validate(price=0.10, qty=10.0)
            assert False, "should raise"
        except OrderValidationError as e:
            assert any("order too small" in err for err in e.errors)

    def test_order_too_large(self) -> None:
        v = OrderValidator(enabled=True, max_order_usdc=10.0)
        try:
            v.validate(price=0.50, qty=100.0)
            assert False, "should raise"
        except OrderValidationError as e:
            assert any("order too large" in err for err in e.errors)

    def test_insufficient_balance(self) -> None:
        v = OrderValidator(enabled=True)
        try:
            v.validate(price=0.50, qty=10.0, balance=1.0)
            assert False, "should raise"
        except OrderValidationError as e:
            assert any("insufficient balance" in err for err in e.errors)

    def test_position_limit(self) -> None:
        v = OrderValidator(enabled=True, max_position_usdc=20.0)
        try:
            v.validate(price=0.50, qty=50.0, current_position_usdc=10.0)
            assert False, "should raise"
        except OrderValidationError as e:
            assert any("position limit" in err for err in e.errors)

    def test_slippage(self) -> None:
        v = OrderValidator(enabled=True, max_slippage_pct=2.0)
        try:
            v.validate(price=0.55, qty=10.0, expected_price=0.50)
            assert False, "should raise"
        except OrderValidationError as e:
            assert any("slippage" in err for err in e.errors)

    def test_disabled_bypasses_all_checks(self) -> None:
        v = OrderValidator(enabled=False)
        v.validate(price=1.50, qty=10.0)


class TestCircuitBreaker:
    def test_initial_state(self) -> None:
        cb = CircuitBreaker("test")
        assert cb.state == CircuitState.CLOSED
