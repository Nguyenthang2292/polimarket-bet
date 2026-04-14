from __future__ import annotations

import asyncio
from dataclasses import dataclass
import json
from typing import Any, Callable, cast
import uuid

import httpx
from py_clob_client.client import ClobClient as SDKClobClient  # pyright: ignore[reportMissingTypeStubs]
from py_clob_client import client as pyclob_client_module  # pyright: ignore[reportMissingTypeStubs]
from py_clob_client.clob_types import ApiCreds  # pyright: ignore[reportMissingTypeStubs]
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
        dry_run: bool = False,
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
        idempotency_key: str | None = None,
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
            if idempotency_key:
                payload_obj = await asyncio.to_thread(
                    self._post_order_with_idempotency,
                    sdk_client,
                    sdk_order,
                    order_type,
                    post_only,
                    idempotency_key,
                )
            else:
                post_order_fn = cast(
                    Callable[[SDKClobClient, _SignedOrderPayload, str, bool], dict[str, Any]],
                    self._sdk_post_order,
                )
                payload_obj = await asyncio.to_thread(
                    post_order_fn,
                    sdk_client,
                    sdk_order,
                    order_type,
                    post_only,
                )
        except Exception as exc:
            raise CLOBError(f"CLOB order failed: {exc}") from exc

        payload = _coerce_payload_dict(payload_obj, context="order")
        return self._parse_order_payload(payload)

    async def get_order(self, order_id: str) -> OrderResult:
        order_value = str(order_id or "").strip()
        if not order_value:
            raise CLOBError("order_id is required")
        if self.dry_run:
            return OrderResult(order_id=order_value, success=True, status="DRY_RUN")

        sdk_client = self._sdk_client()
        try:
            payload_obj = await asyncio.to_thread(self._sdk_get_order, sdk_client, order_value)
        except Exception as exc:
            raise CLOBError(f"CLOB get_order failed: {exc}") from exc

        payload = _coerce_payload_dict(payload_obj, context="get_order")
        return self._parse_order_payload(payload)

    async def cancel_order(self, order_id: str) -> bool:
        order_value = str(order_id or "").strip()
        if not order_value:
            return False
        if self.dry_run:
            logger.info("clob.dry_run_cancel_order", order_id=order_value)
            return True

        sdk_client = self._sdk_client()
        try:
            payload_obj = await asyncio.to_thread(self._sdk_cancel_order, sdk_client, order_value)
        except Exception as exc:
            raise CLOBError(f"CLOB cancel failed: {exc}") from exc

        payload = _coerce_payload_dict(payload_obj, context="cancel")

        canceled = payload.get("canceled")
        if isinstance(canceled, list):
            canceled_items = cast(list[object], canceled)
            return order_value in {str(item) for item in canceled_items if item is not None}
        if isinstance(canceled, str):
            return canceled.strip() == order_value

        not_canceled = payload.get("not_canceled")
        if isinstance(not_canceled, dict):
            not_canceled_dict = cast(dict[object, object], not_canceled)
            return order_value not in {str(key) for key in not_canceled_dict.keys()}
        return False

    async def post_heartbeat(self, heartbeat_id: str | None = None) -> str | None:
        if self.dry_run:
            return None

        sdk_client = self._sdk_client()
        try:
            payload_obj = await asyncio.to_thread(
                self._sdk_post_heartbeat,
                sdk_client,
                heartbeat_id or "",
            )
        except Exception as exc:
            raise CLOBError(f"CLOB heartbeat failed: {exc}") from exc

        if payload_obj is None:
            return None
        payload = _coerce_payload_dict(payload_obj, context="heartbeat")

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
            payload_obj = await asyncio.to_thread(self._sdk_cancel_all, sdk_client)
        except Exception as exc:
            raise CLOBError(f"CLOB cancel_all failed: {exc}") from exc

        payload = _coerce_payload_dict(payload_obj, context="cancel_all")

        raw_canceled_obj = payload.get("canceled")
        raw_not_canceled_obj = payload.get("not_canceled")

        raw_canceled: list[object]
        if isinstance(raw_canceled_obj, list):
            raw_canceled = cast(list[object], raw_canceled_obj)
        elif raw_canceled_obj is None:
            raw_canceled = []
        else:
            raw_canceled = [raw_canceled_obj]

        canceled = [str(item) for item in raw_canceled if item is not None]
        if isinstance(raw_not_canceled_obj, list):
            raw_not_canceled_list = cast(list[object], raw_not_canceled_obj)
            not_canceled = {str(index): str(value) for index, value in enumerate(raw_not_canceled_list)}
        elif isinstance(raw_not_canceled_obj, dict):
            raw_not_canceled = cast(dict[object, object], raw_not_canceled_obj)
            not_canceled = {str(key): str(value) for key, value in raw_not_canceled.items()}
        else:
            not_canceled = {"unknown": str(raw_not_canceled_obj)}

        return CancelAllResult(
            canceled=canceled,
            not_canceled=not_canceled,
            success=True,
        )

    def _post_order_with_idempotency(
        self,
        sdk_client: SDKClobClient,
        sdk_order: _SignedOrderPayload,
        order_type: str,
        post_only: bool,
        idempotency_key: str,
    ) -> dict[str, Any]:
        sdk_client.assert_level_2_auth()
        order_to_json = cast(
            Callable[[Any, str, str, bool], dict[str, Any]],
            getattr(pyclob_client_module, "order_to_json"),
        )
        body = order_to_json(
            sdk_order,
            sdk_client.creds.api_key,
            order_type,
            post_only,
        )
        request_args = pyclob_client_module.RequestArgs(
            method="POST",
            request_path=pyclob_client_module.POST_ORDER,
            body=body,
            serialized_body=json.dumps(body, separators=(",", ":"), ensure_ascii=False),
        )
        serialized_body = request_args.serialized_body
        if not isinstance(serialized_body, str):
            raise CLOBError("CLOB order request body is invalid")

        signer = getattr(sdk_client, "signer", None)
        if signer is None:
            raise CLOBError("CLOB signer is unavailable")

        create_level_2_headers = cast(
            Callable[[Any, ApiCreds, Any], dict[str, str]],
            pyclob_client_module.create_level_2_headers,
        )
        headers = create_level_2_headers(
            signer,
            sdk_client.creds,
            request_args,
        )
        headers["Idempotency-Key"] = idempotency_key
        headers["X-Idempotency-Key"] = idempotency_key

        can_builder_auth = cast(Callable[[], bool] | None, getattr(sdk_client, "can_builder_auth", None))
        generate_builder_headers = cast(
            Callable[[Any, dict[str, str]], object] | None,
            getattr(sdk_client, "_generate_builder_headers", None),
        )
        if callable(can_builder_auth) and can_builder_auth() and callable(generate_builder_headers):
            builder_headers_obj = generate_builder_headers(request_args, headers)
            if isinstance(builder_headers_obj, dict):
                builder_headers_raw = cast(dict[object, object], builder_headers_obj)
                builder_headers = {str(key): str(value) for key, value in builder_headers_raw.items()}
                builder_headers["Idempotency-Key"] = idempotency_key
                builder_headers["X-Idempotency-Key"] = idempotency_key
                payload = self._post_raw_order(builder_headers, serialized_body)
                if payload:
                    return payload

        return self._post_raw_order(headers, serialized_body)

    def _post_raw_order(self, headers: dict[str, str], serialized_body: str) -> dict[str, Any]:
        post_fn = cast(Callable[..., object], getattr(pyclob_client_module, "post"))
        payload_obj = post_fn(
            f"{self.host}{pyclob_client_module.POST_ORDER}",
            headers=headers,
            data=serialized_body,
        )
        return _coerce_payload_dict(payload_obj, context="order")

    def _sdk_post_order(
        self,
        sdk_client: SDKClobClient,
        sdk_order: _SignedOrderPayload,
        order_type: str,
        post_only: bool,
    ) -> dict[str, Any]:
        post_order = cast(Callable[[Any, str, bool], object], getattr(sdk_client, "post_order"))
        payload_obj = post_order(sdk_order, order_type, post_only)
        return _coerce_payload_dict(payload_obj, context="order")

    def _sdk_get_order(self, sdk_client: SDKClobClient, order_id: str) -> object:
        get_order = cast(Callable[[str], object], getattr(sdk_client, "get_order"))
        return get_order(order_id)

    def _sdk_cancel_order(self, sdk_client: SDKClobClient, order_id: str) -> object:
        cancel = cast(Callable[[str], object], getattr(sdk_client, "cancel"))
        return cancel(order_id)

    def _sdk_post_heartbeat(self, sdk_client: SDKClobClient, heartbeat_id: str) -> object:
        post_heartbeat = cast(Callable[[str], object], getattr(sdk_client, "post_heartbeat"))
        return post_heartbeat(heartbeat_id)

    def _sdk_cancel_all(self, sdk_client: SDKClobClient) -> object:
        cancel_all = cast(Callable[[], object], getattr(sdk_client, "cancel_all"))
        return cancel_all()

    def _parse_order_payload(self, payload: dict[str, Any]) -> OrderResult:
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
            fill_price=_optional_float(payload.get("fillPrice") or payload.get("avgPrice")),
            fill_size=_optional_float(
                payload.get("fillSize")
                or payload.get("sizeMatched")
                or payload.get("matchedSize")
            ),
            error=error_message,
        )


@dataclass(frozen=True)
class _SignedOrderPayload:
    order: dict[str, Any]

    def dict(self) -> dict[str, Any]:
        return dict(self.order)


def _coerce_payload_dict(payload: object, *, context: str) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise CLOBError(f"CLOB {context} response invalid: {payload!r}")
    raw_payload = cast(dict[object, object], payload)
    return {str(key): value for key, value in raw_payload.items()}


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


# UNMATCHED means the order did not match and should be handled as a failure
# for execution flows that require immediate or confirmed fills.
_SUCCESS_STATUSES = {"LIVE", "MATCHED", "MINED", "DELAYED"}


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
