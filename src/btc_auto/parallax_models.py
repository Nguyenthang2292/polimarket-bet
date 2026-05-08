from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal


@dataclass(slots=True)
class BTCWindow:
    slug: str
    window_open_ts: int
    window_close_ts: int
    opens_at: datetime
    closes_at: datetime


@dataclass(slots=True)
class WalletTradeEvent:
    target_wallet: str
    token_id: str
    condition_id: str
    side: Literal["BUY", "SELL"]
    outcome: Literal["YES", "NO"]
    price: float
    size_shares: float
    amount_usdc: float
    timestamp: datetime
    age_ms: float
    tx_hash: str
    slug: str | None = None
    question: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class DualSideLadderState:
    market_id: str
    condition_id: str
    yes_token: str
    no_token: str
    phase: Literal["INIT", "LIVE", "CLOSING", "CANCELLED", "RESOLVING", "DONE", "HALTED"]
    total_spent_usdc: float = 0.0
    qty_yes: float = 0.0
    qty_no: float = 0.0
    open_order_ids: set[str] = field(default_factory=set)
    merged_usdc: float = 0.0
    redeemed_usdc: float = 0.0
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass(slots=True)
class ParallaxPnLEvent:
    market_id: str
    condition_id: str
    strategy: Literal["parallax_arb", "parallax_ladder", "copy_trade", "settlement"]
    event_type: Literal["buy", "sell", "merge", "redeem", "fee", "mark"]
    amount_usdc: float
    realized_pnl_usdc: float
    timestamp: datetime
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ParallaxRollingPnL:
    window_seconds: int = 3600
    realized_loss_usdc: float = 0.0
    realized_profit_usdc: float = 0.0
    events: deque[ParallaxPnLEvent] = field(default_factory=deque)

    def record_event(self, event: ParallaxPnLEvent) -> None:
        self.events.append(event)
        self._purge(datetime.now(timezone.utc))

    def _purge(self, now: datetime) -> None:
        cutoff = now.timestamp() - float(self.window_seconds)
        self.events = deque(event for event in self.events if self._event_ts(event) >= cutoff)
        self._recompute_totals()

    @staticmethod
    def _event_ts(event: ParallaxPnLEvent) -> float:
        timestamp = event.timestamp
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        return timestamp.timestamp()

    def _recompute_totals(self) -> None:
        realized_loss = 0.0
        realized_profit = 0.0
        for event in self.events:
            pnl = float(event.realized_pnl_usdc)
            if pnl >= 0.0:
                realized_profit += pnl
            else:
                realized_loss += abs(pnl)
        self.realized_loss_usdc = realized_loss
        self.realized_profit_usdc = realized_profit

    def realized_pnl_usdc(self) -> float:
        self._purge(datetime.now(timezone.utc))
        return self.realized_profit_usdc - self.realized_loss_usdc
