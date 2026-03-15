from __future__ import annotations

import json

import httpx
import pytest
import respx

from src.execution.clob_client import CLOBClient, CLOBError

CLOB_BASE = "https://clob.polymarket.com"


def make_client(*, dry_run: bool) -> CLOBClient:
    return CLOBClient(
        host=CLOB_BASE,
        api_key="k",
        api_secret="secret",
        api_passphrase="p",
        funder_address="0xfunder",
        dry_run=dry_run,
    )


@pytest.mark.asyncio
async def test_post_signed_order_dry_run() -> None:
    client = make_client(dry_run=True)

    result = await client.post_signed_order({"signature": "0xsig", "feeRateBps": 0})

    assert result.success is True
    assert result.status == "DRY_RUN"
    assert result.order_id.startswith("dry-run-")


@respx.mock
@pytest.mark.asyncio
async def test_post_signed_order_includes_l2_headers() -> None:
    route = respx.post(f"{CLOB_BASE}/order").mock(
        return_value=httpx.Response(
            200,
            json={
                "orderID": "ord-001",
                "status": "MATCHED",
                "fillPrice": 0.65,
                "fillSize": 100.0,
            },
        ),
    )

    client = make_client(dry_run=False)
    result = await client.post_signed_order(
        {
            "signature": "0xsig",
            "feeRateBps": 0,
            "maker": "0xfunder",
        },
    )

    assert result.order_id == "ord-001"
    assert result.fill_price == pytest.approx(0.65)
    assert route.called

    request = route.calls[0].request
    assert request.headers["POLY_ADDRESS"] == "0xfunder"
    assert request.headers["POLY_API_KEY"] == "k"
    assert request.headers["POLY_PASSPHRASE"] == "p"
    assert "POLY_SIGNATURE" in request.headers
    assert "POLY_TIMESTAMP" in request.headers

    payload = json.loads(request.content.decode("utf-8"))
    assert payload["order"]["signature"] == "0xsig"
    assert payload["order"]["feeRateBps"] == 0
    assert payload["owner"] == "k"
    assert payload["orderType"] == "GTC"
    assert payload["postOnly"] is False


@pytest.mark.asyncio
async def test_post_signed_order_rejects_missing_signature() -> None:
    client = make_client(dry_run=False)

    with pytest.raises(CLOBError, match="missing 'signature'"):
        await client.post_signed_order({"feeRateBps": 0})


@pytest.mark.asyncio
async def test_post_signed_order_rejects_missing_fee_rate() -> None:
    client = make_client(dry_run=False)

    with pytest.raises(CLOBError, match="feeRateBps"):
        await client.post_signed_order({"signature": "0xsig"})


@respx.mock
@pytest.mark.asyncio
async def test_get_fee_rate_bps_success() -> None:
    route = respx.get(f"{CLOB_BASE}/fee-rate").mock(
        return_value=httpx.Response(200, json={"feeRateBps": 12}),
    )

    client = make_client(dry_run=False)
    fee = await client.get_fee_rate_bps("0xYES")

    assert fee == 12
    assert route.called
    request = route.calls[0].request
    assert request.url.params.get("token_id") == "0xYES"


@respx.mock
@pytest.mark.asyncio
async def test_get_fee_rate_bps_http_error() -> None:
    respx.get(f"{CLOB_BASE}/fee-rate").mock(
        return_value=httpx.Response(429, text="rate limit"),
    )

    client = make_client(dry_run=False)
    with pytest.raises(CLOBError, match="fee-rate failed"):
        await client.get_fee_rate_bps("0xYES")


@respx.mock
@pytest.mark.asyncio
async def test_get_fee_rate_bps_supports_base_fee_key() -> None:
    respx.get(f"{CLOB_BASE}/fee-rate").mock(
        return_value=httpx.Response(200, json={"base_fee": 7}),
    )

    client = make_client(dry_run=False)
    fee = await client.get_fee_rate_bps("0xYES")

    assert fee == 7
