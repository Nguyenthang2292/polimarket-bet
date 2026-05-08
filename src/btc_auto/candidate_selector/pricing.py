from __future__ import annotations

from typing import Any, cast

from src.btc_auto.market_finder import Market
from src.db.engine import get_table

from . import httpx


class CandidatePricingMixin:
    _fee_cache: dict[str, float]
    _clob_base: str
    _gamma_base: str
    _timeout: float
    _dca_table: Any | None
    _table_prefix: str | None
    _entry_price_cache: dict[str, float]

    def __getattr__(self, name: str) -> Any:
        raise AttributeError(name)

    async def _fetch_market_fee(self, market: Market) -> float:
        fee_cache = self._fee_cache_map()
        clob_base = self._clob_base_url()
        gamma_base = self._gamma_base_url()
        timeout = self._request_timeout()
        market_id = str(getattr(market, "market_id", "") or "")
        if market_id in fee_cache:
            return fee_cache[market_id]

        inline_fee = self._extract_fee_rate(market)
        if inline_fee is not None:
            fee_cache[market_id] = inline_fee
            return inline_fee

        fee_rate = 0.02
        token_id = str(getattr(market, "yes_token", "") or "").strip()
        if clob_base and token_id:
            try:
                async with httpx.AsyncClient(timeout=timeout) as client:
                    response = await client.get(
                        f"{clob_base}/fee-rate",
                        params={"token_id": token_id},
                    )
                if response.status_code == 200:
                    extracted = self._extract_fee_rate(response.json())
                    if extracted is not None:
                        fee_cache[market_id] = extracted
                        return extracted
            except Exception:
                pass

        condition_id = str(getattr(market, "condition_id", "") or "").strip()
        if clob_base and condition_id:
            try:
                async with httpx.AsyncClient(timeout=timeout) as client:
                    response = await client.get(f"{clob_base}/markets/{condition_id}")
                if response.status_code == 200:
                    extracted = self._extract_fee_rate(response.json())
                    if extracted is not None:
                        fee_cache[market_id] = extracted
                        return extracted
            except Exception:
                pass

        if not gamma_base:
            fee_cache[market_id] = fee_rate
            return fee_rate

        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                response = await client.get(
                    f"{gamma_base}/markets",
                    params={"id": market_id, "limit": "1"},
                )
            if response.status_code == 200:
                payload = response.json()
                snapshot: dict[str, Any] | None = None
                if isinstance(payload, list):
                    rows = cast(list[object], payload)
                    for item in rows:
                        if isinstance(item, dict) and str(item.get("id")) == market_id:
                            snapshot = cast(dict[str, Any], item)
                            break
                    if snapshot is None and rows and isinstance(rows[0], dict):
                        snapshot = cast(dict[str, Any], rows[0])
                elif isinstance(payload, dict):
                    snapshot = cast(dict[str, Any], payload)
                extracted = self._extract_fee_rate(snapshot)
                if extracted is not None:
                    fee_rate = extracted
        except Exception:
            fee_rate = 0.02

        fee_cache[market_id] = fee_rate
        return fee_rate

    async def _read_dca_state(self, market_id: str, side: str) -> dict[str, Any] | None:
        try:
            table: Any = self._resolve_dca_table()
            response = table.get_item(Key={"pk": f"DCA#{market_id}#{side}", "sk": "STATE"})
            item = response.get("Item") if isinstance(response, dict) else None
            return cast(dict[str, Any], item) if isinstance(item, dict) else None
        except Exception:
            return None

    def _resolve_dca_table(self) -> Any:
        table = getattr(self, "_dca_table", None)
        if table is None:
            table = get_table("btc_auto_dca_state", prefix=self._table_prefix_value())
            self._dca_table = table
        return table

    @staticmethod
    def _extract_fee_rate(payload: Any) -> float | None:
        if payload is None:
            return None
        candidates: list[Any] = []
        for key in (
            "base_fee",
            "baseFee",
            "taker_base_fee",
            "takerBaseFee",
            "taker_fee",
            "takerFee",
            "fee_rate",
            "feeRate",
        ):
            candidates.append(getattr(payload, key, None))
            if isinstance(payload, dict):
                candidates.append(payload.get(key))
        if isinstance(payload, dict):
            fees = payload.get("fees")
            if isinstance(fees, dict):
                candidates.extend(
                    [
                        fees.get("taker_base_fee"),
                        fees.get("takerBaseFee"),
                        fees.get("taker"),
                    ]
                )
        for raw in candidates:
            try:
                value = float(raw)
            except (TypeError, ValueError):
                continue
            if value >= 0.0:
                return value
        return None

    @staticmethod
    def _coerce_float(value: Any, *, default: float) -> float:
        try:
            return float(value)
        except (TypeError, ValueError):
            return float(default)

    async def _resolve_entry_price_for_signal(self, direction: str, market: Market) -> tuple[float, str]:
        fallback_price = self._entry_price_for_signal(direction, market)
        token_id = self._token_for_signal(direction, market)
        clob_base = self._clob_base_url()
        if not clob_base or not token_id:
            return fallback_price, "market_snapshot"

        entry_price_cache = self._entry_price_cache_map()
        cached = entry_price_cache.get(token_id)
        if cached is not None:
            return cached, "clob_price_sell"

        try:
            async with httpx.AsyncClient(timeout=self._request_timeout()) as client:
                response = await client.get(
                    f"{clob_base}/price",
                    params={"token_id": token_id, "side": "SELL"},
                )
            if response.status_code != 200:
                return fallback_price, "market_snapshot"
            payload = response.json()
        except Exception:
            return fallback_price, "market_snapshot"

        raw_price = payload.get("price") if isinstance(payload, dict) else None
        try:
            if raw_price is None:
                raise TypeError("missing price")
            price = float(cast(Any, raw_price))
        except (TypeError, ValueError):
            return fallback_price, "market_snapshot"
        if not (0.0 < price <= 1.0):
            return fallback_price, "market_snapshot"

        entry_price_cache[token_id] = price
        return price, "clob_price_sell"

    def _fee_cache_map(self) -> dict[str, float]:
        cache = getattr(self, "_fee_cache", None)
        if not isinstance(cache, dict):
            cache = {}
            self._fee_cache = cache
        return cast(dict[str, float], cache)

    def _entry_price_cache_map(self) -> dict[str, float]:
        cache = getattr(self, "_entry_price_cache", None)
        if not isinstance(cache, dict):
            cache = {}
            self._entry_price_cache = cache
        return cast(dict[str, float], cache)

    def _clob_base_url(self) -> str:
        return str(getattr(self, "_clob_base", "") or "")

    def _gamma_base_url(self) -> str:
        return str(getattr(self, "_gamma_base", "") or "")

    def _request_timeout(self) -> float:
        return self._coerce_float(getattr(self, "_timeout", 10.0), default=10.0)

    def _table_prefix_value(self) -> str | None:
        raw = getattr(self, "_table_prefix", None)
        if raw is None:
            return None
        return str(raw)

    @staticmethod
    def _token_for_signal(direction: str, market: Market) -> str | None:
        if str(direction).upper() == "DOWN":
            return str(market.no_token or "").strip() or None
        return str(market.yes_token or "").strip() or None

    @staticmethod
    def _entry_price_for_signal(direction: str, market: Market) -> float:
        if str(direction).upper() == "DOWN":
            return float(market.no_price)
        return float(market.yes_price)
