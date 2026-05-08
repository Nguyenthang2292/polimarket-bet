from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal

from src.btc_auto.market_finder import Market
from src.btc_auto.parallax_models import WalletTradeEvent
from src.btc_auto.strategies.models import StrategyDecision


@dataclass(slots=True)
class CopyTradeBudgetState:
    spent_total_usdc: float = 0.0
    spent_by_market: dict[str, float] = field(default_factory=dict)
    spent_by_hour: dict[int, float] = field(default_factory=dict)
    pending_events: dict[str, deque[WalletTradeEvent]] = field(default_factory=dict)


class CopyTradeStrategy:
    def __init__(self, config: Any | None = None) -> None:
        self._config = config
        self._state = CopyTradeBudgetState()

    def ingest(self, event: WalletTradeEvent) -> None:
        key = self._primary_event_key(event)
        queue = self._state.pending_events.setdefault(key, deque())
        queue.append(event)

    def evaluate(
        self,
        market: Market,
        *,
        yes_ask: float | None = None,
        no_ask: float | None = None,
        now: datetime | None = None,
    ) -> StrategyDecision | None:
        event = self._pop_event(market)
        if event is None:
            return None

        current = now or datetime.now(timezone.utc)
        if current.tzinfo is None:
            current = current.replace(tzinfo=timezone.utc)
        age_ms = max(0.0, (current - event.timestamp.astimezone(timezone.utc)).total_seconds() * 1000.0)
        stale_ms = float(getattr(self._config, "stale_ms", 8_000))
        if age_ms > stale_ms:
            return None

        min_price = float(getattr(self._config, "min_price", 0.02))
        max_price = float(getattr(self._config, "max_price", 0.97))
        max_slippage = float(getattr(self._config, "max_slippage", 0.03))
        allowed_price = event.price * (1.0 + max_slippage)
        if yes_ask is not None and no_ask is not None:
            best_price = yes_ask if event.outcome == "YES" else no_ask
            allowed_price = min(allowed_price, best_price * (1.0 + max_slippage))
        decision_price = min(max_price, allowed_price)
        if decision_price < min_price:
            return None

        amount = self._compute_amount(event, market, current)
        if amount <= 0.0:
            return None

        direction: Literal["UP", "DOWN"] = "UP" if event.outcome == "YES" else "DOWN"
        return StrategyDecision(
            strategy="copy_trade",
            direction=direction,
            outcome=event.outcome,
            token_id=event.token_id or (market.yes_token if event.outcome == "YES" else market.no_token),
            price=decision_price,
            amount_usdc=amount,
            score=78,
            confidence=max(0.0, min(1.0, 1.0 - (age_ms / max(stale_ms, 1.0)))),
            priority=3,
            reason=f"parallax_copy target={event.target_wallet} price={event.price:.4f} age_ms={int(age_ms)}",
            metadata={
                "target_wallet": event.target_wallet,
                "source_tx_hash": event.tx_hash,
                "target_price": event.price,
                "target_amount_usdc": event.amount_usdc,
                "max_slippage": max_slippage,
                "size_mode": str(getattr(self._config, "size_mode", "fixed")),
                "stale_ms": stale_ms,
                "budget_commit_on_fill": True,
            },
        )

    def record_fill(
        self,
        market: Market,
        *,
        amount_usdc: float,
        now: datetime | None = None,
    ) -> None:
        committed_amount = max(0.0, float(amount_usdc))
        if committed_amount <= 0.0:
            return
        current = now or datetime.now(timezone.utc)
        if current.tzinfo is None:
            current = current.replace(tzinfo=timezone.utc)
        self._commit_budget(market, current, committed_amount)

    def _compute_amount(self, event: WalletTradeEvent, market: Market, now: datetime) -> float:
        config = self._config
        size_mode = str(getattr(config, "size_mode", "fixed")).strip().lower()
        if size_mode == "mirror":
            base = float(event.amount_usdc)
        elif size_mode == "ratio":
            base = float(event.amount_usdc) * max(0.0, float(getattr(config, "ratio", 0.10)))
        else:
            base = max(0.0, float(getattr(config, "fixed_usdc", 1.0)))

        per_trade_cap = max(0.0, float(getattr(config, "max_usdc_per_trade", 5.0)))
        market_key = self._market_key(market)
        market_cap = max(0.0, float(getattr(config, "max_usdc_per_market", 20.0)) - self._state.spent_by_market.get(market_key, 0.0))
        hour_bucket = int(now.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0).timestamp())
        hour_cap = max(0.0, float(getattr(config, "max_usdc_per_hour", 50.0)) - self._state.spent_by_hour.get(hour_bucket, 0.0))
        total_cap = max(0.0, float(getattr(config, "max_usdc_total", 100.0)) - self._state.spent_total_usdc)
        return max(0.0, min(base, per_trade_cap, market_cap, hour_cap, total_cap))

    def _commit_budget(self, market: Market, now: datetime, amount_usdc: float) -> None:
        market_key = self._market_key(market)
        hour_bucket = int(now.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0).timestamp())
        self._state.spent_total_usdc += amount_usdc
        self._state.spent_by_market[market_key] = self._state.spent_by_market.get(market_key, 0.0) + amount_usdc
        self._state.spent_by_hour[hour_bucket] = self._state.spent_by_hour.get(hour_bucket, 0.0) + amount_usdc

    def _pop_event(self, market: Market) -> WalletTradeEvent | None:
        for key in self._event_keys_for_market(market):
            queue = self._state.pending_events.get(key)
            if queue:
                try:
                    return queue.popleft()
                except IndexError:
                    continue
        return None

    @staticmethod
    def _market_key(market: Market) -> str:
        return str(market.condition_id or market.market_id)

    def _primary_event_key(self, event: WalletTradeEvent) -> str:
        keys = [event.condition_id, event.slug or "", event.token_id or ""]
        for key in keys:
            normalized = str(key or "").strip().lower()
            if normalized:
                return normalized
        return ""

    def _event_keys_for_market(self, market: Market) -> tuple[str, ...]:
        keys = [str(market.condition_id or ""), str(market.market_id or ""), str(market.yes_token or ""), str(market.no_token or "")]
        return tuple(key.strip().lower() for key in keys if key and key.strip())
