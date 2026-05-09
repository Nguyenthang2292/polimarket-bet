from __future__ import annotations

import json
import re
from decimal import Decimal, ROUND_DOWN, ROUND_UP
from typing import TYPE_CHECKING, Any, Literal, cast

import httpx

if TYPE_CHECKING:
    from src.btc_auto import BTCAutoConfig
    from src.btc_auto.executor_modules.types import _CLOBClientLike


class MarketDataMixin:
    # Type annotations for attributes defined in BTCExecutor (parent class)
    _DEFAULT_MIN_SHARES: float
    _clob_client: _CLOBClientLike | None
    _timeout: float
    _tick_size_cache: dict[str, str]
    _clob_market_info_cache: dict[str, dict[str, Any]]
    _config: BTCAutoConfig
    _gamma_base: str
    _MIN_SIZE_ERROR_RE: re.Pattern[str]
    _INVALID_AMOUNT_MARKERS: tuple[str, ...]
    _NO_MATCH_MARKERS: tuple[str, ...]
    _CLOB_SIZE_STEP: Decimal
    _CLOB_NOTIONAL_STEP: Decimal
    _MARKETABLE_BUY_MIN_NOTIONAL_USDC: Decimal
    def _resolve_min_shares(self, market: Any, clob_market_info: dict[str, Any] | None = None) -> float:
            raw_candidates = [
                getattr(market, "min_shares", None),
                getattr(market, "min_size", None),
                getattr(market, "minimum_size", None),
                getattr(market, "order_min_size", None),
                getattr(market, "minimum_order_size", None),
            ]
            if clob_market_info:
                raw_candidates.extend(
                    [
                        clob_market_info.get("minimum_order_size"),
                        clob_market_info.get("minimumOrderSize"),
                        clob_market_info.get("min_size"),
                    ]
                )
            for raw in raw_candidates:
                value = MarketDataMixin._coerce_float(raw, default=-1.0)
                if value > 0:
                    return value
            return float(self._DEFAULT_MIN_SHARES)

    async def _resolve_tick_size(
            self,
            *,
            market: Any,
            token_id: str | None,
            clob_market_info: dict[str, Any] | None = None,
        ) -> str:
            raw_candidates = [
                getattr(market, "minimum_tick_size", None),
                getattr(market, "tick_size", None),
                getattr(market, "minimumTickSize", None),
            ]
            if clob_market_info:
                raw_candidates.extend(
                    [
                        clob_market_info.get("minimum_tick_size"),
                        clob_market_info.get("minimumTickSize"),
                        clob_market_info.get("tick_size"),
                    ]
                )
            for raw in raw_candidates:
                tick = MarketDataMixin._normalize_tick_size_value(raw)
                if tick is not None:
                    return tick

            fetched = await self._fetch_tick_size(token_id=token_id)
            return fetched or "0.01"

    def _resolve_neg_risk(self, *, market: Any, clob_market_info: dict[str, Any] | None = None) -> bool:
            raw = getattr(market, "neg_risk", None)
            if bool(raw):
                return True
            if clob_market_info is not None:
                return bool(clob_market_info.get("neg_risk") or clob_market_info.get("negRisk") or False)
            return False

    def _clob_market_not_accepting_reason(self, clob_market_info: dict[str, Any] | None) -> str | None:
            if clob_market_info is None:
                return None

            closed = self._optional_bool(clob_market_info.get("closed"))
            if closed is True:
                return "closed"

            active = self._optional_bool(clob_market_info.get("active"))
            if active is False:
                return "inactive"

            accepting_orders = self._optional_bool(
                clob_market_info.get("accepting_orders", clob_market_info.get("acceptingOrders"))
            )
            if accepting_orders is False:
                return "not_accepting_orders"

            order_book_enabled = self._optional_bool(
                clob_market_info.get("enable_order_book", clob_market_info.get("enableOrderBook"))
            )
            if order_book_enabled is False:
                return "order_book_disabled"

            return None

    @staticmethod
    def _optional_bool(value: Any) -> bool | None:
            if isinstance(value, bool):
                return value
            if value is None:
                return None
            text = str(value).strip().lower()
            if text in {"true", "1", "yes"}:
                return True
            if text in {"false", "0", "no"}:
                return False
            return None

    async def _fetch_tick_size(self, *, token_id: str | None) -> str | None:
            token = str(token_id or "").strip()
            if not token:
                return None
            if token in self._tick_size_cache:
                return self._tick_size_cache[token]
            clob_client = self._clob_client
            host = str(getattr(clob_client, "host", "") or "").rstrip("/") if clob_client is not None else ""
            if not host:
                return None
            try:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    response = await client.get(f"{host}/tick-size", params={"token_id": token})
                if response.status_code != 200:
                    return None
                payload = response.json()
            except Exception:
                return None
            if not isinstance(payload, dict):
                return None
            tick = MarketDataMixin._normalize_tick_size_value(payload.get("minimum_tick_size") or payload.get("minimumTickSize"))
            if tick is not None:
                self._tick_size_cache[token] = tick
            return tick

    async def _fetch_clob_market_info(self, market: Any) -> dict[str, Any] | None:
            condition_id = str(getattr(market, "condition_id", "") or "").strip()
            if not condition_id:
                return None
            if condition_id in self._clob_market_info_cache:
                return self._clob_market_info_cache[condition_id]
            clob_client = self._clob_client
            host = str(getattr(clob_client, "host", "") or "").rstrip("/") if clob_client is not None else ""
            if not host:
                return None
            try:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    response = await client.get(f"{host}/markets/{condition_id}")
                if response.status_code != 200:
                    return None
                payload = response.json()
            except Exception:
                return None
            if not isinstance(payload, dict):
                return None
            info = cast(dict[str, Any], payload)
            self._clob_market_info_cache[condition_id] = info
            return info

    @staticmethod
    def _normalize_tick_size_value(value: Any) -> str | None:
            try:
                number = Decimal(str(value))
            except Exception:
                return None
            allowed = {Decimal("0.1"), Decimal("0.01"), Decimal("0.001"), Decimal("0.0001")}
            if number in allowed:
                return format(number, "f")
            return None

    def _is_market_like_enabled(self, execution_mode: str | None = None) -> bool:
            mode = str(execution_mode or self._config.entry.execution_mode).strip().lower()
            return mode == "market_like_fok"

    async def _resolve_market_like_price(
            self,
            *,
            token_id: str | None,
            fallback_price: float,
            tick_size: str = "0.01",
        ) -> float:
            best_ask = await self._fetch_best_ask(token_id=token_id)
            if best_ask is None or best_ask <= 0:
                return fallback_price

            try:
                tick = float(Decimal(str(tick_size)))
            except Exception:
                tick = 0.01
            if tick <= 0.0:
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
                    MarketDataMixin._coerce_float(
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

    def _extract_min_size_from_error(self, exc: Exception) -> float | None:
            message = str(exc)
            match = self._MIN_SIZE_ERROR_RE.search(message)
            if not match:
                return None
            try:
                value = float(match.group(1))
            except (TypeError, ValueError):
                return None
            if value <= 0:
                return None
            return value

    def _classify_market_like_skip_error(self, error_text: str) -> tuple[str, str, str]:
            lowered = str(error_text or "").lower()
            if any(marker in lowered for marker in self._INVALID_AMOUNT_MARKERS):
                return (
                    "MARKET_LIKE_INVALID_ORDER_AMOUNT",
                    "market-like order rejected: invalid amount precision",
                    "[BTCA] market-like entry rejected (invalid amount precision): market=%s outcome=%s error=%s",
                )
            if any(marker in lowered for marker in self._NO_MATCH_MARKERS):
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

    def _ensure_min_marketable_buy_size(self, *, size_shares: float, price: float) -> float:
            if size_shares <= 0 or price <= 0:
                return size_shares

            price_dec = Decimal(str(price))
            size_dec = Decimal(str(size_shares))

            # Reflect SDK truncation used in marketable BUY flow.
            rounded_size = size_dec.quantize(self._CLOB_SIZE_STEP, rounding=ROUND_DOWN)
            maker_notional = (rounded_size * price_dec).quantize(self._CLOB_NOTIONAL_STEP, rounding=ROUND_DOWN)
            if maker_notional >= self._MARKETABLE_BUY_MIN_NOTIONAL_USDC:
                return size_shares

            required_size = (self._MARKETABLE_BUY_MIN_NOTIONAL_USDC / price_dec).quantize(
                self._CLOB_SIZE_STEP,
                rounding=ROUND_UP,
            )
            while (
                (required_size * price_dec).quantize(self._CLOB_NOTIONAL_STEP, rounding=ROUND_DOWN)
                < self._MARKETABLE_BUY_MIN_NOTIONAL_USDC
            ):
                required_size += self._CLOB_SIZE_STEP

            return float(required_size)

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

            outcomes = MarketDataMixin._parse_json_list(snapshot.get("outcomes"))
            prices = MarketDataMixin._parse_json_list(snapshot.get("outcomePrices"))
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
                yes_price = MarketDataMixin._coerce_float(prices[yes_idx], default=0.0)
                no_price = MarketDataMixin._coerce_float(prices[no_idx], default=0.0)
                if yes_price >= 0.99:
                    return "YES"
                if no_price >= 0.99:
                    return "NO"
            return None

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
