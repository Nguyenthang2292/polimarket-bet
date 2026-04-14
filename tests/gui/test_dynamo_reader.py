import boto3
from eth_account import Account
from moto import mock_aws
import pytest
from typing import Any, cast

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
    table = cast(Any, dynamodb).Table(f"{TABLE_PREFIX}-positions")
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
    table = cast(Any, dynamodb).Table(f"{TABLE_PREFIX}-martingale_sessions")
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
        # Polymarket CLOB API returns balance/allowance in micro-USDC (6 decimals).
        # 123.45 USDC = 123_450_000 micro-USDC; 120.00 USDC = 120_000_000 micro-USDC.
        return _DummyResponse(200, {"balance": "123450000", "allowance": "120000000"})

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
        # Polymarket CLOB API returns in micro-USDC; 1.0 USDC = 1_000_000 micro-USDC.
        return _DummyResponse(200, {"balance": "1000000", "allowance": "1000000"})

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

    result = reader.get_account_balance_allowance()
    assert result is not None
    assert abs(result["account_balance"] - 1.0) < 1e-9
    assert abs(result["account_allowance"] - 1.0) < 1e-9
    assert captured_headers.get("POLY_ADDRESS") == expected_address


def test_get_onchain_usdc_balance_returns_zero_on_non_200(monkeypatch: pytest.MonkeyPatch) -> None:
    class _DummyResponse:
        status_code = 401
        text = "Unauthorized"

        def json(self) -> dict[str, str]:
            raise ValueError("not json")

    call_count = {"value": 0}

    def _fake_post(url: str, *, json: dict[str, object], timeout: float):  # type: ignore[override]
        call_count["value"] += 1
        return _DummyResponse()

    monkeypatch.setattr("src.gui.models.dynamo_reader.httpx.post", _fake_post)

    reader = DynamoReader(
        table_prefix=TABLE_PREFIX,
        region="ap-southeast-1",
        polygon_rpc_url="https://polygon-rpc.com",
    )
    reader._last_onchain_query_ts = 0.0

    assert reader._get_onchain_usdc_balance("0xabc123") == 0.0
    assert call_count["value"] == 2


def test_get_onchain_usdc_balance_falls_back_and_promotes_healthy_rpc(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _DummyResponse:
        status_code = 200

        @staticmethod
        def json() -> dict[str, str]:
            return {"result": "0xf4240"}  # 1,000,000 raw = 1.0 USDC

    call_order: list[str] = []

    def _fake_post(url: str, *, json: dict[str, object], timeout: float):  # type: ignore[override]
        call_order.append(url)
        if url == "https://rpc.bad":
            raise OSError("[Errno 11001] getaddrinfo failed")
        return _DummyResponse()

    monkeypatch.setattr("src.gui.models.dynamo_reader.httpx.post", _fake_post)

    reader = DynamoReader(
        table_prefix=TABLE_PREFIX,
        region="ap-southeast-1",
        polygon_rpc_url="https://rpc.bad,https://rpc.good",
    )
    reader._last_onchain_query_ts = 0.0

    assert reader._get_onchain_usdc_balance("0xabc123") == 2.0
    assert call_order == [
        "https://rpc.bad",
        "https://rpc.good",
        "https://rpc.good",
    ]


def test_get_onchain_usdc_balance_skipped_when_rpc_url_empty() -> None:
    reader = DynamoReader(
        table_prefix=TABLE_PREFIX,
        region="ap-southeast-1",
        polygon_rpc_url="",
    )
    reader._last_onchain_query_ts = 0.0

    assert reader._get_onchain_usdc_balance("0xabc123") is None
