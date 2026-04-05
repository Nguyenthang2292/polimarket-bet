from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any
import uuid

import httpx
from py_clob_client.client import ClobClient as SDKClobClient
from py_clob_client.clob_types import ApiCreds
import structlog

from src.execution.cancel_models import CancelAllResult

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
        chain_id: int,
        private_key: str,
        api_key: str,
        api_secret: str,
        api_passphrase: str,
        funder_address: str,
        signature_type: int,
        dry_run: bool = True,
        timeout: float = 10.0,
    ):
        self.host = host.rstrip("/")
        self.chain_id = chain_id
        self.private_key = private_key
        self.api_key = api_key
        self.api_secret = api_secret
        self.api_passphrase = api_passphrase
        self.funder_address = funder_address
        self.signature_type = signature_type
        self.dry_run = dry_run
        self.timeout = timeout

    def _sdk_client(self) -> SDKClobClient:
        creds = ApiCreds(
            api_key=self.api_key,
            api_secret=self.api_secret,
            api_passphrase=self.api_passphrase,
        )
        return SDKClobClient(
            host=self.host,
            chain_id=self.chain_id,
            key=self.private_key,
            creds=creds,
            signature_type=self.signature_type,
            funder=self.funder_address,
        )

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

        sdk_order = _SignedOrderPayload(order=signed_order)
        sdk_client = self._sdk_client()
        try:
            payload = await asyncio.to_thread(
                sdk_client.post_order,
                sdk_order,
                order_type,
                post_only,
            )
        except Exception as exc:
            raise CLOBError(f"CLOB order failed: {exc}") from exc

        if not isinstance(payload, dict):
            raise CLOBError(f"CLOB order response is invalid: {payload!r}")

        order_id = payload.get("orderID") or payload.get("id")
        if not order_id:
            raise CLOBError(f"CLOB order response missing order ID: {payload}")

        status = _normalize_status(payload.get("status"))
        error_message = _extract_error_message(payload)
        success = _is_success_status(status)
        if not success and not error_message:
            error_message = f"order returned non-live status: {status or 'UNKNOWN'}"

        return OrderResult(
            order_id=str(order_id),
            success=success,
            status=status,
            fill_price=_optional_float(payload.get("fillPrice")),
            fill_size=_optional_float(payload.get("fillSize")),
            error=error_message,
        )

    async def post_heartbeat(self, heartbeat_id: str | None = None) -> str | None:
        if self.dry_run:
            return None

        sdk_client = self._sdk_client()
        try:
            payload = await asyncio.to_thread(sdk_client.post_heartbeat, heartbeat_id or "")
        except Exception as exc:
            raise CLOBError(f"CLOB heartbeat failed: {exc}") from exc

        if payload is None:
            return None
        if not isinstance(payload, dict):
            raise CLOBError(f"CLOB heartbeat response is invalid: {payload!r}")

        raw_heartbeat_id = payload.get("heartbeat_id") or payload.get("heartbeatId") or payload.get("id")
        if raw_heartbeat_id is None:
            return None
        heartbeat_value = str(raw_heartbeat_id).strip()
        return heartbeat_value or None

    async def cancel_all(self) -> CancelAllResult:
        """Cancel all open orders through CLOB /cancel-all."""
        if self.dry_run:
            logger.info("clob.dry_run_cancel_all")
            return CancelAllResult(canceled=["dry-run-order-1"], not_canceled={}, success=True)

        sdk_client = self._sdk_client()
        try:
            payload = await asyncio.to_thread(sdk_client.cancel_all)
        except Exception as exc:
            raise CLOBError(f"CLOB cancel_all failed: {exc}") from exc

        if not isinstance(payload, dict):
            raise CLOBError(f"CLOB cancel_all response invalid: {payload!r}")

        raw_canceled = payload.get("canceled") or []
        raw_not_canceled = payload.get("not_canceled") or {}
        if not isinstance(raw_canceled, list):
            raw_canceled = [raw_canceled]

        canceled = [str(item) for item in raw_canceled if item is not None]
        if isinstance(raw_not_canceled, list):
            not_canceled = {str(index): str(value) for index, value in enumerate(raw_not_canceled)}
        elif isinstance(raw_not_canceled, dict):
            not_canceled = {str(key): str(value) for key, value in raw_not_canceled.items()}
        else:
            not_canceled = {"unknown": str(raw_not_canceled)}

        return CancelAllResult(
            canceled=canceled,
            not_canceled=not_canceled,
            success=True,
        )


@dataclass(frozen=True)
class _SignedOrderPayload:
    order: dict[str, Any]

    def dict(self) -> dict[str, Any]:
        return dict(self.order)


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


_SUCCESS_STATUSES = {"LIVE", "MATCHED", "MINED", "DELAYED", "UNMATCHED"}


def _normalize_status(value: object) -> str | None:
    if value is None:
        return None
    status = str(value).strip().upper()
    return status or None


def _extract_error_message(payload: dict[str, Any]) -> str | None:
    for key in ("error", "errorMsg", "error_message", "message", "detail"):
        value = payload.get(key)
        if value is None:
            continue
        text = str(value).strip()
        if text:
            return text
    return None


def _is_success_status(status: str | None) -> bool:
    if status is None:
        return True
    return status in _SUCCESS_STATUSES
