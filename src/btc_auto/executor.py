from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, ROUND_DOWN, ROUND_UP
from typing import Any, Literal, Protocol, cast

import httpx

from src.btc_auto import BTCAutoConfig, SignalResult
from src.execution.order_builder import LimitOrderRequest, OrderBuilderError
from src.db.engine import get_table

_LOGGER = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _to_decimal(value: object) -> object:
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, dict):
        dict_value = cast(dict[object, object], value)
        return {str(key): _to_decimal(inner) for key, inner in dict_value.items()}
    if isinstance(value, list):
        list_value = cast(list[object], value)
        return [_to_decimal(item) for item in list_value]
    return value


@dataclass(slots=True)
class Position:
    market_id: str
    outcome: Literal["YES", "NO"]
    amount_usdc: float
    entry_price: float
    closes_at: datetime
    order_id: str
    status: Literal["PENDING", "MATCHED", "SETTLED", "CANCELLED"]


class _CLOBClientLike(Protocol):
    async def post_signed_order(
        self,
        payload: Any,
        order_type: str = "GTC",
        post_only: bool = False,
        idempotency_key: str | None = None,
    ) -> Any: ...

    async def cancel_all(self) -> Any: ...


class _OrderBuilderLike(Protocol):
    def build_limit_order(self, request: LimitOrderRequest) -> Any: ...


