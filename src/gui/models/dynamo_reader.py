from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import time
from typing import Any

import boto3
from boto3.dynamodb.conditions import Attr
from eth_account import Account
import httpx


class DynamoReader:
    def __init__(
        self,
        table_prefix: str,
        region: str = "ap-southeast-1",
        *,
        polymarket_host: str | None = None,
        polymarket_api_key: str | None = None,
        polymarket_api_secret: str | None = None,
        polymarket_api_passphrase: str | None = None,
        polymarket_funder_address: str | None = None,
        polymarket_private_key: str | None = None,
        polymarket_signature_type: int = 2,
        http_timeout: float = 5.0,
        auth_retry_cooldown_sec: float = 300.0,
    ) -> None:
        self._prefix = table_prefix
        self._db = boto3.resource("dynamodb", region_name=region)
        self._polymarket_host = (polymarket_host or "").rstrip("/")
        self._polymarket_api_key = polymarket_api_key or ""
        self._polymarket_api_secret = polymarket_api_secret or ""
        self._polymarket_api_passphrase = polymarket_api_passphrase or ""
        self._polymarket_funder_address = polymarket_funder_address or ""
        self._polymarket_private_key = polymarket_private_key or ""
        self._polymarket_signature_type = polymarket_signature_type
        self._http_timeout = http_timeout
        self._auth_retry_cooldown_sec = max(0.0, float(auth_retry_cooldown_sec))
        self._auth_retry_after_ts = 0.0
        self._signer_address = self._derive_signer_address(self._polymarket_private_key)

    def _table(self, name: str):
        return self._db.Table(f"{self._prefix}-{name}")

    def get_open_positions(self) -> list[dict[str, Any]]:
        try:
            response = self._table("positions").scan(
                FilterExpression=Attr("state").eq("OPEN")
            )
            return response.get("Items", [])
        except Exception:
            return []

    def get_active_martingale_session(self) -> dict[str, Any] | None:
        try:
            response = self._table("martingale_sessions").scan(
                FilterExpression=Attr("status").eq("ACTIVE")
            )
            items = response.get("Items", [])
            return items[0] if items else None
        except Exception:
            return None

    def get_account_balance_allowance(self) -> dict[str, Any] | None:
        if not self._has_polymarket_credentials():
            return None
        if self._auth_retry_after_ts and time.time() < self._auth_retry_after_ts:
            return None

        request_path = "/balance-allowance"
        params = {
            "asset_type": "COLLATERAL",
            "signature_type": str(self._polymarket_signature_type),
        }
        headers = self._build_l2_headers(method="GET", request_path=request_path, body="")
        headers["Content-Type"] = "application/json"

        try:
            response = httpx.get(
                f"{self._polymarket_host}{request_path}",
                params=params,
                headers=headers,
                timeout=self._http_timeout,
            )
        except Exception:
            return None

        if response.status_code == 401:
            self._auth_retry_after_ts = time.time() + self._auth_retry_cooldown_sec
            return None
        if response.status_code != 200:
            return None
        self._auth_retry_after_ts = 0.0

        try:
            payload = response.json()
        except Exception:
            return None
        if not isinstance(payload, dict):
            return None

        balance = self._coerce_float(payload.get("balance"))
        allowance = self._coerce_float(payload.get("allowance"))
        if balance is None and allowance is None:
            return None

        return {
            "account_balance": balance,
            "account_allowance": allowance,
        }

    def _has_polymarket_credentials(self) -> bool:
        return all(
            [
                self._polymarket_host,
                self._polymarket_api_key,
                self._polymarket_api_secret,
                self._polymarket_api_passphrase,
                self._resolve_poly_address(),
            ]
        )

    def _resolve_poly_address(self) -> str:
        return self._signer_address or self._polymarket_funder_address

    @staticmethod
    def _derive_signer_address(private_key: str) -> str:
        if not private_key:
            return ""
        try:
            return str(Account.from_key(private_key).address)
        except Exception:
            return ""

    def _secret_bytes(self) -> bytes:
        padded_secret = self._polymarket_api_secret + ("=" * (-len(self._polymarket_api_secret) % 4))
        try:
            return base64.urlsafe_b64decode(padded_secret)
        except (binascii.Error, ValueError):
            return self._polymarket_api_secret.encode("utf-8")

    def _build_l2_headers(
        self,
        *,
        method: str,
        request_path: str,
        body: str,
    ) -> dict[str, str]:
        timestamp = str(int(time.time()))
        message = f"{timestamp}{method.upper()}{request_path}{body}"
        digest = hmac.new(
            self._secret_bytes(),
            message.encode("utf-8"),
            hashlib.sha256,
        ).digest()
        signature = base64.urlsafe_b64encode(digest).decode("utf-8")
        return {
            "POLY_ADDRESS": self._resolve_poly_address(),
            "POLY_SIGNATURE": signature,
            "POLY_TIMESTAMP": timestamp,
            "POLY_API_KEY": self._polymarket_api_key,
            "POLY_PASSPHRASE": self._polymarket_api_passphrase,
        }

    @staticmethod
    def _coerce_float(value: Any) -> float | None:
        if value is None:
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None
