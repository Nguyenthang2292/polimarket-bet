from __future__ import annotations

import time
from typing import Any, Callable, Protocol, TypedDict, cast

import boto3  # type: ignore[import-untyped]

from src.config import settings
from src.db.models import TABLE_DEFINITIONS


class _ListTablesResponse(TypedDict, total=False):
    TableNames: list[str]


class _DynamoDbClientProtocol(Protocol):
    def list_tables(self) -> _ListTablesResponse: ...

    def create_table(self, **kwargs: Any) -> Any: ...

    def describe_table(self, **kwargs: Any) -> dict[str, Any]: ...


class _DynamoDbResourceProtocol(Protocol):
    def Table(self, name: str) -> Any: ...


_boto3_client = cast(Callable[..., _DynamoDbClientProtocol], getattr(boto3, "client"))
_boto3_resource = cast(
    Callable[..., _DynamoDbResourceProtocol],
    getattr(boto3, "resource"),
)


def _ddb_kwargs() -> dict[str, str]:
    kwargs: dict[str, str] = {"region_name": settings.aws_region}
    if settings.dynamodb_endpoint_url:
        kwargs["endpoint_url"] = settings.dynamodb_endpoint_url
    return kwargs


def get_dynamodb_client() -> _DynamoDbClientProtocol:
    return _boto3_client("dynamodb", **_ddb_kwargs())


def get_dynamodb_resource() -> _DynamoDbResourceProtocol:
    return _boto3_resource("dynamodb", **_ddb_kwargs())


def resolve_table_name(logical_name: str, prefix: str | None = None) -> str:
    if logical_name not in TABLE_DEFINITIONS:
        raise KeyError(f"Unknown logical table: {logical_name}")

    table_prefix = prefix or settings.dynamodb_table_prefix
    table_suffix = logical_name.replace("_", "-")
    return f"{table_prefix}-{table_suffix}"


def get_table(
    logical_name: str,
    *,
    resource: _DynamoDbResourceProtocol | None = None,
    prefix: str | None = None,
) -> Any:
    dynamodb_resource = resource or get_dynamodb_resource()
    return dynamodb_resource.Table(resolve_table_name(logical_name, prefix=prefix))


def ensure_tables_exist(
    *,
    client: _DynamoDbClientProtocol | None = None,
    prefix: str | None = None,
) -> list[str]:
    dynamodb_client = client or get_dynamodb_client()
    existing_tables = set(dynamodb_client.list_tables().get("TableNames", []))
    created_tables: list[str] = []

    for logical_name, definition in TABLE_DEFINITIONS.items():
        table_name = resolve_table_name(logical_name, prefix=prefix)
        if table_name in existing_tables:
            continue

        attribute_names = {definition.partition_key, definition.sort_key}
        for gsi in definition.gsis:
            attribute_names.add(gsi.partition_key)
            if gsi.sort_key:
                attribute_names.add(gsi.sort_key)

        create_kwargs: dict[str, Any] = {
            "TableName": table_name,
            "AttributeDefinitions": [
                {"AttributeName": name, "AttributeType": "S"}
                for name in sorted(attribute_names)
            ],
            "KeySchema": [
                {"AttributeName": definition.partition_key, "KeyType": "HASH"},
                {"AttributeName": definition.sort_key, "KeyType": "RANGE"},
            ],
            "BillingMode": "PAY_PER_REQUEST",
        }

        if definition.gsis:
            create_kwargs["GlobalSecondaryIndexes"] = [
                {
                    "IndexName": gsi.name,
                    "KeySchema": [
                        {"AttributeName": gsi.partition_key, "KeyType": "HASH"},
                        *(
                            [{"AttributeName": gsi.sort_key, "KeyType": "RANGE"}]
                            if gsi.sort_key
                            else []
                        ),
                    ],
                    "Projection": {"ProjectionType": gsi.projection_type},
                }
                for gsi in definition.gsis
            ]

        dynamodb_client.create_table(**create_kwargs)
        created_tables.append(table_name)

    for table_name in created_tables:
        _wait_table_active(
            client=dynamodb_client,
            table_name=table_name,
            timeout_sec=60.0,
            poll_sec=0.5,
        )

    return created_tables


def _wait_table_active(
    *,
    client: _DynamoDbClientProtocol,
    table_name: str,
    timeout_sec: float,
    poll_sec: float,
) -> None:
    deadline = time.monotonic() + max(timeout_sec, 1.0)
    interval = max(poll_sec, 0.1)

    while True:
        try:
            response = client.describe_table(TableName=table_name)
            table_info = response.get("Table")
            status = ""
            if isinstance(table_info, dict):
                status = str(table_info.get("TableStatus") or "").upper()
            if status == "ACTIVE":
                return
        except Exception:
            # New tables can transiently return ResourceNotFoundException before
            # reaching ACTIVE. Keep polling until timeout.
            pass

        if time.monotonic() >= deadline:
            raise TimeoutError(f"Timed out waiting for DynamoDB table to become ACTIVE: {table_name}")
        time.sleep(interval)
