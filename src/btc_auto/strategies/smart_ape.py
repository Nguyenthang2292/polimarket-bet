from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from src.btc_auto.market_finder import Market
from src.btc_auto.strategies.models import StrategyDecision

_LOGGER = logging.getLogger(__name__)

_BTC_15M_PATTERNS = [
    re.compile(r"bitcoin.{0,30}(up|down).{0,30}15.?min", re.IGNORECASE),
    re.compile(r"btc.{0,30}(up|down).{0,30}15.?min", re.IGNORECASE),
    re.compile(r"15.?min.{0,30}bitcoin.{0,30}(up|down)", re.IGNORECASE),
]


def is_target_market(question: str) -> bool:
    q = question.lower()
    if "bitcoin" in q or "btc" in q:
        if "up" in q and "down" in q:
            if "15" in q or "fifteen" in q:
                return True
    for pat in _BTC_15M_PATTERNS:
        if pat.search(question):
            return True
    return False


@dataclass(slots=True)
class SmartApeConfig:
    enabled: bool = False
    mode: Literal["shadow", "confirm", "active"] = "shadow"
    window_minutes: int = 2
    min_payout_ratio: float = 1.50
    max_position_usdc: float = 200.0
    asymmetry_cap: float = 1.50
    require_primary_confirmation: bool = True


@dataclass(slots=True)
class SmartApePosition:
    market_id: str
    qty_yes: float = 0.0
    qty_no: float = 0.0


class SmartApeStrategy:
    ROUND_DURATION_MINUTES = 15

    def __init__(self, config: Any | None = None) -> None:
        self._config = config or SmartApeConfig()
        self._positions: dict[str, SmartApePosition] = {}

    @staticmethod
    def _market_id(value: Market | str) -> str:
        if isinstance(value, str):
            return value
        return str(value.market_id)

    def get_position(self, market: Market | str) -> SmartApePosition | None:
        return self._positions.get(self._market_id(market))

    def set_position(self, position: SmartApePosition) -> None:
        self._positions[str(position.market_id)] = position

    def record_fill(
        self,
        market: Market,
        *,
        outcome: Literal["YES", "NO"],
        size_shares: float,
    ) -> SmartApePosition:
        market_id = str(market.market_id)
        position = self._positions.get(market_id)
        if position is None:
            position = SmartApePosition(market_id=market_id)
            self._positions[market_id] = position

        qty = max(0.0, float(size_shares))
        if outcome == "YES":
            position.qty_yes += qty
        else:
            position.qty_no += qty
        return position

    @classmethod
    def infer_round_start(cls, market: Market) -> datetime | None:
        if not is_target_market(market.question):
            return None
        closes_at = getattr(market, "closes_at", None)
        if not isinstance(closes_at, datetime):
            return None
        if closes_at.tzinfo is None:
            closes_at = closes_at.replace(tzinfo=timezone.utc)
        return closes_at - timedelta(minutes=cls.ROUND_DURATION_MINUTES)

    def evaluate(
        self,
        market: Market,
        yes_ask: float,
        no_ask: float,
        round_start: datetime | None = None,
        existing: SmartApePosition | None = None,
        now: datetime | None = None,
    ) -> StrategyDecision | None:
        if not is_target_market(market.question):
            return None

        current_time = now or datetime.now(timezone.utc)
        if current_time.tzinfo is None:
            current_time = current_time.replace(tzinfo=timezone.utc)

        resolved_round_start = round_start or self.infer_round_start(market)
        if resolved_round_start is not None:
            if resolved_round_start.tzinfo is None:
                resolved_round_start = resolved_round_start.replace(tzinfo=timezone.utc)
            elapsed_min = (current_time - resolved_round_start).total_seconds() / 60.0
            if elapsed_min > self._config.window_minutes:
                return None

        total_price = yes_ask + no_ask
        payout_ratio = 1.0 / total_price if total_price > 0 else 0.0
        if payout_ratio < self._config.min_payout_ratio:
            return None

        existing_position = existing if existing is not None else self.get_position(market)
        qty_yes = existing_position.qty_yes if existing_position else 0.0
        qty_no = existing_position.qty_no if existing_position else 0.0

        if yes_ask < no_ask:
            # Keep upstream behavior: allow the first entry for a side when opposite qty is zero.
            if qty_no > 0 and qty_yes >= qty_no * self._config.asymmetry_cap:
                return None
            side: Literal["YES", "NO"] = "YES"
            price = yes_ask
        else:
            # Keep upstream behavior: allow the first entry for a side when opposite qty is zero.
            if qty_yes > 0 and qty_no >= qty_yes * self._config.asymmetry_cap:
                return None
            side = "NO"
            price = no_ask

        return StrategyDecision(
            strategy="smart_ape",
            direction="UP" if side == "YES" else "DOWN",
            outcome=side,
            token_id=market.yes_token if side == "YES" else market.no_token,
            price=price,
            amount_usdc=self._config.max_position_usdc,
            score=70,
            confidence=max(0.0, payout_ratio - 1.0),
            priority=4,
            reason=f"smart_ape payout={payout_ratio:.3f} side={side}",
            metadata={
                "payout_ratio": payout_ratio,
                "yes_ask": yes_ask,
                "no_ask": no_ask,
                "asymmetry_cap": self._config.asymmetry_cap,
                "window_minutes": self._config.window_minutes,
                "round_start": resolved_round_start.isoformat() if resolved_round_start else None,
            },
        )
