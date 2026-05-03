from decimal import Decimal

from moto import mock_aws
from typing import Any, cast

from src.db.engine import (
    ensure_tables_exist,
    get_dynamodb_client,
    get_dynamodb_resource,
    get_table,
    resolve_table_name,
)
from src.db.models import TABLE_DEFINITIONS
from src.db.seed import seed_risk_profiles


@mock_aws
def test_all_tables_created() -> None:
    client = get_dynamodb_client()
    ensure_tables_exist(client=client, prefix="test-bot")
    tables = set(client.list_tables().get("TableNames", []))
    expected = {resolve_table_name(name, prefix="test-bot") for name in TABLE_DEFINITIONS}
    assert expected.issubset(tables)


@mock_aws
def test_table_key_schema() -> None:
    client = get_dynamodb_client()
    ensure_tables_exist(client=client, prefix="test-bot")

    table_name = resolve_table_name("market_snapshots", prefix="test-bot")
    client_any = cast(Any, client)
    table_desc = client_any.describe_table(TableName=table_name)["Table"]
    key_schema = {entry["AttributeName"]: entry["KeyType"] for entry in table_desc["KeySchema"]}
    assert key_schema == {"pk": "HASH", "sk": "RANGE"}


@mock_aws
def test_seed_risk_profiles_idempotent() -> None:
    client = get_dynamodb_client()
    resource = get_dynamodb_resource()
    ensure_tables_exist(client=client, prefix="test-bot")
    table = get_table("risk_profile_configs", resource=resource, prefix="test-bot")

    seed_risk_profiles(table=table)
    seed_risk_profiles(table=table)

    items = table.scan()["Items"]
    assert len(items) == 3
    assert {item["sk"] for item in items} == {"light", "balanced", "aggressive"}


@mock_aws
def test_seed_risk_profiles_force_overwrites_stale_value() -> None:
    client = get_dynamodb_client()
    resource = get_dynamodb_resource()
    ensure_tables_exist(client=client, prefix="test-bot")
    table = get_table("risk_profile_configs", resource=resource, prefix="test-bot")

    seed_risk_profiles(table=table)

    # Simulate stale DynamoDB record (old 7% value)
    table.update_item(
        Key={"pk": "RISK_PROFILE", "sk": "aggressive"},
        UpdateExpression="SET max_stake_trade_pct = :v",
        ExpressionAttributeValues={":v": Decimal("7.0")},
    )
    stale = table.get_item(Key={"pk": "RISK_PROFILE", "sk": "aggressive"})["Item"]
    assert float(stale["max_stake_trade_pct"]) == 7.0

    # Normal seed does NOT overwrite existing record
    seed_risk_profiles(table=table)
    unchanged = table.get_item(Key={"pk": "RISK_PROFILE", "sk": "aggressive"})["Item"]
    assert float(unchanged["max_stake_trade_pct"]) == 7.0

    # force=True overwrites with canonical 30%
    seed_risk_profiles(table=table, force=True)
    updated = table.get_item(Key={"pk": "RISK_PROFILE", "sk": "aggressive"})["Item"]
    assert float(updated["max_stake_trade_pct"]) == 30.0
