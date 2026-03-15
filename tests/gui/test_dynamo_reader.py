import boto3
from moto import mock_aws

from src.gui.models.dynamo_reader import DynamoReader


TABLE_PREFIX = "test-bot"


def _create_table(dynamodb, name: str) -> None:
    dynamodb.create_table(
        TableName=name,
        KeySchema=[
            {"AttributeName": "pk", "KeyType": "HASH"},
            {"AttributeName": "sk", "KeyType": "RANGE"},
        ],
        AttributeDefinitions=[
            {"AttributeName": "pk", "AttributeType": "S"},
            {"AttributeName": "sk", "AttributeType": "S"},
        ],
        BillingMode="PAY_PER_REQUEST",
    )


@mock_aws
def test_get_open_positions_empty() -> None:
    dynamodb = boto3.resource("dynamodb", region_name="ap-southeast-1")
    _create_table(dynamodb, f"{TABLE_PREFIX}-positions")
    reader = DynamoReader(table_prefix=TABLE_PREFIX, region="ap-southeast-1")
    assert reader.get_open_positions() == []


@mock_aws
def test_get_open_positions_returns_open_only() -> None:
    dynamodb = boto3.resource("dynamodb", region_name="ap-southeast-1")
    _create_table(dynamodb, f"{TABLE_PREFIX}-positions")
    table = dynamodb.Table(f"{TABLE_PREFIX}-positions")
    table.put_item(
        Item={
            "pk": "POS#1",
            "sk": "POS",
            "state": "OPEN",
            "market_id": "MKT-1",
            "pnl_unrealized": "1.5",
        }
    )
    table.put_item(
        Item={
            "pk": "POS#2",
            "sk": "POS",
            "state": "CLOSED",
            "market_id": "MKT-2",
            "pnl_unrealized": "-2.0",
        }
    )
    reader = DynamoReader(table_prefix=TABLE_PREFIX, region="ap-southeast-1")
    positions = reader.get_open_positions()
    assert len(positions) == 1
    assert positions[0]["market_id"] == "MKT-1"


@mock_aws
def test_get_active_martingale_session_none() -> None:
    dynamodb = boto3.resource("dynamodb", region_name="ap-southeast-1")
    _create_table(dynamodb, f"{TABLE_PREFIX}-martingale_sessions")
    reader = DynamoReader(table_prefix=TABLE_PREFIX, region="ap-southeast-1")
    assert reader.get_active_martingale_session() is None


@mock_aws
def test_get_active_martingale_session_returns_active() -> None:
    dynamodb = boto3.resource("dynamodb", region_name="ap-southeast-1")
    _create_table(dynamodb, f"{TABLE_PREFIX}-martingale_sessions")
    table = dynamodb.Table(f"{TABLE_PREFIX}-martingale_sessions")
    table.put_item(
        Item={
            "pk": "SESSION#1",
            "sk": "SESSION",
            "status": "ACTIVE",
            "step": 2,
            "max_steps": 5,
        }
    )
    table.put_item(
        Item={
            "pk": "SESSION#2",
            "sk": "SESSION",
            "status": "COMPLETED",
            "step": 5,
            "max_steps": 5,
        }
    )
    reader = DynamoReader(table_prefix=TABLE_PREFIX, region="ap-southeast-1")
    session = reader.get_active_martingale_session()
    assert session is not None
    assert session["step"] == 2