from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Literal

_LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class LeadLagConfig:
    enabled: bool = False
    ccxt_exchange: str = "binance"
    symbol: str = "BTC/USDT"
    lookback_seconds: float = 30.0
    min_correlation: float = 0.30


@dataclass(slots=True)
class LeadLagSignal:
    btc_price: float
    btc_delta_pct: float
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    direction: Literal["LEADING_UP", "LEADING_DOWN", "NEUTRAL"] = "NEUTRAL"
    confidence: float = 0.0


class BinanceLeadLagSource:
    def __init__(self, config: LeadLagConfig | None = None) -> None:
        self._config = config or LeadLagConfig()
        self._price_buffer: list[tuple[datetime, float]] = []
        self._last_signal: LeadLagSignal | None = None

    @property
    def enabled(self) -> bool:
        return self._config.enabled

    async def fetch_btc_price(self, price: float | None = None) -> LeadLagSignal | None:
        if not self._config.enabled:
            return None
        now = datetime.now(timezone.utc)
        effective_price = price
        if effective_price is None:
            try:
                import ccxt  # type: ignore[import-untyped]
                exchange = getattr(ccxt, self._config.ccxt_exchange)()
                ticker = exchange.fetch_ticker(self._config.symbol)
                effective_price = float(ticker.get("last", 0))
            except Exception as exc:
                _LOGGER.warning("[LEAD_LAG] CCXT fetch failed: %s", exc)
                return None

        if effective_price is None or effective_price <= 0:
            return None

        self._price_buffer.append((now, effective_price))
        cutoff = now.timestamp() - self._config.lookback_seconds
        self._price_buffer = [(t, p) for t, p in self._price_buffer if t.timestamp() >= cutoff]

        if len(self._price_buffer) < 2:
            return None

        first_price = self._price_buffer[0][1]
        if first_price <= 0:
            return None

        delta_pct = (effective_price - first_price) / first_price * 100

        if abs(delta_pct) < self._config.min_correlation:
            direction: Literal["LEADING_UP", "LEADING_DOWN", "NEUTRAL"] = "NEUTRAL"
        elif delta_pct > 0:
            direction = "LEADING_UP"
        else:
            direction = "LEADING_DOWN"

        self._last_signal = LeadLagSignal(
            btc_price=effective_price,
            btc_delta_pct=delta_pct,
            direction=direction,
            confidence=min(1.0, abs(delta_pct) / 3.0),
        )
        return self._last_signal

    def get_last_signal(self) -> LeadLagSignal | None:
        return self._last_signal
