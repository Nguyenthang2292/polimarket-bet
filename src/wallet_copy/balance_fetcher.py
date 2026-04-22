from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx

LOGGER = logging.getLogger(__name__)

USDC_CONTRACT = "0x2791Bca1f2de4661ED88A30C99A7a9449Aa84174"
USDC_DECIMALS = 6
BALANCE_OF_SELECTOR = "0x70a08231"
DEFAULT_RPC_URL = "https://polygon-rpc.com"
DEFAULT_TIMEOUT_SEC = 5.0
DEFAULT_MAX_RETRIES_PER_RPC = 1
DEFAULT_RETRY_BACKOFF_SEC = 0.25


class BalanceFetchError(RuntimeError):
    def __init__(self, message: str, *, category: str, retryable: bool) -> None:
        super().__init__(message)
        self.category = str(category)
        self.retryable = bool(retryable)


class BalanceFetcher:
    def __init__(
        self,
        *,
        polygon_rpc_url: str = DEFAULT_RPC_URL,
        timeout_sec: float = DEFAULT_TIMEOUT_SEC,
        max_retries_per_rpc: int = DEFAULT_MAX_RETRIES_PER_RPC,
        retry_backoff_sec: float = DEFAULT_RETRY_BACKOFF_SEC,
    ) -> None:
        raw_urls = str(polygon_rpc_url or DEFAULT_RPC_URL)
        self._rpc_urls = [item.strip() for item in raw_urls.split(",") if item.strip()]
        if not self._rpc_urls:
            self._rpc_urls = [DEFAULT_RPC_URL]
        self._timeout_sec = max(float(timeout_sec), 0.1)
        self._max_retries_per_rpc = max(int(max_retries_per_rpc), 0)
        self._retry_backoff_sec = max(float(retry_backoff_sec), 0.0)

    @staticmethod
    def _normalize_address(wallet_address: str) -> str:
        value = str(wallet_address or "").strip().lower()
        if value.startswith("0x"):
            value = value[2:]
        if len(value) == 0:
            raise ValueError("wallet address is empty")
        if len(value) > 40:
            raise ValueError("wallet address must have at most 40 hex chars")
        int(value, 16)
        return value.rjust(40, "0")

    @classmethod
    def _encode_balance_of(cls, wallet_address: str) -> str:
        address_hex = cls._normalize_address(wallet_address)
        return f"{BALANCE_OF_SELECTOR}{address_hex.rjust(64, '0')}"

    @staticmethod
    def _decode_uint256_to_usdc(hex_result: str) -> float:
        raw = str(hex_result or "").strip().lower()
        if raw == "":
            raise ValueError("empty hex result")
        if raw.startswith("0x"):
            raw = raw[2:]
        if raw == "":
            return 0.0
        value = int(raw, 16)
        return float(value) / float(10**USDC_DECIMALS)

    async def _eth_call(self, *, rpc_url: str, to: str, data: str) -> str:
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "eth_call",
            "params": [{"to": to, "data": data}, "latest"],
        }
        async with httpx.AsyncClient(timeout=self._timeout_sec) as client:
            response = await client.post(rpc_url, json=payload)

        if response.status_code != 200:
            status = int(response.status_code)
            retryable = status in {429, 500, 502, 503, 504}
            category = "rate_limit" if status == 429 else "http_status_error"
            raise BalanceFetchError(
                f"rpc status={status}",
                category=category,
                retryable=retryable,
            )

        body: dict[str, Any] = response.json()
        error = body.get("error")
        if isinstance(error, dict):
            message = str(error.get("message") or "unknown rpc error")
            code = str(error.get("code") or "").strip()
            normalized = message.lower()
            is_rate_limited = (
                "rate limit" in normalized
                or "too many requests" in normalized
                or code in {"429", "-32005"}
            )
            raise BalanceFetchError(
                message,
                category="rate_limit" if is_rate_limited else "rpc_error",
                retryable=is_rate_limited,
            )

        result = body.get("result")
        if not isinstance(result, str):
            raise BalanceFetchError(
                "rpc response missing result",
                category="rpc_malformed_response",
                retryable=False,
            )
        return result

    @staticmethod
    def _categorize_exception(exc: Exception) -> tuple[str, bool]:
        if isinstance(exc, BalanceFetchError):
            return exc.category, exc.retryable
        if isinstance(exc, httpx.TimeoutException):
            return "timeout", True
        if isinstance(exc, httpx.ConnectError):
            return "connect_error", True
        if isinstance(exc, httpx.HTTPError):
            return "http_error", True
        if isinstance(exc, ValueError):
            return "decode_error", False
        return "unknown_error", False

    async def get_usdc_balance(self, wallet_address: str) -> float | None:
        try:
            encoded = self._encode_balance_of(wallet_address)
        except Exception as exc:
            LOGGER.warning(
                "wallet_copy_balance_fetch_invalid_address",
                extra={"wallet": str(wallet_address), "error": str(exc)},
            )
            return None

        last_error: str | None = None
        last_error_category = "unknown_error"
        for rpc_url in self._rpc_urls:
            for attempt in range(self._max_retries_per_rpc + 1):
                try:
                    result = await self._eth_call(
                        rpc_url=rpc_url,
                        to=USDC_CONTRACT,
                        data=encoded,
                    )
                    return self._decode_uint256_to_usdc(result)
                except Exception as exc:
                    category, retryable = self._categorize_exception(exc)
                    last_error = str(exc)
                    last_error_category = category
                    should_retry = retryable and attempt < self._max_retries_per_rpc
                    LOGGER.warning(
                        "wallet_copy_balance_fetch_rpc_failed",
                        extra={
                            "wallet": str(wallet_address),
                            "rpc_url": rpc_url,
                            "error": str(exc),
                            "error_category": category,
                            "attempt": attempt + 1,
                            "max_attempts": self._max_retries_per_rpc + 1,
                            "will_retry": should_retry,
                        },
                    )
                    if should_retry:
                        if self._retry_backoff_sec > 0:
                            # Avoid hammering public RPC endpoints when rate-limited.
                            await asyncio.sleep(self._retry_backoff_sec * float(attempt + 1))
                        continue
                    break

        LOGGER.warning(
            "wallet_copy_balance_fetch_failed",
            extra={
                "wallet": str(wallet_address),
                "error": last_error or "unknown",
                "error_category": last_error_category,
            },
        )
        return None
