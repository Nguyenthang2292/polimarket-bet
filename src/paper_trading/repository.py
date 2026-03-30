# mypy: disable-error-code=import-untyped

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from decimal import Decimal
from typing import Any, Protocol, cast

import structlog

from src.paper_trading.models import (
    PaperPosition,
    PaperPositionState,
    PaperPriceSnapshot,
    PaperSession,
    PaperSessionStatus,
)

logger = structlog.get_logger()


def _ddb_conditions_module() -> Any:
    from boto3.dynamodb import conditions as ddb_conditions  # type: ignore[import-untyped]

    return ddb_conditions


def _get_table(table_name: str, prefix: str | None = None) -> Any:
    from src.db.engine import get_table as engine_get_table  # type: ignore[import-untyped]

    return engine_get_table(table_name, prefix=prefix)


class DynamoTable(Protocol):
    name: str

    def put_item(self, **kwargs: Any) -> Mapping[str, Any]: ...

    def get_item(self, **kwargs: Any) -> Mapping[str, Any]: ...

    def update_item(self, **kwargs: Any) -> Mapping[str, Any]: ...

    def delete_item(self, **kwargs: Any) -> Mapping[str, Any]: ...

    def query(self, **kwargs: Any) -> Mapping[str, Any]: ...

    def scan(self, **kwargs: Any) -> Mapping[str, Any]: ...


def _ddb_attr(name: str) -> Any:
    return _ddb_conditions_module().Attr(name)


def _ddb_key(name: str) -> Any:
    return _ddb_conditions_module().Key(name)


def _as_str_key_dict(value: Mapping[object, object]) -> dict[str, Any]:
    return {str(k): v for k, v in value.items()}


def _response_items(response: Mapping[str, Any]) -> list[dict[str, Any]]:
    raw_items_obj: object = response.get("Items")
    if not isinstance(raw_items_obj, list):
        return []
    raw_items = cast(list[object], raw_items_obj)
    items: list[dict[str, Any]] = []
    for raw_item in raw_items:
        if isinstance(raw_item, Mapping):
            items.append(_as_str_key_dict(cast(Mapping[object, object], raw_item)))
    return items


def _response_last_evaluated_key(response: Mapping[str, Any]) -> dict[str, Any] | None:
    raw_key: object = response.get("LastEvaluatedKey")
    if isinstance(raw_key, Mapping):
        return _as_str_key_dict(cast(Mapping[object, object], raw_key))
    return None


def _response_error_code(exc: Exception) -> str:
    response_obj: object = getattr(exc, "response", None)
    if isinstance(response_obj, Mapping):
        response_map = cast(Mapping[str, object], response_obj)
        error_obj = response_map.get("Error")
        if isinstance(error_obj, Mapping):
            error_map = cast(Mapping[str, object], error_obj)
            code_obj = error_map.get("Code")
            if isinstance(code_obj, str):
                return code_obj
    return ""


def _to_decimal(value: object) -> Any:
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, Mapping):
        value_map = cast(Mapping[object, object], value)
        return {str(k): _to_decimal(v) for k, v in value_map.items()}
    if isinstance(value, list):
        value_list = cast(list[object], value)
        return [_to_decimal(v) for v in value_list]
    return value


def _to_plain(value: object) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, Mapping):
        value_map = cast(Mapping[object, object], value)
        return {str(k): _to_plain(v) for k, v in value_map.items()}
    if isinstance(value, list):
        value_list = cast(list[object], value)
        return [_to_plain(v) for v in value_list]
    return value


