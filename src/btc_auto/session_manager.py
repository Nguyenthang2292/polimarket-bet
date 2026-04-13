from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Literal, cast

from src.db.engine import get_table

# Fix 5: Fixed primary key used to store a "latest session" pointer item.
# Reading the latest session requires two cheap get_item calls instead of a
# full table scan, which is unbounded in cost as history grows.
_LATEST_PK = "BTC_SESSION_LATEST"
_THRESHOLD_EPSILON = 1e-9


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _to_decimal(value: Any) -> Any:
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, dict):
        mapping = cast(dict[Any, Any], value)
        return {str(key): _to_decimal(inner) for key, inner in mapping.items()}
    if isinstance(value, list):
        items = cast(list[Any], value)
        return [_to_decimal(item) for item in items]
    return value


def _to_plain(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        mapping = cast(dict[Any, Any], value)
        return {str(key): _to_plain(inner) for key, inner in mapping.items()}
    if isinstance(value, list):
        items = cast(list[Any], value)
        return [_to_plain(item) for item in items]
    return value


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return int(default)


def _empty_unresolved_positions() -> list[dict[str, Any]]:
    return []


@dataclass(slots=True)
class SessionState:
    session_id: str = ""
    status: Literal["IDLE", "RUNNING", "STOPPED"] = "IDLE"
    capital_initial: float = 0.0
    capital_current: float = 0.0
    pnl_pct: float = 0.0
    tp_target_pct: float = 0.0
    sl_floor_pct: float = 0.0
    tp_target_value: float = 0.0
    sl_floor_value: float = 0.0
    trades_won: int = 0
    trades_lost: int = 0
    active_position: dict[str, Any] | None = None
    unresolved_positions: list[dict[str, Any]] = field(default_factory=_empty_unresolved_positions)
    unresolved_version: int = 1
    started_at: datetime | None = None
    stopped_reason: str | None = None


class BTCSessionManager:
    def __init__(
        self,
        *,
        table_prefix: str | None = None,
        table: Any | None = None,
    ) -> None:
        self._table = table or get_table("btc_auto_sessions", prefix=table_prefix)
        self._storage_available = True
        self._state = SessionState()
        self._load_latest()

    def get_state(self) -> SessionState:
        return self._state

    def start_session(
        self,
        capital: float,
        tp_pct: float,
        sl_pct: float,
        *,
        config_snapshot: dict[str, Any] | None = None,
    ) -> None:
        now = _utc_now()
        capital_value = float(capital)
        tp_pct_value = float(tp_pct)
        sl_pct_value = float(sl_pct)
        self._state = SessionState(
            session_id=f"btc_{int(now.timestamp())}",
            status="RUNNING",
            capital_initial=capital_value,
            capital_current=capital_value,
            pnl_pct=0.0,
            tp_target_pct=tp_pct_value,
            sl_floor_pct=sl_pct_value,
            tp_target_value=capital_value * (1.0 + (tp_pct_value / 100.0)),
            sl_floor_value=capital_value * (1.0 - (sl_pct_value / 100.0)),
            trades_won=0,
            trades_lost=0,
            active_position=None,
            unresolved_positions=[],
            unresolved_version=1,
            started_at=now,
            stopped_reason=None,
        )
        self._persist(config_snapshot=config_snapshot)
        self._persist_latest_pointer()

    def stop_session(self, reason: str) -> None:
        if self._state.status == "IDLE":
            return
        self._state.status = "STOPPED"
        self._state.stopped_reason = str(reason)
        self._persist()

    def set_active_position(self, position: dict[str, Any]) -> None:
        self._state.active_position = dict(position)
        self._persist()

    def clear_active_position(self) -> None:
        self._state.active_position = None
        self._persist()

    def get_unresolved_positions(self) -> list[dict[str, Any]]:
        return [deepcopy(item) for item in self._state.unresolved_positions]

    def set_unresolved_positions(self, positions: list[dict[str, Any]], *, version: int | None = None) -> None:
        self._state.unresolved_positions = [deepcopy(item) for item in positions]
        if version is not None:
            self._state.unresolved_version = max(1, int(version))
        self._persist()

    def append_unresolved_position(self, position: dict[str, Any], *, max_queue: int = 100) -> bool:
        order_id = self._extract_order_id(position)
        if order_id:
            for existing in self._state.unresolved_positions:
                if self._extract_order_id(existing) == order_id:
                    return False
        self._state.unresolved_positions.append(deepcopy(position))
        queue_limit = max(1, int(max_queue))
        if len(self._state.unresolved_positions) > queue_limit:
            self._state.unresolved_positions = self._state.unresolved_positions[-queue_limit:]
        self._persist()
        return True

    def remove_unresolved_by_order_id(self, order_id: str) -> bool:
        target = str(order_id or "").strip()
        if not target:
            return False
        before = len(self._state.unresolved_positions)
        self._state.unresolved_positions = [
            item for item in self._state.unresolved_positions if self._extract_order_id(item) != target
        ]
        if len(self._state.unresolved_positions) == before:
            return False
        self._persist()
        return True

    def on_trade_result(self, pnl_usdc: float) -> str | None:
        pnl_value = float(pnl_usdc)
        self._state.capital_current += pnl_value
        if pnl_value >= 0:
            self._state.trades_won += 1
        else:
            self._state.trades_lost += 1
        self._state.pnl_pct = self._compute_pnl_pct()
        stop_reason = self._check_tp_sl()
        if stop_reason:
            self._state.status = "STOPPED"
            self._state.stopped_reason = stop_reason
        self._persist()
        return stop_reason

    def update_runtime_thresholds(self, *, tp_pct: float, sl_pct: float) -> None:
        tp_value = max(0.0, float(tp_pct))
        sl_value = max(0.0, float(sl_pct))
        self._state.tp_target_pct = tp_value
        self._state.sl_floor_pct = sl_value

        capital_base = float(self._state.capital_initial)
        if capital_base > 0.0:
            self._state.tp_target_value = capital_base * (1.0 + (tp_value / 100.0))
            self._state.sl_floor_value = capital_base * (1.0 - (sl_value / 100.0))
        else:
            self._state.tp_target_value = 0.0
            self._state.sl_floor_value = 0.0
        self._state.pnl_pct = self._compute_pnl_pct()
        self._persist()

    def _compute_pnl_pct(self) -> float:
        if self._state.capital_initial <= 0:
            return 0.0
        return (
            (self._state.capital_current - self._state.capital_initial) / self._state.capital_initial
        ) * 100.0

    def _check_tp_sl(self) -> str | None:
        tp_target_value = self._resolve_tp_target_value()
        if tp_target_value > 0.0 and (self._state.capital_current + _THRESHOLD_EPSILON) >= tp_target_value:
            return "TP_HIT"
        sl_floor_value = self._resolve_sl_floor_value()
        if self._state.capital_initial > 0.0 and (self._state.capital_current - _THRESHOLD_EPSILON) <= sl_floor_value:
            return "SL_HIT"
        return None

    def _resolve_tp_target_value(self) -> float:
        if self._state.tp_target_value > 0.0:
            return self._state.tp_target_value
        if self._state.capital_initial <= 0.0:
            return 0.0
        return self._state.capital_initial * (1.0 + (self._state.tp_target_pct / 100.0))

    def _resolve_sl_floor_value(self) -> float:
        if self._state.sl_floor_value != 0.0:
            return self._state.sl_floor_value
        if self._state.capital_initial <= 0.0:
            return 0.0
        return self._state.capital_initial * (1.0 - (self._state.sl_floor_pct / 100.0))

    @staticmethod
    def _extract_order_id(record: dict[str, Any]) -> str:
        raw = record.get("order_id")
        if raw:
            return str(raw)
        nested = record.get("position")
        if isinstance(nested, dict):
            nested_payload = cast(dict[str, Any], nested)
            nested_order_id = nested_payload.get("order_id")
            if nested_order_id:
                return str(nested_order_id)
        return ""

    def _persist_latest_pointer(self) -> None:
        """Write a fixed-key pointer so _load_latest can use get_item instead of scan."""
        if not self._storage_available or not self._state.session_id:
            return
        try:
            self._table.put_item(Item={
                "pk": _LATEST_PK,
                "sk": "META",
                "session_id": self._state.session_id,
                "updated_at": _utc_now().isoformat(),
            })
        except Exception:
            pass

    def _persist(self, *, config_snapshot: dict[str, Any] | None = None) -> None:
        if not self._storage_available:
            return
        if not self._state.session_id:
            return
        item: dict[str, Any] = {
            "pk": f"BTC_SESSION#{self._state.session_id}",
            "sk": "META",
            "session_id": self._state.session_id,
            "status": self._state.status,
            "capital_initial": self._state.capital_initial,
            "capital_current": self._state.capital_current,
            "pnl_pct": self._state.pnl_pct,
            "tp_target_pct": self._state.tp_target_pct,
            "sl_floor_pct": self._state.sl_floor_pct,
            "tp_target_value": self._resolve_tp_target_value(),
            "sl_floor_value": self._resolve_sl_floor_value(),
            "trades_won": self._state.trades_won,
            "trades_lost": self._state.trades_lost,
            "active_position": self._state.active_position,
            "unresolved_positions": self._state.unresolved_positions,
            "unresolved_version": self._state.unresolved_version,
            "started_at": self._state.started_at.isoformat() if self._state.started_at else None,
            "updated_at": _utc_now().isoformat(),
            "stopped_reason": self._state.stopped_reason,
            "config_snapshot": config_snapshot,
        }
        try:
            self._table.put_item(Item={key: _to_decimal(value) for key, value in item.items() if value is not None})
        except Exception as exc:
            self._storage_available = False
            if "ResourceNotFoundException" in str(exc):
                return
            return

    def _load_latest(self) -> None:
        # Fix 5: Use two cheap get_item calls via the latest-pointer pattern instead
        # of an unbounded table.scan() that grows in cost with every session stored.
        if not self._storage_available:
            return

        # Step 1: read the pointer to find the most recent session_id.
        try:
            pointer_response = self._table.get_item(Key={"pk": _LATEST_PK, "sk": "META"})
        except Exception as exc:
            self._storage_available = False
            if "ResourceNotFoundException" in str(exc):
                return
            return

        pointer = pointer_response.get("Item")
        if not isinstance(pointer, dict):
            return
        session_id = str(_to_plain(pointer).get("session_id") or "")
        if not session_id:
            return

        # Step 2: fetch the actual session item by its primary key.
        try:
            session_response = self._table.get_item(
                Key={"pk": f"BTC_SESSION#{session_id}", "sk": "META"}
            )
        except Exception:
            return

        raw_item = session_response.get("Item")
        if not isinstance(raw_item, dict):
            return
        latest = cast(dict[str, Any], _to_plain(raw_item))

        self._state = SessionState(
            session_id=str(latest.get("session_id") or ""),
            status=str(latest.get("status") or "IDLE").upper(),  # type: ignore[arg-type]
            capital_initial=float(latest.get("capital_initial") or 0.0),
            capital_current=float(latest.get("capital_current") or 0.0),
            pnl_pct=float(latest.get("pnl_pct") or 0.0),
            tp_target_pct=float(latest.get("tp_target_pct") or 0.0),
            sl_floor_pct=float(latest.get("sl_floor_pct") or 0.0),
            tp_target_value=float(
                latest.get(
                    "tp_target_value",
                    float(latest.get("capital_initial") or 0.0)
                    * (1.0 + (float(latest.get("tp_target_pct") or 0.0) / 100.0)),
                )
                or 0.0
            ),
            sl_floor_value=float(
                latest.get(
                    "sl_floor_value",
                    float(latest.get("capital_initial") or 0.0)
                    * (1.0 - (float(latest.get("sl_floor_pct") or 0.0) / 100.0)),
                )
                or 0.0
            ),
            trades_won=int(latest.get("trades_won") or 0),
            trades_lost=int(latest.get("trades_lost") or 0),
            active_position=latest.get("active_position") if isinstance(latest.get("active_position"), dict) else None,
            unresolved_positions=[
                cast(dict[str, Any], item)
                for item in cast(list[Any], latest.get("unresolved_positions") or [])
                if isinstance(item, dict)
            ],
            unresolved_version=max(1, _safe_int(latest.get("unresolved_version"), 1)),
            started_at=_parse_iso(latest.get("started_at")),
            stopped_reason=str(latest.get("stopped_reason")) if latest.get("stopped_reason") else None,
        )


def _parse_iso(value: Any) -> datetime | None:
    if value is None:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
