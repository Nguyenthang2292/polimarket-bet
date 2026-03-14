from __future__ import annotations

import boto3

from src.config import settings
from src.db.models import TABLE_DEFINITIONS


def _ddb_kwargs() -> dict[str, str]:
    kwargs: dict[str, str] = {"region_name": settings.aws_region}
    if settings.dynamodb_endpoint_url:
        kwargs["endpoint_url"] = settings.dynamodb_endpoint_url
    return kwargs


def get_dynamodb_client():
    return boto3.client("dynamodb", **_ddb_kwargs())


def get_dynamodb_resource():
    return boto3.resource("dynamodb", **_ddb_kwargs())


def resolve_table_name(logical_name: str, prefix: str | None = None) -> str:
    if logical_name not in TABLE_DEFINITIONS:
        raise KeyError(f"Unknown logical table: {logical_name}")

    table_prefix = prefix or settings.dynamodb_table_prefix
    table_suffix = logical_name.replace("_", "-")
    return f"{table_prefix}-{table_suffix}"


def get_table(logical_name: str, *, resource=None, prefix: str | None = None):
    dynamodb_resource = resource or get_dynamodb_resource()
    return dynamodb_resource.Table(resolve_table_name(logical_name, prefix=prefix))


def ensure_tables_exist(*, client=None, prefix: str | None = None) -> list[str]:
    dynamodb_client = client or get_dynamodb_client()
    existing_tables = set(dynamodb_client.list_tables().get("TableNames", []))
    created_tables: list[str] = []

    for logical_name, definition in TABLE_DEFINITIONS.items():
        table_name = resolve_table_name(logical_name, prefix=prefix)
        if table_name in existing_tables:
            continue

        dynamodb_client.create_table(
            TableName=table_name,
            AttributeDefinitions=[
                {"AttributeName": definition.partition_key, "AttributeType": "S"},
                {"AttributeName": definition.sort_key, "AttributeType": "S"},
            ],
            KeySchema=[
                {"AttributeName": definition.partition_key, "KeyType": "HASH"},
                {"AttributeName": definition.sort_key, "KeyType": "RANGE"},
            ],
            BillingMode="PAY_PER_REQUEST",
        )
        created_tables.append(table_name)

    return created_tables
