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

    result = asyncio.run(client.post_signed_order({"signature": "0xsig"}))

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
            captured["has_timestamp"] = hasattr(order, "timestamp")
            captured["timestamp"] = getattr(order, "timestamp", None)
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
                "maker": "0xfunder",
                "timestamp": "1713398400000",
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
    assert captured["has_timestamp"] is True
    assert captured["timestamp"] == "1713398400000"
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
    result = asyncio.run(client.post_signed_order({"signature": "0xsig"}))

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
    result = asyncio.run(client.post_signed_order({"signature": "0xsig"}))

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
        asyncio.run(client.post_signed_order({}))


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


def test_sdk_cancel_order_prefers_cancel_order_method() -> None:
    client = make_client(dry_run=False)

    class FakeSDKClient:
        def __init__(self) -> None:
            self.calls: list[tuple[str, str]] = []

        def cancel_order(self, order_id: str) -> dict[str, Any]:
            self.calls.append(("cancel_order", order_id))
            return {"canceled": [order_id]}

    sdk_client = FakeSDKClient()
    payload = client._sdk_cancel_order(sdk_client, "ord-1")

    assert payload == {"canceled": ["ord-1"]}
    assert sdk_client.calls == [("cancel_order", "ord-1")]


def test_sdk_cancel_order_falls_back_to_legacy_cancel_method() -> None:
    client = make_client(dry_run=False)

    class FakeSDKClient:
        def __init__(self) -> None:
            self.calls: list[tuple[str, str]] = []

        def cancel(self, order_id: str) -> dict[str, Any]:
            self.calls.append(("cancel", order_id))
            return {"canceled": [order_id]}

    sdk_client = FakeSDKClient()
    payload = client._sdk_cancel_order(sdk_client, "ord-2")

    assert payload == {"canceled": ["ord-2"]}
    assert sdk_client.calls == [("cancel", "ord-2")]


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


@respx.mock
def test_get_open_order_ids_for_token_fetches_live_orders() -> None:
    route = respx.get(f"{CLOB_BASE}/data/orders", params={"asset_id": "token-1", "status": "LIVE"}).mock(
        return_value=httpx.Response(
            200,
            json={
                "data": [
                    {"id": "ord-1"},
                    {"orderID": "ord-2"},
                    {"order_id": "ord-3"},
                    {"id": ""},
                    {"other": "ignored"},
                ],
            },
        ),
    )

    client = make_client(dry_run=False)
    order_ids = asyncio.run(client.get_open_order_ids_for_token("token-1"))

    assert order_ids == ["ord-1", "ord-2", "ord-3"]
    assert route.called


def test_get_open_order_ids_for_token_dry_run_skips_http() -> None:
    client = make_client(dry_run=True)

    order_ids = asyncio.run(client.get_open_order_ids_for_token("token-1"))

    assert order_ids == []


def test_cancel_open_orders_for_token_continues_after_single_cancel_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    client = make_client(dry_run=False)
    canceled: list[str] = []

    async def fake_get_open_order_ids_for_token(token_id: str) -> list[str]:
        assert token_id == "token-1"
        return ["ord-1", "ord-2", "ord-3"]

    async def fake_cancel_order(order_id: str) -> bool:
        if order_id == "ord-2":
            raise CLOBError("cancel rejected")
        canceled.append(order_id)
        return True

    monkeypatch.setattr(client, "get_open_order_ids_for_token", fake_get_open_order_ids_for_token)
    monkeypatch.setattr(client, "cancel_order", fake_cancel_order)

    canceled_count = asyncio.run(client.cancel_open_orders_for_token("token-1"))

    assert canceled_count == 2
    assert canceled == ["ord-1", "ord-3"]


# ── V2 Migration Tests ──────────────────────────────────────────

def test_post_signed_order_v2_accepts_order_without_fee_rate_bps() -> None:
    """V2: feeRateBps removed from order struct — must not be required."""
    client = make_client(dry_run=True)

    # V2 order has no feeRateBps field
    result = asyncio.run(client.post_signed_order({"signature": "0xsig"}))

    assert result.success is True
    assert result.status == "DRY_RUN"


def test_sdk_client_constructor_passes_chain_id_to_v2_sdk(monkeypatch: pytest.MonkeyPatch) -> None:
    """V2 SDK constructor: verify chain_id kwarg is passed correctly."""
    captured: dict[str, Any] = {}

    class FakeSDKClientV2:
        def __init__(self, **kwargs: Any) -> None:
            captured["ctor"] = kwargs

        def post_order(self, order: Any, order_type: str, post_only: bool) -> dict[str, Any]:
            return {"orderID": "v2-ord-001", "status": "LIVE"}

    monkeypatch.setattr("src.execution.clob_client.SDKClobClient", FakeSDKClientV2)

    client = make_client(dry_run=False)
    asyncio.run(
        client.post_signed_order({"signature": "0xsig"})
    )

    assert captured["ctor"]["host"] == CLOB_BASE
    assert captured["ctor"]["chain_id"] == 137


def test_idempotency_key_is_set_in_headers(monkeypatch: pytest.MonkeyPatch) -> None:
    """V2: idempotency key must still be forwarded; builder HMAC headers should not appear."""
    captured_headers: dict[str, str] = {}
    captured_body: dict[str, Any] = {}

    class FakeSDKClientV2:
        def __init__(self, **kwargs: Any) -> None:
            self.creds = type("C", (), {"api_key": "k"})()
            self.signer = object()

        def assert_level_2_auth(self) -> None:
            pass

    def fake_create_level_2_headers(signer: Any, creds: Any, request_args: Any) -> dict[str, str]:
        captured_body.update(request_args.body)
        return {"Authorization": "HMAC abc123"}

    def fake_order_to_json_v2(
        order: Any,
        owner: str,
        order_type: str,
        post_only: bool,
        defer_exec: bool,
    ) -> dict[str, Any]:
        return {
            "order": {
                "signature": order.signature,
                "timestamp": order.timestamp,
                "builder": order.builder,
            },
            "owner": owner,
            "orderType": order_type,
            "postOnly": post_only,
            "deferExec": defer_exec,
        }

    monkeypatch.setattr("src.execution.clob_client.SDKClobClient", FakeSDKClientV2)
    monkeypatch.setattr("src.execution.clob_client.pyclob_client_module.order_to_json_v2", fake_order_to_json_v2)
    monkeypatch.setattr("src.execution.clob_client.pyclob_client_module.create_level_2_headers", fake_create_level_2_headers)
    monkeypatch.setattr("src.execution.clob_client.pyclob_client_module.RequestArgs", lambda **kw: type("R", (), kw)())
    monkeypatch.setattr("src.execution.clob_client.pyclob_client_module.POST_ORDER", "/order")
    monkeypatch.setattr("src.execution.clob_client.CLOBClient._post_raw_order", lambda self, h, b: (captured_headers.update(h) or {"orderID": "idem-ord-001", "status": "LIVE"}))  # type: ignore

    client = make_client(dry_run=False)
    asyncio.run(
        client.post_signed_order(
            {
                "signature": "0xsig",
                "timestamp": "1713398400000",
                "builder": "0x" + "0" * 64,
            },
            idempotency_key="test-idem-key-123",
        )
    )

    assert captured_headers.get("Idempotency-Key") == "test-idem-key-123"
    assert captured_body["order"]["timestamp"] == "1713398400000"
    # V2: no POLY_BUILDER headers
    assert not any(k.upper().startswith("POLY_BUILDER") for k in captured_headers)
