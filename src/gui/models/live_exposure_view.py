from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def _utc_iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class LiveExposureView:
    """Normalize/sort live OPEN_ORDER + OPEN_POSITION rows for GUI rendering."""

    def __init__(self) -> None:
        self._snapshot_rows: list[dict[str, Any]] = []
        self._last_success_at: str | None = None
        self._last_error: str | None = None

    def build(
        self,
        *,
        open_orders: list[dict[str, Any]] | None,
        positions: list[dict[str, Any]],
        error: str | None = None,
    ) -> dict[str, Any]:
        normalized_positions = [self._normalize_position(item) for item in positions if isinstance(item, dict)]
        normalized_positions = [item for item in normalized_positions if item is not None]

        if open_orders is None:
            if error:
                self._last_error = str(error)
            stale_rows = self._snapshot_rows if self._snapshot_rows else normalized_positions
            rows = [
                self._with_status(row, is_stale=True, last_error=self._last_error, last_success_at=self._last_success_at)
                for row in stale_rows
            ]
            return {
                "rows": rows,
                "is_stale": True,
                "last_error": self._last_error,
                "last_success_at": self._last_success_at,
            }

        normalized_orders = [self._normalize_order(item) for item in open_orders if isinstance(item, dict)]
        normalized_orders = [item for item in normalized_orders if item is not None]

        combined = self._sort_rows([*normalized_orders, *normalized_positions])
        self._snapshot_rows = [dict(item) for item in combined]
        self._last_success_at = _utc_iso_now()
        self._last_error = None

        rows = [self._with_status(item, is_stale=False, last_error=None, last_success_at=self._last_success_at) for item in combined]
        return {
            "rows": rows,
            "is_stale": False,
            "last_error": None,
            "last_success_at": self._last_success_at,
        }

    @staticmethod
    def _with_status(
        row: dict[str, Any],
        *,
        is_stale: bool,
        last_error: str | None,
        last_success_at: str | None,
    ) -> dict[str, Any]:
        enriched = dict(row)
        enriched["is_stale"] = bool(is_stale)
        enriched["last_error"] = last_error
        enriched["last_success_at"] = last_success_at
        return enriched

    @staticmethod
    def _normalize_side(value: Any) -> str:
        side = str(value or "").strip().upper()
        if side in {"BUY", "YES"}:
            return "YES"
        if side in {"SELL", "NO"}:
            return "NO"
        return side or "-"

    @staticmethod
    def _as_float(value: Any) -> float | None:
        if value is None:
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    def _normalize_order(self, item: dict[str, Any]) -> dict[str, Any]:
        price = self._as_float(item.get("price"))
        size = self._as_float(item.get("original_size")) or self._as_float(item.get("size"))
        stake_usdc = self._as_float(item.get("stake_usdc"))
        if stake_usdc is None and price is not None and size is not None:
            stake_usdc = price * size

        return {
            "row_type": "OPEN_ORDER",
            "sort_priority": 0,
            "state": str(item.get("status") or item.get("state") or "LIVE").upper(),
            "market_id": str(item.get("question") or item.get("market_id") or item.get("asset_id") or "-"),
            "side": self._normalize_side(item.get("outcome") or item.get("side")),
            "entry_price": price,
            "stake_usdc": stake_usdc,
            "current_price": price,
            "unrealized_pnl": None,
            "opened_at": item.get("created_at") or item.get("opened_at"),
            "resolve_time": item.get("resolve_time") or item.get("expires_at") or item.get("end_date"),
            "order_id": item.get("id") or item.get("order_id"),
        }

    def _normalize_position(self, item: dict[str, Any]) -> dict[str, Any]:
        return {
            "row_type": "OPEN_POSITION",
            "sort_priority": 1,
            "state": str(item.get("state") or "OPEN").upper(),
            "market_id": str(item.get("market_id") or item.get("question") or item.get("asset_id") or "-"),
            "side": self._normalize_side(item.get("side")),
            "entry_price": self._as_float(item.get("entry_price") or item.get("price")),
            "stake_usdc": self._as_float(item.get("stake_usdc") or item.get("size")),
            "current_price": self._as_float(item.get("current_price") or item.get("mark_price") or item.get("price")),
            "unrealized_pnl": self._as_float(item.get("unrealized_pnl") or item.get("pnl_unrealized") or item.get("pnl")),
            "opened_at": item.get("opened_at") or item.get("created_at"),
            "resolve_time": item.get("resolve_time") or item.get("expires_at") or item.get("end_date"),
            "order_id": item.get("order_id") or item.get("id"),
        }

    def _sort_rows(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        def _sort_key(item: dict[str, Any]) -> tuple[int, float, str]:
            priority = int(item.get("sort_priority", 99))
            opened_at = self._parse_epoch(item.get("opened_at"))
            market = str(item.get("market_id") or "")
            return (priority, -opened_at, market)

        return sorted(rows, key=_sort_key)

    @staticmethod
    def _parse_epoch(value: Any) -> float:
        text = str(value or "").strip()
        if not text:
            return 0.0
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return 0.0
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.timestamp()
