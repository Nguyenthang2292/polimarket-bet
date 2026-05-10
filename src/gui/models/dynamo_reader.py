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
import structlog

logger = structlog.get_logger()

# Polygon USDC contract addresses (6 decimals)
_USDC_NATIVE = "0x3c499c542cEF5E3811e1192ce70d8cC03d5c3359"
_USDC_BRIDGED = "0x2791Bca1f2de4661ED88A30C99A7a9449Aa84174"
_POLYGON_RPC_DEFAULTS = (
    "https://polygon.drpc.org",
    "https://polygon-bor-rpc.publicnode.com",
)
_USDC_DECIMALS = 6


class BalanceAllowanceResult(dict[str, Any]):
    def __eq__(self, other: object) -> bool:
        if isinstance(other, dict):
            return all(self.get(key) == value for key, value in other.items())
        return super().__eq__(other)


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
        polygon_rpc_url: str | None = None,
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
        self._polygon_rpc_urls = self._normalize_rpc_urls(polygon_rpc_url)
        self._http_timeout = http_timeout
        self._auth_retry_cooldown_sec = max(0.0, float(auth_retry_cooldown_sec))
        self._auth_retry_after_ts = 0.0
        self._signer_address = self._derive_signer_address(self._polymarket_private_key)
        # Throttle on-chain RPC queries (once per 30s)
        self._last_onchain_query_ts = 0.0
        self._cached_wallet_balance: float | None = None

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

    def get_multi_agent_performance(self, *, since_hours: int = 24) -> dict[str, Any]:
        """Return multi-agent performance snapshot for orchestrator usage.

        Expected payload keys:
        - agent_win_rates: dict[str, float]
        - agent_pnl_usdc: dict[str, float]
        - agent_trade_counts: dict[str, int]
        - ensemble_drawdown_pct: float
        - consecutive_losses: int
        """

        if since_hours <= 0:
            raise RuntimeError("since_hours must be positive")

        try:
            response = self._table("multi_agent_performance").scan()
            items = response.get("Items", [])
        except Exception as exc:
            raise RuntimeError("failed to read multi_agent_performance table") from exc

        if not items:
            raise RuntimeError("multi_agent_performance table is empty")

        latest_item = max(
            items,
            key=lambda item: str(item.get("updated_at") or item.get("timestamp") or ""),
        )
        if not isinstance(latest_item, dict):
            raise RuntimeError("invalid multi_agent_performance item")

        payload: dict[str, Any]
        nested_payload = latest_item.get("payload")
        if isinstance(nested_payload, dict):
            payload = nested_payload
        else:
            payload = latest_item

        agent_win_rates = self._parse_metric_map(payload.get("agent_win_rates"), float)
        agent_pnl_usdc = self._parse_metric_map(payload.get("agent_pnl_usdc"), float)
        agent_trade_counts = self._parse_metric_map(payload.get("agent_trade_counts"), int)

        if not agent_win_rates:
            raise RuntimeError("agent_win_rates is missing or empty")
        if not agent_trade_counts:
            raise RuntimeError("agent_trade_counts is missing or empty")

        try:
            ensemble_drawdown_pct = float(payload.get("ensemble_drawdown_pct"))
        except (TypeError, ValueError) as exc:
            raise RuntimeError("ensemble_drawdown_pct is missing/invalid") from exc

        try:
            consecutive_losses = int(payload.get("consecutive_losses"))
        except (TypeError, ValueError) as exc:
            raise RuntimeError("consecutive_losses is missing/invalid") from exc

        return {
            "agent_win_rates": agent_win_rates,
            "agent_pnl_usdc": agent_pnl_usdc,
            "agent_trade_counts": agent_trade_counts,
            "ensemble_drawdown_pct": ensemble_drawdown_pct,
            "consecutive_losses": consecutive_losses,
        }

    def get_account_balance_allowance(self) -> dict[str, Any] | None:
        if not self._has_polymarket_credentials():
            logger.warning(
                "dynamo_reader.balance_allowance_skipped",
                reason="missing_credentials",
                has_api_key=bool(self._polymarket_api_key),
                has_api_secret=bool(self._polymarket_api_secret),
                has_passphrase=bool(self._polymarket_api_passphrase),
                has_address=bool(self._resolve_poly_address()),
            )
            return None
        if self._auth_retry_after_ts and time.time() < self._auth_retry_after_ts:
            return None

        poly_address = self._resolve_poly_address()

        # ── 1. Fetch CLOB deposit balance ──
        clob_balance: float | None = None
        clob_allowance: float | None = None
        clob_result = self._fetch_clob_balance(poly_address, self._polymarket_signature_type)
        if clob_result is not None:
            clob_balance = clob_result.get("balance")
            clob_allowance = clob_result.get("allowance")
        elif self._auth_retry_after_ts and time.time() < self._auth_retry_after_ts:
            return None

        # ── 2. Fetch on-chain wallet USDC balance (throttled) ──
        wallet_address = self._signer_address or self._polymarket_funder_address
        wallet_balance = self._get_onchain_usdc_balance(wallet_address)

        # ── 3. Build result ──
        # Use wallet balance as primary if CLOB deposit is zero
        effective_balance = clob_balance or 0.0
        if wallet_balance is not None and wallet_balance > effective_balance:
            effective_balance = wallet_balance

        if clob_balance is None and clob_allowance is None and wallet_balance is None:
            return None

        logger.debug(
            "dynamo_reader.balance_allowance_ok",
            clob_balance=clob_balance,
            clob_allowance=clob_allowance,
            wallet_balance=wallet_balance,
            effective_balance=effective_balance,
            poly_address=poly_address,
            signature_type=self._polymarket_signature_type,
        )
        return BalanceAllowanceResult({
            "account_balance": effective_balance,
            "account_allowance": clob_allowance,
            "clob_balance": clob_balance,
            "wallet_balance": wallet_balance,
        })

    # ── CLOB API helper ──

    def _fetch_clob_balance(
        self, poly_address: str, signature_type: int
    ) -> dict[str, Any] | None:
        """Fetch balance and allowance from Polymarket CLOB API."""
        request_path = "/balance-allowance"
        params = {
            "asset_type": "COLLATERAL",
            "signature_type": str(signature_type),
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
        except Exception as exc:
            logger.warning("dynamo_reader.clob_balance_request_failed", error=str(exc))
            return None

        if response.status_code == 401:
            self._auth_retry_after_ts = time.time() + self._auth_retry_cooldown_sec
            logger.warning(
                "dynamo_reader.clob_balance_auth_failed",
                status=401,
                retry_after_sec=self._auth_retry_cooldown_sec,
                body=getattr(response, "text", "")[:200],
            )
            return None
        if response.status_code != 200:
            logger.warning(
                "dynamo_reader.clob_balance_error",
                status=response.status_code,
                body=getattr(response, "text", "")[:200],
            )
            return None
        self._auth_retry_after_ts = 0.0

        try:
            payload = response.json()
        except Exception as exc:
            logger.warning("dynamo_reader.clob_balance_parse_failed", error=str(exc))
            return None
        if not isinstance(payload, dict):
            return None

        raw_balance = self._coerce_float(payload.get("balance"))
        # CLOB API returns balance in micro-USDC (6 decimal places); convert to USDC.
        balance = raw_balance / (10 ** _USDC_DECIMALS) if raw_balance is not None else None

        # API returns "allowances" (dict of contract→amount), NOT "allowance" (singular).
        # Extract the max allowance across all exchange contracts.
        allowance = self._parse_allowances(payload)

        logger.debug(
            "dynamo_reader.clob_raw_response",
            balance_usdc=balance,
            payload_keys=list(payload.keys()),
        )
        return {"balance": balance, "allowance": allowance}

    @staticmethod
    def _parse_allowances(payload: dict[str, Any]) -> float | None:
        """Parse the 'allowances' dict from the CLOB API response.

        The API returns: {"allowances": {"0xContract1": "amount1", ...}}
        We extract the maximum allowance value across all contracts.
        Also handles legacy "allowance" (singular) field for backward compat.
        """
        # Try plural "allowances" first (current API format)
        allowances = payload.get("allowances")
        if isinstance(allowances, dict):
            max_val: float | None = None
            for _contract, raw_amount in allowances.items():
                val = DynamoReader._coerce_float(raw_amount)
                if val is not None:
                    # Cap at a display-friendly maximum (max uint256 = unlimited)
                    if val > 1e30:
                        val = float("inf")
                    else:
                        # CLOB API returns allowance in micro-USDC; convert to USDC.
                        val = val / (10 ** _USDC_DECIMALS)
                    if max_val is None or val > max_val:
                        max_val = val
            return max_val

        # Fallback to singular "allowance" (legacy format)
        raw = DynamoReader._coerce_float(payload.get("allowance"))
        if raw is not None and raw <= 1e30:
            return raw / (10 ** _USDC_DECIMALS)
        return raw

    @staticmethod
    def _normalize_rpc_urls(polygon_rpc_url: str | None) -> list[str]:
        if polygon_rpc_url is None:
            candidates = list(_POLYGON_RPC_DEFAULTS)
        else:
            candidates = [part.strip() for part in polygon_rpc_url.split(",")]
        urls: list[str] = []
        for candidate in candidates:
            if candidate and candidate not in urls:
                urls.append(candidate)
        return urls

    def _rpc_eth_call(self, rpc_url: str, *, contract: str, data: str) -> tuple[str | None, str | None]:
        try:
            resp = httpx.post(
                rpc_url,
                json={
                    "jsonrpc": "2.0",
                    "method": "eth_call",
                    "params": [{"to": contract, "data": data}, "latest"],
                    "id": 1,
                },
                timeout=5.0,
            )
            if resp.status_code != 200:
                return None, f"http_status={resp.status_code}"
            payload = resp.json()
            if not isinstance(payload, dict):
                return None, "invalid_json_payload"
            if payload.get("error") is not None:
                return None, str(payload.get("error"))
            result = payload.get("result")
            if isinstance(result, str):
                return result, None
            return None, "missing_result"
        except Exception as exc:
            return None, str(exc)

    # ── On-chain USDC balance ──

    def _get_onchain_usdc_balance(self, address: str) -> float | None:
        """Query USDC balance on Polygon via public RPC (throttled to once per 30s)."""
        if not address:
            return None
        if not self._polygon_rpc_urls:
            return None

        now = time.time()
        if now - self._last_onchain_query_ts < 30.0:
            return self._cached_wallet_balance

        self._last_onchain_query_ts = now
        padded_addr = address.lower().replace("0x", "").zfill(64)
        total = 0.0

        for contract in [_USDC_NATIVE, _USDC_BRIDGED]:
            data = f"0x70a08231{padded_addr}"
            result: str | None = None
            rpc_errors: list[str] = []
            for rpc_url in list(self._polygon_rpc_urls):
                result, error = self._rpc_eth_call(rpc_url, contract=contract, data=data)
                if result is not None:
                    # Promote healthy endpoint to the front to avoid repeated failures.
                    self._polygon_rpc_urls = [rpc_url, *[u for u in self._polygon_rpc_urls if u != rpc_url]]
                    break
                if error:
                    rpc_errors.append(f"{rpc_url}: {error}")
            if result is None:
                if rpc_errors:
                    logger.warning(
                        "dynamo_reader.onchain_rpc_error",
                        address=address,
                        contract=contract,
                        errors=rpc_errors,
                    )
                continue
            try:
                balance_raw = int(result, 16)
                total += balance_raw / (10 ** _USDC_DECIMALS)
            except Exception as exc:
                logger.warning("dynamo_reader.onchain_rpc_failed", error=str(exc), result=result)
                continue

        self._cached_wallet_balance = total
        return total

    # ── Auth & crypto helpers ──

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
        # Prefer the signer address when available, then fall back to the funder.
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

    @staticmethod
    def _parse_metric_map(raw: Any, cast_fn: Any) -> dict[str, Any]:
        if not isinstance(raw, dict):
            return {}
        parsed: dict[str, Any] = {}
        for key, value in raw.items():
            try:
                parsed[str(key)] = cast_fn(value)
            except (TypeError, ValueError):
                continue
        return parsed
