from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass
import hashlib
import hmac
import json
import time
from typing import Any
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
        # Polymarket API secrets are base64-url encoded in SDK flows.
        # Accept both padded and unpadded forms for robustness.
        padded_secret = self.api_secret + ("=" * (-len(self.api_secret) % 4))
        try:
            return base64.urlsafe_b64decode(padded_secret)
        except (binascii.Error, ValueError):
            return self.api_secret.encode("utf-8")

    def _build_l2_headers(
        self,
        method: str,
        path: str,
        body: str,
        poly_address: str,
    ) -> dict[str, str]:
        ts = str(int(time.time()))
        message = f"{ts}{method.upper()}{path}{body}"
        digest = hmac.new(
            self._secret_bytes(),
            message.encode("utf-8"),
            hashlib.sha256,
        ).digest()
        signature = base64.urlsafe_b64encode(digest).decode("utf-8")
        return {
            "POLY_ADDRESS": poly_address,
            "POLY_SIGNATURE": signature,
            "POLY_TIMESTAMP": ts,
            "POLY_API_KEY": self.api_key,
            "POLY_PASSPHRASE": self.api_passphrase,
        }

    def _resolve_poly_address(self, signed_order: dict[str, Any]) -> str:
        # Prefer signer as documented, fallback to maker for compatibility
        # with payload variants, then configured funder address as a last resort.
        signer = signed_order.get("signer")
        if isinstance(signer, str) and signer.strip():
            return signer

        maker = signed_order.get("maker")
        if isinstance(maker, str) and maker.strip():
            return maker

        logger.warning(
            "clob.missing_signer_and_maker_in_order",
            fallback_poly_address=self.funder_address,
        )
        return self.funder_address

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
        raw_value = payload.get(
            "feeRateBps",
            payload.get("fee_rate_bps", payload.get("base_fee", 0)),
        )
        try:
            return int(raw_value)
        except (TypeError, ValueError) as exc:
            raise CLOBError(f"Invalid fee rate payload: {payload}") from exc

    async def post_signed_order(
        self,
        signed_order: dict[str, Any],
        order_type: str = "GTC",
        post_only: bool = False,
    ) -> OrderResult:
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

        body = json.dumps(
            {
                "order": signed_order,
                "owner": self.api_key,
                "orderType": order_type,
                "postOnly": post_only,
            },
            separators=(",", ":"),
        )
        headers = self._build_l2_headers(
            "POST",
            "/order",
            body,
            poly_address=self._resolve_poly_address(signed_order),
        )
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

    # JSON payload values are `object`-typed; only pass float-compatible
    # primitives to `float()` to keep static typing strict.
    if isinstance(value, bool):
        return None

    if isinstance(value, (int, float, str, bytes, bytearray)):
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    return None
