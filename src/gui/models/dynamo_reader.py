from __future__ import annotations

from typing import Any

import boto3
from boto3.dynamodb.conditions import Attr


class DynamoReader:
    def __init__(self, table_prefix: str, region: str = "ap-southeast-1") -> None:
        self._prefix = table_prefix
        self._db = boto3.resource("dynamodb", region_name=region)

    def _table(self, name: str):
        return self._db.Table(f"{self._prefix}-{name}")

    def get_open_positions(self) -> list[dict[str, Any]]:
        try:
            response = self._table("positions").scan(
                FilterExpression=Attr("state").eq("OPEN")
            )
            return response.get("Items", [])
        except Exception:
            return []

    def get_active_martingale_session(self) -> dict[str, Any] | None:
        try:
            response = self._table("martingale_sessions").scan(
                FilterExpression=Attr("status").eq("ACTIVE")
            )
            items = response.get("Items", [])
            return items[0] if items else None
        except Exception:
            return None