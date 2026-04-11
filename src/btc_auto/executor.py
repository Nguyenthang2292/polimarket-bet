from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Literal

import httpx

from src.btc_auto import BTCAutoConfig, SignalResult
from src.execution.clob_client import CLOBClient
from src.execution.order_builder import LimitOrderRequest, OrderBuilderError, SignedOrderBuilder
from src.db.engine import get_table


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _to_decimal(value: Any) -> Any:
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, dict):
        return {str(key): _to_decimal(inner) for key, inner in value.items()}
    if isinstance(value, list):
        return [_to_decimal(item) for item in value]
    return value


@dataclass(slots=True)
class Position:
    market_id: str
    outcome: Literal["YES", "NO"]
    amount_usdc: float
    entry_price: float
    closes_at: datetime
    order_id: str
    status: Literal["PENDING", "MATCHED", "SETTLED", "CANCELLED"]


class BTCExecutor:
    def __init__(
        self,
        *,
        config: BTCAutoConfig,
        clob_client: CLOBClient | None = None,
        order_builder: SignedOrderBuilder | None = None,
        table_prefix: str | None = None,
        trades_table: Any | None = None,
        gamma_base_url: str = "https://gamma-api.polymarket.com",
        timeout: float = 10.0,
    ) -> None:
        self._config = config
        self._clob_client = clob_client
        self._order_builder = order_builder
        self._trades_table = trades_table or get_table("btc_auto_trades", prefix=table_prefix)
        self._trades_storage_available = True
        self._gamma_base = gamma_base_url.rstrip("/")
        self._timeout = timeout
        self._fallback_order_idx = 0

    async def place_order(
        self,
        market: Any,
        signal: SignalResult,
        sizing_mode: str,
        session: Any,
    ) -> Position:
        entry_price = float(market.yes_price if signal.direction == "UP" else market.no_price)
        if entry_price <= 0:
            raise RuntimeError("Invalid entry price for BTC auto order")

        amount = self._compute_order_amount(
            sizing_mode=sizing_mode,
            signal=signal,
            session_capital=float(getattr(session, "capital_current", 0.0)),
            entry_price=entry_price,
        )
        if amount <= 0:
            raise RuntimeError("Computed order amount is not positive")

        outcome: Literal["YES", "NO"] = "YES" if signal.direction == "UP" else "NO"
        token_id = market.yes_token if outcome == "YES" else market.no_token
        order_id = await self._submit_order(
            market_id=str(market.market_id),
            outcome=outcome,
            amount_usdc=amount,
            price=entry_price,
            token_id=token_id,
        )
        # Fix 2: Initial status is PENDING — not MATCHED — until settlement is confirmed.
        position = Position(
            market_id=str(market.market_id),
            outcome=outcome,
            amount_usdc=amount,
            entry_price=entry_price,
            closes_at=market.closes_at,
            order_id=order_id,
            status="PENDING",
        )
        session_id = str(getattr(session, "session_id", "") or "")
        self._persist_trade(position=position, signal=signal, status="PENDING", session_id=session_id)
        return position

    async def cancel_all(self) -> None:
        if self._clob_client is None:
            return
        await self._clob_client.cancel_all()

    async def get_position_result(self, position: Position) -> float | None:
        """Return PnL in USDC if the market has settled, or None if still pending resolution."""
        snapshot = await self._fetch_market_snapshot(position.market_id)
        winner = self._resolve_winner(snapshot)
        if winner is None:
            # Market has not resolved yet — caller should retry later.
            return None

        if winner == position.outcome:
            pnl = position.amount_usdc * ((1.0 - position.entry_price) / max(position.entry_price, 1e-9))
        else:
            pnl = -position.amount_usdc
        self._persist_settlement(position=position, pnl_usdc=pnl, winner=winner)
        return pnl

    def _compute_order_amount(
        self,
        *,
        sizing_mode: str,
        signal: SignalResult,
        session_capital: float,
        entry_price: float,
    ) -> float:
        if sizing_mode == "kelly":
            p = max(0.0, min(1.0, signal.score / 100.0))
            q = 1.0 - p
            b = (1.0 - entry_price) / max(entry_price, 1e-9)
            if b <= 0:
                return float(self._config.sizing.fixed_amount_usdc)
            kelly_full = ((b * p) - q) / b
            kelly_fraction = kelly_full * float(self._config.sizing.kelly_fraction)
            if kelly_fraction <= 0:
                return float(self._config.sizing.fixed_amount_usdc)
            amount = kelly_fraction * max(0.0, session_capital)
            amount = min(amount, float(self._config.sizing.max_single_bet_usdc))
            return max(1.0, amount)
        return max(1.0, float(self._config.sizing.fixed_amount_usdc))

    async def _submit_order(
        self,
        *,
        market_id: str,
        outcome: str,
        amount_usdc: float,
        price: float,
        token_id: str | None,
    ) -> str:
        # Fix 1: No CLOB client → return a local fallback ID (dev/test mode).
        if self._clob_client is None:
            self._fallback_order_idx += 1
            return f"btc-auto-{self._fallback_order_idx}"

        # Fix 1: Build a properly signed EIP-712 order using SignedOrderBuilder.
        # Without an order_builder, we cannot sign the order for live trading.
        if self._order_builder is None:
            raise RuntimeError(
                "BTCExecutor requires a SignedOrderBuilder for live order placement. "
                "Pass order_builder= when constructing BTCExecutor."
            )

        token = token_id or ""
        try:
            # Build signed order (synchronous SDK call, wraps EIP-712 signing).
            import asyncio
            signed_order = await asyncio.to_thread(
                self._order_builder.build_limit_order,
                LimitOrderRequest(
                    token_id=token,
                    side=outcome,  # "YES" → BUY YES token, "NO" → BUY NO token
                    price=price,
                    size=amount_usdc,
                ),
            )
        except OrderBuilderError as exc:
            raise RuntimeError(f"Failed to build signed order: {exc}") from exc

        result = await self._clob_client.post_signed_order(signed_order)
        if not result.success:
            raise RuntimeError(result.error or "CLOB order failed")
        return str(result.order_id)

    async def _fetch_market_snapshot(self, market_id: str) -> dict[str, Any] | None:
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            response = await client.get(f"{self._gamma_base}/markets", params={"id": market_id, "limit": "1"})
        if response.status_code != 200:
            return None
        payload = response.json()
        if isinstance(payload, list):
            for item in payload:
                if isinstance(item, dict) and str(item.get("id")) == market_id:
                    return item
            if payload and isinstance(payload[0], dict):
                return payload[0]
            return None
        if isinstance(payload, dict):
            return payload
        return None

    def _resolve_winner(self, snapshot: dict[str, Any] | None) -> Literal["YES", "NO"] | None:
        if not snapshot:
            return None

        winner = str(snapshot.get("winner") or snapshot.get("outcome") or "").strip().lower()
        if winner in {"yes", "up"}:
            return "YES"
        if winner in {"no", "down"}:
            return "NO"

        outcomes = self._parse_json_list(snapshot.get("outcomes"))
        prices = self._parse_json_list(snapshot.get("outcomePrices"))
        normalized_outcomes = [str(item).strip().lower() for item in outcomes]
        if len(normalized_outcomes) >= 2 and len(prices) >= 2:
            if "yes" in normalized_outcomes and "no" in normalized_outcomes:
                yes_idx = normalized_outcomes.index("yes")
                no_idx = normalized_outcomes.index("no")
            elif "up" in normalized_outcomes and "down" in normalized_outcomes:
                yes_idx = normalized_outcomes.index("up")
                no_idx = normalized_outcomes.index("down")
            else:
                return None
            yes_price = self._coerce_float(prices[yes_idx], default=0.0)
            no_price = self._coerce_float(prices[no_idx], default=0.0)
            if yes_price >= 0.99:
                return "YES"
            if no_price >= 0.99:
                return "NO"
        return None

    def _persist_trade(
        self,
        *,
        position: Position,
        signal: SignalResult,
        status: str,
        session_id: str = "",  # Fix 3: always carry session linkage
    ) -> None:
        if not self._trades_storage_available:
            return
        item = {
            "pk": f"BTC_TRADE#{position.order_id}",
            "sk": "META",
            "trade_id": position.order_id,
            "session_id": session_id,  # Fix 3: linked to session
            "market_id": position.market_id,
            "outcome": position.outcome,
            "amount_usdc": position.amount_usdc,
            "entry_price": position.entry_price,
            "signal_score": signal.score,
            "signal_direction": signal.direction,
            "status": status,
            "placed_at": _utc_now().isoformat(),
        }
        try:
            self._trades_table.put_item(Item={key: _to_decimal(value) for key, value in item.items() if value is not None})
        except Exception as exc:
            self._trades_storage_available = False
            if "ResourceNotFoundException" in str(exc):
                return
            return

    def _persist_settlement(
        self,
        *,
        position: Position,
        pnl_usdc: float,
        winner: str,
    ) -> None:
        if not self._trades_storage_available:
            return
        try:
            self._trades_table.update_item(
                Key={"pk": f"BTC_TRADE#{position.order_id}", "sk": "META"},
                UpdateExpression="SET #status = :status, pnl_usdc = :pnl, settled_at = :settled_at, winner = :winner",
                ExpressionAttributeNames={"#status": "status"},
                ExpressionAttributeValues={
                    ":status": "SETTLED",
                    ":pnl": _to_decimal(float(pnl_usdc)),
                    ":settled_at": _utc_now().isoformat(),
                    ":winner": winner,
                },
            )
        except Exception as exc:
            self._trades_storage_available = False
            if "ResourceNotFoundException" in str(exc):
                return
            return

    @staticmethod
    def _parse_json_list(value: Any) -> list[Any]:
        if value is None:
            return []
        if isinstance(value, list):
            return value
        if isinstance(value, str):
            text = value.strip()
            if not text:
                return []
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError:
                return []
            return parsed if isinstance(parsed, list) else []
        return []

    @staticmethod
    def _coerce_float(value: Any, *, default: float) -> float:
        try:
            return float(value)
        except (TypeError, ValueError):
            return float(default)
