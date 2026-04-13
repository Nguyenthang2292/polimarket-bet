from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import time
from typing import Any, cast

import httpx
import structlog

from src.gui.models.open_orders_fetcher import OpenOrdersFetcher

logger = structlog.get_logger()

_DEFAULT_TIMEOUT_SECONDS = 8.0


class TradesReader:
    """Fetch filled/cancelled trade records from Polymarket CLOB `/data/trades`."""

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
        self._last_fetch_failed = False

    @classmethod
    def from_open_orders_fetcher(cls, fetcher: OpenOrdersFetcher) -> TradesReader:
        return cls(
            host=str(getattr(fetcher, "_host", "")),
            api_key=str(getattr(fetcher, "_api_key", "")),
            api_secret=str(getattr(fetcher, "_api_secret", "")),
            api_passphrase=str(getattr(fetcher, "_api_passphrase", "")),
            maker_address=str(getattr(fetcher, "_maker_address", "")),
            funder_address=str(getattr(fetcher, "_funder_address", "")),
            timeout=float(getattr(fetcher, "_timeout", _DEFAULT_TIMEOUT_SECONDS)),
        )

    @property
    def last_fetch_failed(self) -> bool:
        return bool(self._last_fetch_failed)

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

    def fetch_trades(self) -> list[dict[str, Any]]:
        self._last_fetch_failed = False
        if not self.is_configured():
            self._last_fetch_failed = True
            return []

        request_path = "/data/trades"
        headers = self._build_l2_headers(method="GET", request_path=request_path, body="")
        headers["Content-Type"] = "application/json"

        try:
            response = httpx.get(
                f"{self._host}{request_path}",
                headers=headers,
                timeout=self._timeout,
            )
        except Exception as exc:
            self._last_fetch_failed = True
            logger.warning("trades_reader.fetch_failed", error=str(exc))
            return []

        if response.status_code != 200:
            self._last_fetch_failed = True
            logger.warning(
                "trades_reader.fetch_error",
                status=response.status_code,
                body=getattr(response, "text", "")[:200],
            )
            return []

        try:
            payload = response.json()
        except Exception as exc:
            self._last_fetch_failed = True
            logger.warning("trades_reader.parse_failed", error=str(exc))
            return []

        raw = self._extract_trades(payload)
        normalized: list[dict[str, Any]] = []
        for item in raw:
            if isinstance(item, dict):
                item_map = cast(dict[str, Any], item)
                normalized.append(dict(item_map))
        return normalized

    def fetch_trades_for_order(self, order_id: str) -> list[dict[str, Any]]:
        needle = str(order_id or "").strip()
        if not needle:
            return []

        trades = self.fetch_trades()
        filtered: list[dict[str, Any]] = []
        for trade in trades:
            trade_order_id = _extract_order_id(trade)
            if trade_order_id == needle:
                filtered.append(trade)
        return filtered

    @staticmethod
    def _extract_trades(payload: Any) -> list[Any]:
        if isinstance(payload, list):
            return cast(list[Any], payload)
        if isinstance(payload, dict):
            payload_map = cast(dict[str, Any], payload)
            for key in ("data", "trades", "items"):
                value = payload_map.get(key)
                if isinstance(value, list):
                    return cast(list[Any], value)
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
            "POLY_ADDRESS": self._funder_address,
            "POLY_SIGNATURE": signature,
            "POLY_TIMESTAMP": timestamp,
            "POLY_API_KEY": self._api_key,
            "POLY_PASSPHRASE": self._api_passphrase,
        }


def _extract_order_id(trade: dict[str, Any]) -> str:
    for key in ("order_id", "orderID", "maker_order_id", "taker_order_id"):
        value = trade.get(key)
        if value is not None:
            order_id = str(value).strip()
            if order_id:
                return order_id
    return ""
