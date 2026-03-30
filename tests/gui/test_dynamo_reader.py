import boto3
from eth_account import Account
from moto import mock_aws
import pytest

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


def test_get_account_balance_allowance_returns_none_without_credentials() -> None:
    reader = DynamoReader(table_prefix=TABLE_PREFIX, region="ap-southeast-1")
    assert reader.get_account_balance_allowance() is None


def test_get_account_balance_allowance_success(monkeypatch: pytest.MonkeyPatch) -> None:
    class _DummyResponse:
        def __init__(self, status_code: int, payload: dict[str, str]) -> None:
            self.status_code = status_code
            self._payload = payload

        def json(self) -> dict[str, str]:
            return self._payload

    captured: dict[str, object] = {}

    def _fake_get(url: str, *, params: dict[str, str], headers: dict[str, str], timeout: float):  # type: ignore[override]
        captured["url"] = url
        captured["params"] = params
        captured["headers"] = headers
        captured["timeout"] = timeout
        return _DummyResponse(200, {"balance": "123.45", "allowance": "120.00"})

    monkeypatch.setattr("src.gui.models.dynamo_reader.httpx.get", _fake_get)

    reader = DynamoReader(
        table_prefix=TABLE_PREFIX,
        region="ap-southeast-1",
        polymarket_host="https://clob.polymarket.com",
        polymarket_api_key="key",
        polymarket_api_secret="c2VjcmV0",  # "secret" in base64-url
        polymarket_api_passphrase="pass",
        polymarket_funder_address="0xabc",
        polymarket_signature_type=2,
    )
    result = reader.get_account_balance_allowance()
    assert result == {"account_balance": 123.45, "account_allowance": 120.0}
    assert captured["url"] == "https://clob.polymarket.com/balance-allowance"
    assert captured["params"] == {"asset_type": "COLLATERAL", "signature_type": "2"}
    headers = captured["headers"]
    assert isinstance(headers, dict)
    assert "POLY_SIGNATURE" in headers
    assert headers.get("POLY_ADDRESS") == "0xabc"


def test_get_account_balance_allowance_401_sets_retry_cooldown(monkeypatch: pytest.MonkeyPatch) -> None:
    class _DummyResponse:
        def __init__(self, status_code: int) -> None:
            self.status_code = status_code

    call_count = {"value": 0}

    def _fake_get(url: str, *, params: dict[str, str], headers: dict[str, str], timeout: float):  # type: ignore[override]
        call_count["value"] += 1
        return _DummyResponse(401)

    monkeypatch.setattr("src.gui.models.dynamo_reader.httpx.get", _fake_get)

    reader = DynamoReader(
        table_prefix=TABLE_PREFIX,
        region="ap-southeast-1",
        polymarket_host="https://clob.polymarket.com",
        polymarket_api_key="key",
        polymarket_api_secret="c2VjcmV0",
        polymarket_api_passphrase="pass",
        polymarket_funder_address="0xabc",
        polymarket_signature_type=2,
        auth_retry_cooldown_sec=60.0,
    )

    assert reader.get_account_balance_allowance() is None
    assert call_count["value"] == 1
    assert reader.get_account_balance_allowance() is None
    assert call_count["value"] == 1


def test_get_account_balance_allowance_prefers_signer_address(monkeypatch: pytest.MonkeyPatch) -> None:
    class _DummyResponse:
        def __init__(self, status_code: int, payload: dict[str, str]) -> None:
            self.status_code = status_code
            self._payload = payload

        def json(self) -> dict[str, str]:
            return self._payload

    captured_headers: dict[str, str] = {}

    def _fake_get(url: str, *, params: dict[str, str], headers: dict[str, str], timeout: float):  # type: ignore[override]
        captured_headers.update(headers)
        return _DummyResponse(200, {"balance": "1.0", "allowance": "1.0"})

    monkeypatch.setattr("src.gui.models.dynamo_reader.httpx.get", _fake_get)

    private_key = "0x59c6995e998f97a5a0044966f094538f16f7f659b4fbbd8f6a8e2b6a1f5f9f3c"
    expected_address = Account.from_key(private_key).address

    reader = DynamoReader(
        table_prefix=TABLE_PREFIX,
        region="ap-southeast-1",
        polymarket_host="https://clob.polymarket.com",
        polymarket_api_key="key",
        polymarket_api_secret="c2VjcmV0",
        polymarket_api_passphrase="pass",
        polymarket_funder_address="0x0000000000000000000000000000000000000001",
        polymarket_private_key=private_key,
        polymarket_signature_type=2,
    )

    assert reader.get_account_balance_allowance() == {"account_balance": 1.0, "account_allowance": 1.0}
    assert captured_headers.get("POLY_ADDRESS") == expected_address
