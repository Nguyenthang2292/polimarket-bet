from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest
import respx

from src.execution.clob_client import CLOBClient, CLOBError

CLOB_BASE = "https://clob.polymarket.com"


def make_client(*, dry_run: bool) -> CLOBClient:
    return CLOBClient(
        host=CLOB_BASE,
        chain_id=137,
        private_key="0xabc",
        api_key="k",
        api_secret="secret",
        api_passphrase="p",
        funder_address="0xfunder",
        signature_type=2,
        dry_run=dry_run,
    )


def test_post_signed_order_dry_run() -> None:
    client = make_client(dry_run=True)

    result = asyncio.run(client.post_signed_order({"signature": "0xsig", "feeRateBps": 0}))

    assert result.success is True
    assert result.status == "DRY_RUN"
    assert result.order_id.startswith("dry-run-")


def test_post_signed_order_uses_sdk_client(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    class FakeSDKClient:
        def __init__(self, **kwargs: Any) -> None:
            captured["ctor"] = kwargs

        def post_order(self, order: Any, order_type: str, post_only: bool) -> dict[str, Any]:
            captured["order_payload"] = order.dict()
            captured["order_type"] = order_type
            captured["post_only"] = post_only
            return {
                "orderID": "ord-001",
                "status": "MATCHED",
                "fillPrice": 0.65,
                "fillSize": 100.0,
            }

    monkeypatch.setattr("src.execution.clob_client.SDKClobClient", FakeSDKClient)

    client = make_client(dry_run=False)
    result = asyncio.run(
        client.post_signed_order(
            {
                "signature": "0xsig",
                "feeRateBps": 0,
                "maker": "0xfunder",
            },
        )
    )

    assert result.order_id == "ord-001"
    assert result.fill_price is not None
    assert abs(result.fill_price - 0.65) < 1e-9
    assert captured["ctor"]["host"] == CLOB_BASE
    assert captured["ctor"]["chain_id"] == 137
    assert captured["ctor"]["key"] == "0xabc"
    assert captured["order_payload"]["signature"] == "0xsig"
    assert captured["order_type"] == "GTC"
    assert captured["post_only"] is False


def test_post_signed_order_maps_rejected_status_to_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeSDKClient:
        def __init__(self, **_kwargs: Any) -> None:
            pass

        def post_order(self, order: Any, order_type: str, post_only: bool) -> dict[str, Any]:
            _ = (order, order_type, post_only)
            return {
                "orderID": "ord-002",
                "status": "REJECTED",
                "errorMsg": "post-only would cross",
            }

    monkeypatch.setattr("src.execution.clob_client.SDKClobClient", FakeSDKClient)

    client = make_client(dry_run=False)
    result = asyncio.run(client.post_signed_order({"signature": "0xsig", "feeRateBps": 0}))

    assert result.success is False
    assert result.status == "REJECTED"
    assert "post-only would cross" in (result.error or "")


def test_post_signed_order_maps_unmatched_status_to_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeSDKClient:
        def __init__(self, **_kwargs: Any) -> None:
            pass

        def post_order(self, order: Any, order_type: str, post_only: bool) -> dict[str, Any]:
            _ = (order, order_type, post_only)
            return {
                "orderID": "ord-003",
                "status": "UNMATCHED",
                "errorMsg": "fok did not match immediately",
            }

    monkeypatch.setattr("src.execution.clob_client.SDKClobClient", FakeSDKClient)

    client = make_client(dry_run=False)
    result = asyncio.run(client.post_signed_order({"signature": "0xsig", "feeRateBps": 0}))

    assert result.success is False
    assert result.status == "UNMATCHED"
    assert "fok did not match immediately" in (result.error or "")


def test_post_heartbeat_uses_sdk_client(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    class FakeSDKClient:
        def __init__(self, **_kwargs: Any) -> None:
            pass

        def post_heartbeat(self, heartbeat_id: str) -> dict[str, str]:
            captured["heartbeat_id"] = heartbeat_id
            return {"heartbeat_id": "hb-456"}

    monkeypatch.setattr("src.execution.clob_client.SDKClobClient", FakeSDKClient)

    client = make_client(dry_run=False)
    next_heartbeat_id = asyncio.run(client.post_heartbeat(""))

    assert captured["heartbeat_id"] == ""
    assert next_heartbeat_id == "hb-456"


def test_post_signed_order_rejects_missing_signature() -> None:
    client = make_client(dry_run=False)

    with pytest.raises(CLOBError, match="missing 'signature'"):
        asyncio.run(client.post_signed_order({"feeRateBps": 0}))


def test_post_signed_order_rejects_missing_fee_rate() -> None:
    client = make_client(dry_run=False)

    with pytest.raises(CLOBError, match="feeRateBps"):
        asyncio.run(client.post_signed_order({"signature": "0xsig"}))


def test_cancel_all_dry_run() -> None:
    client = make_client(dry_run=True)

    result = asyncio.run(client.cancel_all())

    assert result.success is True
    assert result.canceled == ["dry-run-order-1"]
    assert result.not_canceled == {}


def test_cancel_all_uses_sdk_client(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeSDKClient:
        def __init__(self, **_kwargs: Any) -> None:
            pass

        def cancel_all(self) -> dict[str, Any]:
            return {
                "canceled": ["ord-1", "ord-2"],
                "not_canceled": {"ord-3": "already matched"},
            }

    monkeypatch.setattr("src.execution.clob_client.SDKClobClient", FakeSDKClient)

    client = make_client(dry_run=False)
    result = asyncio.run(client.cancel_all())

    assert result.success is True
    assert result.canceled == ["ord-1", "ord-2"]
    assert result.not_canceled == {"ord-3": "already matched"}


def test_cancel_all_rejects_invalid_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeSDKClient:
        def __init__(self, **_kwargs: Any) -> None:
            pass

        def cancel_all(self) -> str:
            return "invalid"

    monkeypatch.setattr("src.execution.clob_client.SDKClobClient", FakeSDKClient)

    client = make_client(dry_run=False)
    with pytest.raises(CLOBError, match="cancel_all response invalid"):
        asyncio.run(client.cancel_all())


@respx.mock
def test_get_fee_rate_bps_success() -> None:
    route = respx.get(f"{CLOB_BASE}/fee-rate", params={"token_id": "0xYES"}).mock(
        return_value=httpx.Response(200, json={"feeRateBps": 12}),
    )

    client = make_client(dry_run=False)
    fee = asyncio.run(client.get_fee_rate_bps("0xYES"))

    assert fee == 12
    assert route.called


@respx.mock
def test_get_fee_rate_bps_http_error() -> None:
    respx.get(f"{CLOB_BASE}/fee-rate").mock(
        return_value=httpx.Response(429, text="rate limit"),
    )

    client = make_client(dry_run=False)
    with pytest.raises(CLOBError, match="fee-rate failed"):
        asyncio.run(client.get_fee_rate_bps("0xYES"))


@respx.mock
def test_get_fee_rate_bps_supports_base_fee_key() -> None:
    respx.get(f"{CLOB_BASE}/fee-rate").mock(
        return_value=httpx.Response(200, json={"base_fee": 7}),
    )

    client = make_client(dry_run=False)
    fee = asyncio.run(client.get_fee_rate_bps("0xYES"))

    assert fee == 7
