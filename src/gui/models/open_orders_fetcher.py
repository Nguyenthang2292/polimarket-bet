from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import time
from typing import Any

from eth_account import Account
import httpx
import structlog

logger = structlog.get_logger()

_DEFAULT_TIMEOUT_SECONDS = 8.0
_GAMMA_MARKETS_URL = "https://gamma-api.polymarket.com/markets"


class OpenOrdersFetcher:
    """Fetch/cancel open orders from Polymarket CLOB API using L2 auth headers."""

    def __init__(
        self,
        *,
        host: str,
        api_key: str,
        api_secret: str,
        api_passphrase: str,
        maker_address: str,
        funder_address: str,
        timeout: float = _DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        self._host = (host or "").rstrip("/")
        self._api_key = (api_key or "").strip()
        self._api_secret = (api_secret or "").strip()
        self._api_passphrase = (api_passphrase or "").strip()
        self._maker_address = (maker_address or "").strip()
        self._funder_address = (funder_address or "").strip()
        self._timeout = max(float(timeout), 0.1)
        self._question_cache: dict[str, str] = {}
        self._last_fetch_failed = False
        self._last_cancel_error: str | None = None

    @classmethod
    def from_runtime_settings(cls, settings_obj: Any) -> OpenOrdersFetcher | None:
        host = str(getattr(settings_obj, "polymarket_host", "") or "").strip()
        api_key = str(getattr(settings_obj, "polymarket_api_key", "") or "").strip()
        api_secret = str(getattr(settings_obj, "polymarket_api_secret", "") or "").strip()
        api_passphrase = str(getattr(settings_obj, "polymarket_api_passphrase", "") or "").strip()
        maker_address = str(getattr(settings_obj, "polymarket_funder_address", "") or "").strip()
        private_key = str(getattr(settings_obj, "polymarket_private_key", "") or "").strip()

        signer_address = ""
        if private_key:
            try:
                signer_address = str(Account.from_key(private_key).address)
            except Exception:
                signer_address = ""

        funder_address = signer_address or maker_address
        if not all([host, api_key, api_secret, api_passphrase, maker_address, funder_address]):
            return None

        return cls(
            host=host,
            api_key=api_key,
            api_secret=api_secret,
            api_passphrase=api_passphrase,
            maker_address=maker_address,
            funder_address=funder_address,
        )

    def is_configured(self) -> bool:
        return all(
            [
                self._host,
                self._api_key,
                self._api_secret,
                self._api_passphrase,
                self._maker_address,
                self._funder_address,
            ]
        )

    def fetch_open_order_count(self) -> int:
        return len(self._fetch_live_orders())

    def fetch_open_orders(self) -> list[dict[str, Any]]:
        orders = self._fetch_live_orders()
        normalized: list[dict[str, Any]] = []
        for order in orders:
            if not isinstance(order, dict):
                continue
            order_data = dict(order)
            asset_id = str(order_data.get("asset_id") or "").strip()
            order_data["question"] = self.fetch_market_question(asset_id) if asset_id else "-"
            normalized.append(order_data)
        return normalized

    def _fetch_live_orders(self) -> list[Any]:
        self._last_fetch_failed = False
        if not self.is_configured():
            self._last_fetch_failed = True
            return []

        request_path = "/data/orders"
        headers = self._build_l2_headers(method="GET", request_path=request_path, body="")
        headers["Content-Type"] = "application/json"
        try:
            response = httpx.get(
                f"{self._host}{request_path}",
                params={"status": "LIVE"},
                headers=headers,
                timeout=self._timeout,
            )
        except Exception as exc:
            self._last_fetch_failed = True
            logger.warning("open_orders.fetch_failed", error=str(exc))
            return []

        if response.status_code != 200:
            self._last_fetch_failed = True
            logger.warning(
                "open_orders.fetch_error",
                status=response.status_code,
                body=getattr(response, "text", "")[:200],
            )
            return []

        try:
            payload = response.json()
        except Exception as exc:
            self._last_fetch_failed = True
            logger.warning("open_orders.parse_failed", error=str(exc))
            return []

        return self._extract_orders(payload)

    @property
    def last_fetch_failed(self) -> bool:
        return bool(self._last_fetch_failed)

    @property
    def last_cancel_error(self) -> str | None:
        return self._last_cancel_error

    def is_order_live(self, order_id: str) -> bool | None:
        candidate = str(order_id or "").strip()
        if not candidate:
            return None
        try:
            orders = self._fetch_live_orders()
        except Exception as exc:
            logger.warning("open_orders.live_check_failed", order_id=candidate, error=str(exc))
            return None
        if self._last_fetch_failed:
            return None
        for order in orders:
            if not isinstance(order, dict):
                continue
            current = str(order.get("id") or order.get("order_id") or "").strip()
            if current == candidate:
                return True
        return False

    def cancel_order(self, order_id: str) -> bool:
        self._last_cancel_error = None
        order_value = str(order_id or "").strip()
        if not order_value or not self.is_configured():
            self._last_cancel_error = "order_id empty or fetcher not configured"
            return False

        request_path = "/order"
        body = json.dumps({"orderID": order_value}, separators=(",", ":"), ensure_ascii=False)
        headers = self._build_l2_headers(method="DELETE", request_path=request_path, body=body)
        headers["Content-Type"] = "application/json"
        try:
            response = httpx.request(
                "DELETE",
                f"{self._host}{request_path}",
                headers=headers,
                content=body,
                timeout=self._timeout,
            )
        except Exception as exc:
            self._last_cancel_error = str(exc)
            logger.warning("open_orders.cancel_failed", order_id=order_value, error=str(exc))
            return False

        if response.status_code in {200, 202, 204}:
            return True
        reason = f"HTTP {response.status_code}: {getattr(response, 'text', '')[:200]}"
        self._last_cancel_error = reason
        logger.warning(
            "open_orders.cancel_error",
            order_id=order_value,
            status=response.status_code,
            body=getattr(response, "text", "")[:200],
        )
        return False

    def fetch_market_question(self, asset_id: str) -> str:
        key = str(asset_id or "").strip()
        if not key:
            return "-"
        cached = self._question_cache.get(key)
        if cached is not None:
            return cached

        try:
            response = httpx.get(
                _GAMMA_MARKETS_URL,
                params={"clob_token_ids": key},
                timeout=self._timeout,
            )
        except Exception as exc:
            logger.debug("open_orders.market_question_request_failed", asset_id=key, error=str(exc))
            self._question_cache[key] = key
            return key

        if response.status_code != 200:
            logger.debug(
                "open_orders.market_question_error",
                asset_id=key,
                status=response.status_code,
            )
            self._question_cache[key] = key
            return key

        question = key
        try:
            payload = response.json()
            markets = payload if isinstance(payload, list) else payload.get("data", []) if isinstance(payload, dict) else []
            if isinstance(markets, list):
                for market in markets:
                    if not isinstance(market, dict):
                        continue
                    raw = market.get("question")
                    if raw:
                        question = str(raw)
                        break
        except Exception as exc:
            logger.debug("open_orders.market_question_parse_failed", asset_id=key, error=str(exc))

        self._question_cache[key] = question
        return question

    @staticmethod
    def _extract_orders(payload: Any) -> list[Any]:
        if isinstance(payload, list):
            return payload
        if isinstance(payload, dict):
            for key in ("data", "orders", "items"):
                value = payload.get(key)
                if isinstance(value, list):
                    return value
        return []

    def _secret_bytes(self) -> bytes:
        padded_secret = self._api_secret + ("=" * (-len(self._api_secret) % 4))
        try:
            return base64.urlsafe_b64decode(padded_secret)
        except (binascii.Error, ValueError):
            return self._api_secret.encode("utf-8")

    def _build_l2_headers(self, *, method: str, request_path: str, body: str) -> dict[str, str]:
        timestamp = str(int(time.time()))
        message = f"{timestamp}{method.upper()}{request_path}{body}"
        digest = hmac.new(self._secret_bytes(), message.encode("utf-8"), hashlib.sha256).digest()
        signature = base64.urlsafe_b64encode(digest).decode("utf-8")
        return {
            # L2 auth must use signer/funder wallet address (same convention as py_clob_client).
            "POLY_ADDRESS": self._funder_address,
            "POLY_SIGNATURE": signature,
            "POLY_TIMESTAMP": timestamp,
            "POLY_API_KEY": self._api_key,
            "POLY_PASSPHRASE": self._api_passphrase,
        }
