from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Literal, cast

from src.db.engine import get_dynamodb_resource


WalletCopyMode = Literal["balanced", "aggressive"]


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_bool(value: Any, *, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off"}:
            return False
    return bool(default)


def _parse_mode(value: Any) -> WalletCopyMode:
    mode = str(value or "").strip().lower()
    if mode == "aggressive":
        return "aggressive"
    return "balanced"


def _parse_datetime(value: Any) -> datetime:
    raw = str(value or "").strip()
    if not raw:
        return utc_now()
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return utc_now()
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


@dataclass(frozen=True, slots=True)
class WcopyControlState:
    mode: WalletCopyMode
    paused: bool
    updated_at: datetime

    @classmethod
    def default(cls) -> "WcopyControlState":
        return cls(mode="balanced", paused=False, updated_at=utc_now())


class ControlStateRepository:
    """DynamoDB-backed single-row runtime control state."""

    TABLE_SUFFIX = "control"
    ROW_KEY = "wcopy"

    def __init__(
        self,
        client: Any | None = None,
        table_name: str | None = None,
        *,
        table: Any | None = None,
        prefix: str = "copy-trade",
    ) -> None:
        if table is not None:
            self._table = table
            return

        table_name_resolved = str(table_name or f"{prefix}-{self.TABLE_SUFFIX}").strip()
        if not table_name_resolved:
            table_name_resolved = f"{prefix}-{self.TABLE_SUFFIX}"

        resource = client if client is not None else get_dynamodb_resource()
        self._table = resource.Table(table_name_resolved)

    def get_or_none(self) -> WcopyControlState | None:
        response = cast(
            dict[str, Any],
            self._table.get_item(Key={"control_id": self.ROW_KEY}) or {},
        )
        item = response.get("Item")
        if not isinstance(item, dict):
            return None
        return WcopyControlState(
            mode=_parse_mode(item.get("mode")),
            paused=_parse_bool(item.get("paused"), default=False),
            updated_at=_parse_datetime(item.get("updated_at")),
        )

    def get(self) -> WcopyControlState:
        state = self.get_or_none()
        if state is None:
            return WcopyControlState.default()
        return state

    def set(self, state: WcopyControlState) -> None:
        updated_at = state.updated_at
        if updated_at.tzinfo is None:
            updated_at = updated_at.replace(tzinfo=timezone.utc)
        self._table.put_item(
            Item={
                "control_id": self.ROW_KEY,
                "mode": _parse_mode(state.mode),
                "paused": bool(state.paused),
                "updated_at": updated_at.astimezone(timezone.utc).isoformat(),
            }
        )
