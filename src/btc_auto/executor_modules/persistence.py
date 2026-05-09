from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, cast

from src.btc_auto import SignalResult
from src.db.engine import get_table
from .types import Position, _to_decimal, _utc_now


class PersistenceMixin:
    _dca_storage_available: bool
    _dca_table: Any | None
    _table_prefix: str | None
    _trades_storage_available: bool
    _trades_table: Any

    if TYPE_CHECKING:
        @staticmethod
        def _coerce_float(value: Any, *, default: float) -> float: ...

    async def _read_dca_state(self, market_id: str, side: str) -> dict[str, Any] | None:
            if not self._dca_storage_available:
                return None
            try:
                table = self._resolve_dca_table()
                response = table.get_item(Key={"pk": f"DCA#{market_id}#{side}", "sk": "STATE"})
                item = response.get("Item") if isinstance(response, dict) else None
                return cast(dict[str, Any], item) if isinstance(item, dict) else None
            except Exception as exc:
                self._dca_storage_available = False
                if "ResourceNotFoundException" in str(exc):
                    return None
                return None

    async def _write_dca_state(
            self,
            market_id: str,
            side: str,
            entry_price: float,
            entry_size: float,
            closes_at: datetime,
        ) -> None:
            if not self._dca_storage_available:
                return

            pk = f"DCA#{market_id}#{side}"
            existing = await self._read_dca_state(market_id, side) or {
                "entries": 0,
                "total_cost": 0.0,
                "total_size": 0.0,
            }
            entries = int(self._coerce_float(existing.get("entries"), default=0.0))
            total_cost = self._coerce_float(existing.get("total_cost"), default=0.0)
            total_size = self._coerce_float(existing.get("total_size"), default=0.0)
            close_dt = closes_at
            if close_dt.tzinfo is None:
                close_dt = close_dt.replace(tzinfo=timezone.utc)

            new_state: dict[str, object] = {
                "pk": pk,
                "sk": "STATE",
                "market_id": str(market_id),
                "side": str(side),
                "entries": entries + 1,
                "total_cost": total_cost + (float(entry_price) * float(entry_size)),
                "total_size": total_size + float(entry_size),
                "last_entry_at": _utc_now().isoformat(),
                "ttl": int(close_dt.timestamp()),
            }
            try:
                table = self._resolve_dca_table()
                table.put_item(Item={key: _to_decimal(value) for key, value in new_state.items()})
            except Exception as exc:
                self._dca_storage_available = False
                if "ResourceNotFoundException" in str(exc):
                    return
                return

    def _resolve_dca_table(self) -> Any:
            if self._dca_table is None:
                self._dca_table = get_table("btc_auto_dca_state", prefix=self._table_prefix)
            return self._dca_table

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
            breakdown = signal.breakdown if isinstance(signal.breakdown, dict) else {}
            item: dict[str, object] = {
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
                "strategy": (
                    str(breakdown.get("strategy"))
                    if breakdown.get("strategy") is not None
                    else None
                ),
                "strategy_reason": (
                    str(breakdown.get("strategy_reason"))
                    if breakdown.get("strategy_reason") is not None
                    else None
                ),
                "strategy_confidence": breakdown.get("strategy_confidence"),
                "strategy_metadata": breakdown.get("strategy_metadata"),
                "fee_rate": breakdown.get("fee_rate"),
                "probability_source": (
                    str(breakdown.get("probability_source"))
                    if breakdown.get("probability_source") is not None
                    else None
                ),
                "primary_probability": (
                    breakdown.get("primary_probability")
                ),
                "posterior_probability": (
                    breakdown.get("posterior_probability")
                ),
                "primary_base_probability": (
                    breakdown.get("primary_base_probability")
                ),
                "primary_sigma_annual": (
                    breakdown.get("primary_sigma_annual")
                ),
                "primary_skip_reason": (
                    breakdown.get("primary_skip_reason")
                ),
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