class BTCExecutor:
    # Do not enforce an arbitrary share floor when market metadata doesn't
    # provide one. Polymarket UI allows small notional orders (e.g. $1).
    _DEFAULT_MIN_SHARES: float = 0.0
    _MIN_SIZE_ERROR_RE = re.compile(
        r"Size\s*\([^\)]*\)\s*lower than the minimum:\s*([0-9]+(?:\.[0-9]+)?)",
        re.IGNORECASE,
    )
    _MARKETABLE_BUY_MIN_NOTIONAL_USDC = Decimal("1.00")
    _CLOB_SIZE_STEP = Decimal("0.0001")
    _CLOB_NOTIONAL_STEP = Decimal("0.01")
    _INVALID_AMOUNT_MARKERS = (
        "invalid amounts",
        "maker amount supports a max accuracy",
        "taker amount a max accuracy",
        "invalid amount for a marketable buy order",
    )
    _NO_MATCH_MARKERS = (
        "no immediate match",
        "did not match",
        "fok did not match",
        "unmatched",
        "not matched",
    )

    def __init__(
        self,
        *,
        config: BTCAutoConfig,
        clob_client: _CLOBClientLike | None = None,
        order_builder: _OrderBuilderLike | None = None,
        table_prefix: str | None = None,
        trades_table: Any | None = None,
        gamma_base_url: str = "https://gamma-api.polymarket.com",
        timeout: float = 10.0,
    ) -> None:
        self._config = config
        self._clob_client = clob_client
        self._order_builder = order_builder
        self._trades_table = trades_table or get_table("btc_auto_trades", prefix=table_prefix)
        self._trades_storage_available = True
        self._gamma_base = gamma_base_url.rstrip("/")
        self._timeout = timeout
        self._fallback_order_idx = 0
        self._last_skip_info: dict[str, Any] = {}

    def update_config(self, config: BTCAutoConfig) -> None:
        self._config = config

    def get_last_skip_info(self) -> dict[str, Any]:
        return dict(self._last_skip_info)

    def _set_skip_info(self, code: str, message: str, **extra: Any) -> None:
        payload: dict[str, Any] = {
            "code": str(code),
            "message": str(message),
        }
        for key, value in extra.items():
            payload[str(key)] = value
        self._last_skip_info = payload

    async def place_order(
        self,
        market: Any,
        signal: SignalResult,
        sizing_mode: str,
        session: Any,
    ) -> Position | None:
        self._last_skip_info = {}
        raw_entry_price = float(market.yes_price if signal.direction == "UP" else market.no_price)
        if raw_entry_price <= 0:
            raise RuntimeError("Invalid entry price for BTC auto order")

        outcome: Literal["YES", "NO"] = "YES" if signal.direction == "UP" else "NO"
        token_id = market.yes_token if outcome == "YES" else market.no_token
        if self._is_market_like_enabled():
            raw_entry_price = await self._resolve_market_like_price(
                token_id=token_id,
                fallback_price=raw_entry_price,
            )

        # Keep sizing consistent with the exact executable price sent to CLOB.
        # OrderBuilder rounds down to 0.01 tick; if we size on raw price and then
        # round price down, notional can slip below $1 (exchange rejects BUY).
        entry_price = self._normalize_order_price(raw_entry_price)
        if entry_price <= 0:
            raise RuntimeError("Invalid normalized entry price for BTC auto order")

        amount = self._compute_order_amount(
            sizing_mode=sizing_mode,
            signal=signal,
            session_capital=float(getattr(session, "capital_current", 0.0)),
            entry_price=raw_entry_price,
        )
        if amount <= 0:
            raise RuntimeError("Computed order amount is not positive")

        size_shares = amount / max(entry_price, 1e-9)
        # CLOB validates marketable BUY notional at 2-decimal maker precision.
        # Ensure our effective rounded payload still satisfies min $1 after
        # SDK/CLOB style truncation (size 4dp, maker amount 2dp).
        size_shares = self._ensure_min_marketable_buy_size(size_shares=size_shares, price=entry_price)
        min_shares = self._resolve_min_shares(market)
        if min_shares > 0.0 and size_shares < min_shares:
            market_id = str(getattr(market, "market_id", ""))
            self._set_skip_info(
                "BUDGET_BELOW_MARKET_MIN_SHARES",
                "budget below minimum shares",
                market_id=market_id,
                budget_usdc=float(amount),
                price=float(entry_price),
                size_shares=float(size_shares),
                min_shares=float(min_shares),
            )
            _LOGGER.warning(
                "[BTCA] budget below minimum shares: market=%s budget_usdc=%.4f price=%.6f size_shares=%.6f min_shares=%.6f",
                market_id,
                float(amount),
                float(entry_price),
                float(size_shares),
                float(min_shares),
            )
            return None

        # Keep notional synced with submitted size for settlement/PnL accounting.
        order_notional_usdc = float(size_shares * entry_price)

        order_id: str
        try:
            order_id = await self._submit_order(
                market_id=str(market.market_id),
                outcome=outcome,
                size_shares=size_shares,
                price=entry_price,
                token_id=token_id,
            )
        except Exception as exc:
            min_size_required = self._extract_min_size_from_error(exc)
            if min_size_required is None or size_shares >= min_size_required:
                if self._is_market_like_enabled():
                    market_id = str(getattr(market, "market_id", ""))
                    code, message, log_template = self._classify_market_like_skip_error(str(exc))
                    self._set_skip_info(
                        code,
                        message,
                        market_id=market_id,
                        outcome=outcome,
                        error=str(exc),
                    )
                    _LOGGER.warning(log_template, market_id, outcome, str(exc))
                    return None
                raise

            adjusted_size = float(min_size_required)
            adjusted_notional = float(adjusted_size * entry_price)
            session_capital = float(getattr(session, "capital_current", 0.0) or 0.0)
            if adjusted_notional > session_capital:
                self._set_skip_info(
                    "CAPITAL_BELOW_EXCHANGE_MIN_SIZE",
                    "capital insufficient for min-size retry",
                    required_usdc=adjusted_notional,
                    capital_usdc=session_capital,
                    min_shares=adjusted_size,
                    price=float(entry_price),
                )
                _LOGGER.warning(
                    "[BTCA] min-size retry blocked by capital: required_usdc=%.4f capital=%.4f min_shares=%.6f",
                    adjusted_notional,
                    session_capital,
                    adjusted_size,
                )
                return None

            _LOGGER.warning(
                "[BTCA] retry with exchange min size: requested_shares=%.6f min_shares=%.6f requested_usdc=%.4f adjusted_usdc=%.4f",
                float(size_shares),
                adjusted_size,
                float(order_notional_usdc),
                adjusted_notional,
            )
            size_shares = adjusted_size
            order_notional_usdc = adjusted_notional
            order_id = await self._submit_order(
                market_id=str(market.market_id),
                outcome=outcome,
                size_shares=size_shares,
                price=entry_price,
                token_id=token_id,
            )
        # Fix 2: Initial status is PENDING — not MATCHED — until settlement is confirmed.
        position = Position(
            market_id=str(market.market_id),
            outcome=outcome,
            amount_usdc=order_notional_usdc,
            entry_price=entry_price,
            closes_at=market.closes_at,
            order_id=order_id,
            status="PENDING",
        )
        session_id = str(getattr(session, "session_id", "") or "")
        self._persist_trade(position=position, signal=signal, status="PENDING", session_id=session_id)
        return position

    async def cancel_all(self) -> None:
        if self._clob_client is None:
            return
        await self._clob_client.cancel_all()

    async def get_position_result(self, position: Position) -> float | None:
        """Return PnL in USDC if the market has settled, or None if still pending resolution."""
        snapshot = await self._fetch_market_snapshot(position.market_id)
        winner = self._resolve_winner(snapshot)
        if winner is None:
            # Market has not resolved yet — caller should retry later.
            return None

        if winner == position.outcome:
            pnl = position.amount_usdc * ((1.0 - position.entry_price) / max(position.entry_price, 1e-9))
        else:
            pnl = -position.amount_usdc
        self._persist_settlement(position=position, pnl_usdc=pnl, winner=winner)
        return pnl

    def _compute_order_amount(
        self,
        *,
        sizing_mode: str,
        signal: SignalResult,
        session_capital: float,
        entry_price: float,
    ) -> float:
        if sizing_mode == "kelly":
            p = max(0.0, min(1.0, signal.score / 100.0))
            q = 1.0 - p
            b = (1.0 - entry_price) / max(entry_price, 1e-9)
            if b <= 0:
                return float(self._config.sizing.fixed_amount_usdc)
            kelly_full = ((b * p) - q) / b
            kelly_fraction = kelly_full * float(self._config.sizing.kelly_fraction)
            if kelly_fraction <= 0:
                return float(self._config.sizing.fixed_amount_usdc)
            amount = kelly_fraction * max(0.0, session_capital)
            amount = min(amount, float(self._config.sizing.max_single_bet_usdc))
            return max(1.0, amount)
        return max(1.0, float(self._config.sizing.fixed_amount_usdc))

    def _resolve_min_shares(self, market: Any) -> float:
        raw_candidates = [
            getattr(market, "min_shares", None),
            getattr(market, "min_size", None),
            getattr(market, "minimum_size", None),
            getattr(market, "order_min_size", None),
            getattr(market, "minimum_order_size", None),
        ]
        for raw in raw_candidates:
            value = self._coerce_float(raw, default=-1.0)
            if value > 0:
                return value
        return float(self._DEFAULT_MIN_SHARES)

    def _is_market_like_enabled(self) -> bool:
        return str(self._config.entry.execution_mode).strip().lower() == "market_like_fok"

    async def _resolve_market_like_price(self, *, token_id: str | None, fallback_price: float) -> float:
        best_ask = await self._fetch_best_ask(token_id=token_id)
        if best_ask is None or best_ask <= 0:
            return fallback_price

        tick = 0.01
        buffer_ticks = max(0, int(self._config.entry.market_like_best_ask_buffer_ticks))
        buffered_ask = best_ask + float(buffer_ticks) * tick
        # Clamp to valid probability range.
        return max(0.0001, min(0.9999, max(fallback_price, buffered_ask)))

    async def _fetch_best_ask(self, *, token_id: str | None) -> float | None:
        if token_id is None:
            return None
        token = str(token_id).strip()
        if not token:
            return None
        clob_client = self._clob_client
        if clob_client is None:
            return None

        host = str(getattr(clob_client, "host", "") or "").rstrip("/")
        if not host:
            return None

        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.post(f"{host}/books", json=[{"token_id": token}])
        except Exception:
            return None

        if response.status_code != 200:
            return None

        try:
            payload = response.json()
        except Exception:
            return None

        rows: list[object]
        if isinstance(payload, list):
            rows = cast(list[object], payload)
        elif isinstance(payload, dict):
            payload_dict = cast(dict[str, object], payload)
            candidate = payload_dict.get("data")
            rows = cast(list[object], candidate) if isinstance(candidate, list) else []
        else:
            rows = []

        for row in rows:
            if not isinstance(row, dict):
                continue
            row_dict = cast(dict[str, object], row)
            row_token = str(
                row_dict.get("asset_id") or row_dict.get("token_id") or row_dict.get("assetId") or ""
            ).strip()
            if row_token and row_token != token:
                continue
            asks_obj = row_dict.get("asks")
            if not isinstance(asks_obj, list):
                continue
            asks = cast(list[object], asks_obj)
            prices = [
                self._coerce_float(
                    cast(dict[str, object], item).get("price") if isinstance(item, dict) else item,
                    default=-1.0,
                )
                for item in asks
            ]
            valid_prices = [price for price in prices if price > 0]
            if valid_prices:
                return min(valid_prices)
        return None

    @staticmethod
    def _normalize_order_price(price: float, tick_size: str = "0.01") -> float:
        tick = Decimal(tick_size)
        value = Decimal(str(price))
        normalized = value.quantize(tick, rounding=ROUND_DOWN)
        return float(normalized)

    @classmethod
    def _extract_min_size_from_error(cls, exc: Exception) -> float | None:
        message = str(exc)
        match = cls._MIN_SIZE_ERROR_RE.search(message)
        if not match:
            return None
        try:
            value = float(match.group(1))
        except (TypeError, ValueError):
            return None
        if value <= 0:
            return None
        return value

    @classmethod
    def _classify_market_like_skip_error(cls, error_text: str) -> tuple[str, str, str]:
        lowered = str(error_text or "").lower()
        if any(marker in lowered for marker in cls._INVALID_AMOUNT_MARKERS):
            return (
                "MARKET_LIKE_INVALID_ORDER_AMOUNT",
                "market-like order rejected: invalid amount precision",
                "[BTCA] market-like entry rejected (invalid amount precision): market=%s outcome=%s error=%s",
            )
        if any(marker in lowered for marker in cls._NO_MATCH_MARKERS):
            return (
                "MARKET_LIKE_NO_MATCH",
                "market-like did not match after retries",
                "[BTCA] market-like entry not filled after retries: market=%s outcome=%s error=%s",
            )
        return (
            "MARKET_LIKE_ORDER_FAILED",
            "market-like entry failed",
            "[BTCA] market-like entry failed: market=%s outcome=%s error=%s",
        )

    @classmethod
    def _ensure_min_marketable_buy_size(cls, *, size_shares: float, price: float) -> float:
        if size_shares <= 0 or price <= 0:
            return size_shares

        price_dec = Decimal(str(price))
        size_dec = Decimal(str(size_shares))

        # Reflect SDK truncation used in marketable BUY flow.
        rounded_size = size_dec.quantize(cls._CLOB_SIZE_STEP, rounding=ROUND_DOWN)
        maker_notional = (rounded_size * price_dec).quantize(cls._CLOB_NOTIONAL_STEP, rounding=ROUND_DOWN)
        if maker_notional >= cls._MARKETABLE_BUY_MIN_NOTIONAL_USDC:
            return size_shares

        required_size = (cls._MARKETABLE_BUY_MIN_NOTIONAL_USDC / price_dec).quantize(
            cls._CLOB_SIZE_STEP,
            rounding=ROUND_UP,
        )
        while (
            (required_size * price_dec).quantize(cls._CLOB_NOTIONAL_STEP, rounding=ROUND_DOWN)
            < cls._MARKETABLE_BUY_MIN_NOTIONAL_USDC
        ):
            required_size += cls._CLOB_SIZE_STEP

        return float(required_size)

    async def _submit_order(
        self,
        *,
        market_id: str,
        outcome: str,
        size_shares: float,
        price: float,
        token_id: str | None,
    ) -> str:
        # Fix 1: No CLOB client → return a local fallback ID (dev/test mode).
        if self._clob_client is None:
            self._fallback_order_idx += 1
            return f"btc-auto-{self._fallback_order_idx}"

        # Fix 1: Build a properly signed EIP-712 order using SignedOrderBuilder.
        # Without an order_builder, we cannot sign the order for live trading.
        if self._order_builder is None:
            raise RuntimeError(
                "BTCExecutor requires a SignedOrderBuilder for live order placement. "
                "Pass order_builder= when constructing BTCExecutor."
            )

        token = token_id or ""
        use_market_like = self._is_market_like_enabled()
        max_attempts = max(1, int(self._config.entry.market_like_fok_retry_attempts)) if use_market_like else 1
        retry_delay_sec = (
            max(0.0, float(self._config.entry.market_like_fok_retry_delay_ms) / 1000.0)
            if use_market_like
            else 0.0
        )
        order_type = "FOK" if use_market_like else "GTC"

        last_error: str | None = None
        for attempt in range(1, max_attempts + 1):
            try:
                # Build signed order (synchronous SDK call, wraps EIP-712 signing).
                signed_order = await asyncio.to_thread(
                    self._order_builder.build_limit_order,
                    LimitOrderRequest(
                        token_id=token,
                        side=outcome,  # "YES" → BUY YES token, "NO" → BUY NO token
                        price=price,
                        size=size_shares,
                    ),
                )
            except OrderBuilderError as exc:
                raise RuntimeError(f"Failed to build signed order: {exc}") from exc

            result = await self._clob_client.post_signed_order(
                signed_order,
                order_type=order_type,
                post_only=False,
            )
            if result.success:
                return str(result.order_id)

            last_error = str(result.error or "CLOB order failed")
            if attempt < max_attempts and retry_delay_sec > 0:
                await asyncio.sleep(retry_delay_sec)

        raise RuntimeError(last_error or "CLOB order failed")

    async def _fetch_market_snapshot(self, market_id: str) -> dict[str, Any] | None:
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            response = await client.get(f"{self._gamma_base}/markets", params={"id": market_id, "limit": "1"})
        if response.status_code != 200:
            return None
        payload = response.json()
        if isinstance(payload, list):
            payload_list = cast(list[object], payload)
            for item in payload_list:
                if isinstance(item, dict):
                    item_dict = cast(dict[str, object], item)
                    if str(item_dict.get("id")) == market_id:
                        return cast(dict[str, Any], item_dict)
            if payload_list and isinstance(payload_list[0], dict):
                return cast(dict[str, Any], payload_list[0])
            return None
        if isinstance(payload, dict):
            return cast(dict[str, Any], payload)
        return None

    def _resolve_winner(self, snapshot: dict[str, Any] | None) -> Literal["YES", "NO"] | None:
        if not snapshot:
            return None

        winner = str(snapshot.get("winner") or snapshot.get("outcome") or "").strip().lower()
        if winner in {"yes", "up"}:
            return "YES"
        if winner in {"no", "down"}:
            return "NO"

        outcomes = self._parse_json_list(snapshot.get("outcomes"))
        prices = self._parse_json_list(snapshot.get("outcomePrices"))
        normalized_outcomes = [str(item).strip().lower() for item in outcomes]
        if len(normalized_outcomes) >= 2 and len(prices) >= 2:
            if "yes" in normalized_outcomes and "no" in normalized_outcomes:
                yes_idx = normalized_outcomes.index("yes")
                no_idx = normalized_outcomes.index("no")
            elif "up" in normalized_outcomes and "down" in normalized_outcomes:
                yes_idx = normalized_outcomes.index("up")
                no_idx = normalized_outcomes.index("down")
            else:
                return None
            yes_price = self._coerce_float(prices[yes_idx], default=0.0)
            no_price = self._coerce_float(prices[no_idx], default=0.0)
            if yes_price >= 0.99:
                return "YES"
            if no_price >= 0.99:
                return "NO"
        return None

    def _persist_trade(
        self,
        *,
        position: Position,
        signal: SignalResult,
        status: str,
        session_id: str = "",  # Fix 3: always carry session linkage
    ) -> None:
        if not self._trades_storage_available:
            return
        item: dict[str, object] = {
            "pk": f"BTC_TRADE#{position.order_id}",
            "sk": "META",
            "trade_id": position.order_id,
            "session_id": session_id,  # Fix 3: linked to session
            "market_id": position.market_id,
            "outcome": position.outcome,
            "amount_usdc": position.amount_usdc,
            "entry_price": position.entry_price,
            "signal_score": signal.score,
            "signal_direction": signal.direction,
            "status": status,
            "placed_at": _utc_now().isoformat(),
        }
        try:
            self._trades_table.put_item(Item={key: _to_decimal(value) for key, value in item.items() if value is not None})
        except Exception as exc:
            self._trades_storage_available = False
            if "ResourceNotFoundException" in str(exc):
                return
            return

    def _persist_settlement(
        self,
        *,
        position: Position,
        pnl_usdc: float,
        winner: str,
    ) -> None:
        if not self._trades_storage_available:
            return
        try:
            self._trades_table.update_item(
                Key={"pk": f"BTC_TRADE#{position.order_id}", "sk": "META"},
                UpdateExpression="SET #status = :status, pnl_usdc = :pnl, settled_at = :settled_at, winner = :winner",
                ExpressionAttributeNames={"#status": "status"},
                ExpressionAttributeValues={
                    ":status": "SETTLED",
                    ":pnl": _to_decimal(float(pnl_usdc)),
                    ":settled_at": _utc_now().isoformat(),
                    ":winner": winner,
                },
            )
        except Exception as exc:
            self._trades_storage_available = False
            if "ResourceNotFoundException" in str(exc):
                return
            return

    @staticmethod
    def _parse_json_list(value: Any) -> list[Any]:
        if value is None:
            return []
        if isinstance(value, list):
            return cast(list[Any], value)
        if isinstance(value, str):
            text = value.strip()
            if not text:
                return []
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError:
                return []
            return cast(list[Any], parsed) if isinstance(parsed, list) else []
        return []

    @staticmethod
    def _coerce_float(value: Any, *, default: float) -> float:
        try:
            return float(value)
        except (TypeError, ValueError):
            return float(default)
