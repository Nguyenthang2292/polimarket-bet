from __future__ import annotations

import logging
import re
from decimal import Decimal
from typing import Any

from src.btc_auto import BTCAutoConfig
from src.btc_auto.resilience import CircuitBreaker, OrderValidator
from src.db.engine import get_table
from .market_data import MarketDataMixin
from .order_flow import OrderFlowMixin
from .persistence import PersistenceMixin
from .types import _CLOBClientLike, _OrderBuilderLike

_LOGGER = logging.getLogger(__name__)


class BTCExecutor(OrderFlowMixin, PersistenceMixin, MarketDataMixin):
    _DEFAULT_MIN_SHARES = 0.0
    _MIN_SIZE_ERROR_RE = re.compile(
            r"Size\s*\([^\)]*\)\s*lower than the minimum:\s*([0-9]+(?:\.[0-9]+)?)",
            re.IGNORECASE,
        )
    _MARKETABLE_BUY_MIN_NOTIONAL_USDC = Decimal("1.00")
    _CLOB_SIZE_STEP = Decimal("0.0001")
    _CLOB_NOTIONAL_STEP = Decimal("0.01")
    _INVALID_AMOUNT_MARKERS = (
            "invalid amounts",
            "maker amount supports a max accuracy",
            "taker amount a max accuracy",
            "invalid amount for a marketable buy order",
        )
    _NO_MATCH_MARKERS = (
            "no immediate match",
            "did not match",
            "fok did not match",
            "unmatched",
            "not matched",
        )

    def __init__(
            self,
            *,
            config: BTCAutoConfig,
            clob_client: _CLOBClientLike | None = None,
            order_builder: _OrderBuilderLike | None = None,
            table_prefix: str | None = None,
            trades_table: Any | None = None,
            dca_table: Any | None = None,
            gamma_base_url: str = "https://gamma-api.polymarket.com",
            timeout: float = 10.0,
        ) -> None:
            self._config = config
            self._clob_client = clob_client
            self._order_builder = order_builder
            self._trades_table = trades_table or get_table("btc_auto_trades", prefix=table_prefix)
            self._dca_table = dca_table
            self._table_prefix = table_prefix
            self._trades_storage_available = True
            self._dca_storage_available = True
            self._gamma_base = gamma_base_url.rstrip("/")
            self._timeout = timeout
            self._fallback_order_idx = 0
            self._last_skip_info: dict[str, Any] = {}
            self._tick_size_cache: dict[str, str] = {}
            self._clob_market_info_cache: dict[str, dict[str, Any]] = {}
            self._is_order_in_flight = False
            self._configure_resilience(config)

    def _configure_resilience(self, config: BTCAutoConfig) -> None:
            self._order_validator = OrderValidator(
                max_order_usdc=config.resilience.max_order_usdc,
                min_order_usdc=config.resilience.min_order_usdc,
                max_slippage_pct=config.resilience.max_slippage_pct,
                max_position_usdc=config.resilience.max_position_usdc,
                enabled=config.resilience.enabled,
            )
            self._order_circuit = CircuitBreaker(
                name="btc_executor",
                failure_threshold=config.resilience.circuit_failure_threshold,
                success_threshold=config.resilience.circuit_success_threshold,
                timeout_sec=config.resilience.circuit_timeout_sec,
            )

    def update_config(self, config: BTCAutoConfig) -> None:
            self._config = config
            self._configure_resilience(config)

    def get_last_skip_info(self) -> dict[str, Any]:
            return dict(self._last_skip_info)

    def _set_skip_info(self, code: str, message: str, **extra: Any) -> None:
            payload: dict[str, Any] = {
                "code": str(code),
                "message": str(message),
            }
            for key, value in extra.items():
                payload[str(key)] = value
            self._last_skip_info = payload