class PaperRepository:
    def __init__(self, prefix: str | None = None) -> None:
        self._positions: DynamoTable = cast(DynamoTable, _get_table("paper_positions", prefix=prefix))
        self._snapshots: DynamoTable = cast(
            DynamoTable,
            _get_table("paper_price_snapshots", prefix=prefix),
        )
        self._sessions: DynamoTable = cast(DynamoTable, _get_table("paper_sessions", prefix=prefix))
        self._missing_tables_logged = False
        self._storage_available = True

    def is_storage_available(self) -> bool:
        return self._storage_available

    def _is_missing_table_error(self, exc: Exception) -> bool:
        if _response_error_code(exc) == "ResourceNotFoundException":
            return True
        return "ResourceNotFoundException" in str(exc)

    def _handle_missing_table_error(self, exc: Exception, *, operation: str) -> bool:
        if not self._is_missing_table_error(exc):
            return False

        if not self._missing_tables_logged:
            logger.warning(
                "paper.repository_tables_missing",
                operation=operation,
                sessions_table=getattr(self._sessions, "name", "paper-sessions"),
                positions_table=getattr(self._positions, "name", "paper-positions"),
                snapshots_table=getattr(self._snapshots, "name", "paper-price-snapshots"),
            )
            self._missing_tables_logged = True
        self._storage_available = False
        return True

    def save_position(self, position: PaperPosition) -> None:
        if not self._storage_available:
            return

        item = position.model_dump()
        item["pk"] = f"PAPER#{position.market_id}"
        item["sk"] = f"POS#{position.position_id}"
        item["state"] = position.state.value
        item["opened_at"] = position.opened_at.isoformat()
        item["closed_at"] = position.closed_at.isoformat() if position.closed_at else None
        item["resolved_at"] = position.resolved_at.isoformat() if position.resolved_at else None
        item["resolve_time"] = position.resolve_time.isoformat() if position.resolve_time else None
        try:
            self._positions.put_item(
                Item={k: _to_decimal(v) for k, v in item.items() if v is not None},
            )
        except Exception as exc:
            if self._handle_missing_table_error(exc, operation="save_position"):
                return
            raise

    def get_position(self, position_id: str) -> PaperPosition | None:
        if not self._storage_available:
            return None

        start_key: dict[str, Any] | None = None
        while True:
            scan_kwargs: dict[str, Any] = {
                "FilterExpression": _ddb_attr("position_id").eq(position_id),
            }
            if start_key is not None:
                scan_kwargs["ExclusiveStartKey"] = start_key
            try:
                response = self._positions.scan(**scan_kwargs)
            except Exception as exc:
                if self._handle_missing_table_error(exc, operation="get_position"):
                    return None
                raise
            items = _response_items(response)
            if items:
                return self._deserialize_position(items[0])
            start_key = _response_last_evaluated_key(response)
            if not start_key:
                return None

    def delete_position(self, *, market_id: str, position_id: str) -> None:
        if not self._storage_available:
            return

        try:
            self._positions.delete_item(
                Key={
                    "pk": f"PAPER#{market_id}",
                    "sk": f"POS#{position_id}",
                },
            )
        except Exception as exc:
            if self._handle_missing_table_error(exc, operation="delete_position"):
                return
            raise

    def list_open_positions(self, session_id: str | None = None) -> list[PaperPosition]:
        items = self._list_by_state(PaperPositionState.OPEN)
        parsed = [self._deserialize_position(item) for item in items]
        if session_id is None:
            return parsed
        return [p for p in parsed if p.session_id == session_id]

    def list_closed_positions(
        self,
        from_dt: datetime | None = None,
        to_dt: datetime | None = None,
        session_id: str | None = None,
    ) -> list[PaperPosition]:
        if not self._storage_available:
            return []

        try:
            response = self._positions.scan(
                FilterExpression=_ddb_attr("state").is_in(
                    [PaperPositionState.CLOSED.value, PaperPositionState.RESOLVED.value],
                ),
            )
        except Exception as exc:
            if self._handle_missing_table_error(exc, operation="list_closed_positions"):
                return []
            raise
        items = _response_items(response)
        positions = [self._deserialize_position(item) for item in items]

        filtered: list[PaperPosition] = []
        for position in positions:
            if session_id and position.session_id != session_id:
                continue
            if from_dt and position.opened_at < from_dt:
                continue
            if to_dt and position.opened_at > to_dt:
                continue
            filtered.append(position)
        filtered.sort(key=lambda item: item.opened_at)
        return filtered

    def save_price_snapshot(self, snapshot: PaperPriceSnapshot) -> None:
        if not self._storage_available:
            return

        item = snapshot.model_dump()
        item["pk"] = f"PAPER#{snapshot.market_id}"
        item["sk"] = f"SNAP#{snapshot.snapshot_at.isoformat()}"
        item["snapshot_at"] = snapshot.snapshot_at.isoformat()
        try:
            self._snapshots.put_item(
                Item={k: _to_decimal(v) for k, v in item.items() if v is not None},
            )
        except Exception as exc:
            if self._handle_missing_table_error(exc, operation="save_price_snapshot"):
                return
            raise

    def get_price_history(
        self,
        market_id: str,
        from_dt: datetime | None = None,
        to_dt: datetime | None = None,
    ) -> list[PaperPriceSnapshot]:
        if not self._storage_available:
            return []

        if from_dt and to_dt:
            try:
                response = self._snapshots.query(
                    KeyConditionExpression=_ddb_key("pk").eq(f"PAPER#{market_id}")
                    & _ddb_key("sk").between(
                        f"SNAP#{from_dt.isoformat()}",
                        f"SNAP#{to_dt.isoformat()}",
                    ),
                    ScanIndexForward=True,
                )
            except Exception as exc:
                if self._handle_missing_table_error(exc, operation="get_price_history"):
                    return []
                raise
        else:
            try:
                response = self._snapshots.query(
                    KeyConditionExpression=_ddb_key("pk").eq(f"PAPER#{market_id}"),
                    ScanIndexForward=True,
                )
            except Exception as exc:
                if self._handle_missing_table_error(exc, operation="get_price_history"):
                    return []
                raise

        items = _response_items(response)
        results: list[PaperPriceSnapshot] = []
        for item in items:
            plain = cast(dict[str, Any], _to_plain(item))
            plain["snapshot_at"] = datetime.fromisoformat(str(plain["snapshot_at"]))
            results.append(
                PaperPriceSnapshot(**plain),
            )
        return results

    def save_session(self, session: PaperSession) -> None:
        if not self._storage_available:
            return

        item = session.model_dump()
        item["pk"] = f"SESSION#{session.session_id}"
        item["sk"] = "META"
        item["status"] = session.status.value
        item["started_at"] = session.started_at.isoformat()
        item["last_updated_at"] = session.last_updated_at.isoformat()
        try:
            self._sessions.put_item(
                Item={k: _to_decimal(v) for k, v in item.items() if v is not None},
            )
        except Exception as exc:
            if self._handle_missing_table_error(exc, operation="save_session"):
                return
            raise

    def get_active_session(self) -> PaperSession | None:
        if not self._storage_available:
            return None

        try:
            response = self._sessions.query(
                IndexName="gsi_status",
                KeyConditionExpression=_ddb_key("status").eq(PaperSessionStatus.ACTIVE.value),
                ScanIndexForward=False,
                Limit=1,
            )
            items = _response_items(response)
        except Exception as exc:
            if self._handle_missing_table_error(exc, operation="get_active_session"):
                return None
            try:
                response = self._sessions.scan(
                    FilterExpression=_ddb_attr("status").eq(PaperSessionStatus.ACTIVE.value),
                )
                items = _response_items(response)
            except Exception as scan_exc:
                if self._handle_missing_table_error(scan_exc, operation="get_active_session"):
                    return None
                raise

        if not items:
            return None
        return self._deserialize_session(items[0])

    def get_session(self, session_id: str) -> PaperSession | None:
        if not self._storage_available:
            return None

        try:
            response = self._sessions.get_item(
                Key={"pk": f"SESSION#{session_id}", "sk": "META"},
            )
        except Exception as exc:
            if self._handle_missing_table_error(exc, operation="get_session"):
                return None
            raise
        raw_item = response.get("Item")
        if not isinstance(raw_item, Mapping):
            return None
        return self._deserialize_session(_as_str_key_dict(cast(Mapping[object, object], raw_item)))

    def archive_session(self, session_id: str) -> None:
        if not self._storage_available:
            return

        try:
            self._sessions.update_item(
                Key={"pk": f"SESSION#{session_id}", "sk": "META"},
                UpdateExpression="SET #status = :archived",
                ExpressionAttributeNames={"#status": "status"},
                ExpressionAttributeValues={":archived": PaperSessionStatus.ARCHIVED.value},
            )
        except Exception as exc:
            if self._handle_missing_table_error(exc, operation="archive_session"):
                return
            raise

    def _list_by_state(self, state: PaperPositionState) -> list[dict[str, Any]]:
        if not self._storage_available:
            return []

        try:
            response = self._positions.query(
                IndexName="gsi_state",
                KeyConditionExpression=_ddb_key("state").eq(state.value),
            )
            return _response_items(response)
        except Exception as exc:
            if self._handle_missing_table_error(exc, operation="list_by_state"):
                return []
            try:
                response = self._positions.scan(
                    FilterExpression=_ddb_attr("state").eq(state.value),
                )
                return _response_items(response)
            except Exception as scan_exc:
                if self._handle_missing_table_error(scan_exc, operation="list_by_state"):
                    return []
                raise

    @staticmethod
    def _deserialize_position(raw_item: dict[str, Any]) -> PaperPosition:
        item = cast(dict[str, Any], _to_plain(raw_item))
        item["state"] = PaperPositionState(item["state"])
        item["opened_at"] = datetime.fromisoformat(item["opened_at"])
        item["closed_at"] = datetime.fromisoformat(item["closed_at"]) if item.get("closed_at") else None
        item["resolved_at"] = datetime.fromisoformat(item["resolved_at"]) if item.get("resolved_at") else None
        item["resolve_time"] = datetime.fromisoformat(item["resolve_time"]) if item.get("resolve_time") else None
        return PaperPosition(**item)

    @staticmethod
    def _deserialize_session(raw_item: dict[str, Any]) -> PaperSession:
        item = cast(dict[str, Any], _to_plain(raw_item))
        item["status"] = PaperSessionStatus(item["status"])
        item["started_at"] = datetime.fromisoformat(item["started_at"])
        item["last_updated_at"] = datetime.fromisoformat(item["last_updated_at"])
        return PaperSession(**item)
