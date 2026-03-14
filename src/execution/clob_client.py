from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass
import hashlib
import hmac
import json
import time
import uuid

import httpx
import structlog

logger = structlog.get_logger()


class CLOBError(Exception):
    """Raised when CLOB request or payload validation fails."""


@dataclass
class OrderResult:
    order_id: str
    success: bool
    status: str | None = None
    fill_price: float | None = None
    fill_size: float | None = None
    error: str | None = None


class CLOBClient:
    """Thin Polymarket CLOB REST client for posting pre-signed orders.

    This client intentionally does not build/sign EIP-712 order payloads.
    Callers must provide a signed order payload produced by an order builder.
    """

    def __init__(
        self,
        host: str,
        api_key: str,
        api_secret: str,
        api_passphrase: str,
        funder_address: str,
        dry_run: bool = True,
        timeout: float = 10.0,
    ):
        self.host = host.rstrip("/")
        self.api_key = api_key
        self.api_secret = api_secret
        self.api_passphrase = api_passphrase
        self.funder_address = funder_address
        self.dry_run = dry_run
        self.timeout = timeout

    def _secret_bytes(self) -> bytes:
        try:
            return base64.b64decode(self.api_secret, validate=True)
        except (binascii.Error, ValueError):
            return self.api_secret.encode("utf-8")

    def _build_l2_headers(self, method: str, path: str, body: str) -> dict[str, str]:
        ts = str(int(time.time()))
        message = f"{ts}{method.upper()}{path}{body}"
        signature = hmac.new(
            self._secret_bytes(),
            message.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        return {
            "POLY_ADDRESS": self.funder_address,
            "POLY_SIGNATURE": signature,
            "POLY_TIMESTAMP": ts,
            "POLY_API_KEY": self.api_key,
            "POLY_PASSPHRASE": self.api_passphrase,
        }

    async def get_fee_rate_bps(self, token_id: str) -> int:
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.get(
                f"{self.host}/fee-rate",
                params={"token_id": token_id},
            )

        if response.status_code != 200:
            raise CLOBError(
                f"CLOB fee-rate failed {response.status_code}: {response.text[:300]}",
            )

        payload = response.json()
        raw_value = payload.get("feeRateBps", payload.get("fee_rate_bps", 0))
        try:
            return int(raw_value)
        except (TypeError, ValueError) as exc:
            raise CLOBError(f"Invalid fee rate payload: {payload}") from exc

    async def post_signed_order(self, signed_order: dict) -> OrderResult:
        if "signature" not in signed_order:
            raise CLOBError("Signed order payload is required (missing 'signature').")
        if "feeRateBps" not in signed_order:
            raise CLOBError("Signed order must include 'feeRateBps' from /fee-rate.")

        if self.dry_run:
            logger.info("clob.dry_run_order", order=signed_order)
            return OrderResult(
                order_id=f"dry-run-{uuid.uuid4()}",
                success=True,
                status="DRY_RUN",
            )

        body = json.dumps({"order": signed_order}, separators=(",", ":"))
        headers = self._build_l2_headers("POST", "/order", body)
        headers["Content-Type"] = "application/json"

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                f"{self.host}/order",
                content=body,
                headers=headers,
            )

        if response.status_code >= 400:
            raise CLOBError(
                f"CLOB order failed {response.status_code}: {response.text[:300]}",
            )

        payload = response.json()
        order_id = payload.get("orderID") or payload.get("id")
        if not order_id:
            raise CLOBError(f"CLOB order response missing order ID: {payload}")

        return OrderResult(
            order_id=str(order_id),
            success=True,
            status=payload.get("status"),
            fill_price=_optional_float(payload.get("fillPrice")),
            fill_size=_optional_float(payload.get("fillSize")),
        )


def _optional_float(value: object) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
