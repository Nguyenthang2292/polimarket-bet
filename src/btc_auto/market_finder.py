from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, cast

import httpx


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(slots=True)
class Market:
    market_id: str
    question: str
    yes_price: float
    no_price: float
    yes_ratio_pct: float
    liquidity: float
    closes_at: datetime
    yes_token: str | None = None
    no_token: str | None = None


class BTCMarketFinder:
    SEARCH_KEYWORDS = ("bitcoin", "btc", "5 minute", "5-minute", "5min", "up", "down")

    def __init__(
        self,
        *,
        gamma_base_url: str = "https://gamma-api.polymarket.com",
        timeout: float = 10.0,
    ) -> None:
        self._base = gamma_base_url.rstrip("/")
        self._timeout = timeout
        self.last_skip_reason: str = ""

    async def find_active_market(self) -> Market | None:
        markets = await self._fetch_active_markets()
        now = _utc_now()
        candidates: list[tuple[datetime, Market]] = []
        for item in markets:
            parsed = self._parse_market(item, now)
            if parsed is None:
                continue
            candidates.append((parsed.closes_at, parsed))
        if not candidates:
            return None
        candidates.sort(key=lambda x: x[0])
        self.last_skip_reason = ""
        return candidates[0][1]

    async def get_market_snapshot(self, market_id: str) -> dict[str, Any] | None:
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            response = await client.get(f"{self._base}/markets", params={"id": market_id, "limit": "1"})
        if response.status_code != 200:
            return None
        payload = response.json()
        if isinstance(payload, list):
            payload_list = cast(list[Any], payload)
            for raw_item in payload_list:
                if not isinstance(raw_item, dict):
                    continue
                item = cast(dict[str, Any], raw_item)
                if str(item.get("id")) == market_id:
                    return item
            if payload_list and isinstance(payload_list[0], dict):
                return cast(dict[str, Any], payload_list[0])
            return None
        if isinstance(payload, dict):
            return cast(dict[str, Any], payload)
        return None

    async def _fetch_active_markets(self) -> list[dict[str, Any]]:
        params = {"active": "true", "closed": "false", "limit": "500"}
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            response = await client.get(f"{self._base}/markets", params=params)
        if response.status_code != 200:
            raise RuntimeError(f"Gamma /markets returned {response.status_code}")
        payload = response.json()
        if not isinstance(payload, list):
            return []
        payload_list = cast(list[Any], payload)
        return [cast(dict[str, Any], item) for item in payload_list if isinstance(item, dict)]

    def _parse_market(self, payload: dict[str, Any], now: datetime) -> Market | None:
        question = str(payload.get("question") or payload.get("title") or "").strip()
        if not self._is_btc_5m_market(question):
            self.last_skip_reason = "keyword"
            return None

        closes_at = self._parse_closes_at(payload)
        if closes_at is None:
            self.last_skip_reason = "missing_close_time"
            return None
        remaining = (closes_at - now).total_seconds()
        if remaining < 90:
            self.last_skip_reason = "too_close"
            return None
        if remaining > 7 * 60:
            self.last_skip_reason = "too_far"
            return None

        liquidity = self._coerce_float(payload.get("liquidity"), default=0.0)
        if liquidity < 50.0:
            self.last_skip_reason = "liquidity"
            return None

        outcomes = self._parse_json_list(payload.get("outcomes"))
        prices = self._parse_json_list(payload.get("outcomePrices"))
        if len(outcomes) < 2 or len(prices) < 2:
            self.last_skip_reason = "outcomes"
            return None

        yes_idx, no_idx = self._resolve_yes_no_indexes(outcomes)
        if yes_idx is None or no_idx is None:
            self.last_skip_reason = "yes_no_missing"
            return None

        yes_price = self._coerce_float(prices[yes_idx], default=-1.0)
        no_price = self._coerce_float(prices[no_idx], default=-1.0)
        if not (0.0 <= yes_price <= 1.0 and 0.0 <= no_price <= 1.0):
            self.last_skip_reason = "price_range"
            return None

        yes_token, no_token = self._resolve_tokens(payload, yes_idx, no_idx)
        return Market(
            market_id=str(payload.get("id") or ""),
            question=question,
            yes_price=yes_price,
            no_price=no_price,
            yes_ratio_pct=yes_price * 100.0,
            liquidity=liquidity,
            closes_at=closes_at,
            yes_token=yes_token,
            no_token=no_token,
        )

    def _is_btc_5m_market(self, text: str) -> bool:
        lowered = text.lower()
        has_asset = ("bitcoin" in lowered) or ("btc" in lowered)
        has_window = ("5 minute" in lowered) or ("5-minute" in lowered) or ("5min" in lowered)
        has_direction = ("up" in lowered) and ("down" in lowered)
        return has_asset and has_window and has_direction

    def _parse_closes_at(self, payload: dict[str, Any]) -> datetime | None:
        for key in ("endDate", "end_date_iso", "closesAt", "closeTime", "resolve_time"):
            raw = payload.get(key)
            if raw is None:
                continue
            try:
                dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
            except ValueError:
                continue
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt
        return None

    def _resolve_yes_no_indexes(self, outcomes: list[Any]) -> tuple[int | None, int | None]:
        normalized = [str(item).strip().lower() for item in outcomes]
        if "yes" in normalized and "no" in normalized:
            return normalized.index("yes"), normalized.index("no")
        up_idx = next((idx for idx, value in enumerate(normalized) if value == "up"), None)
        down_idx = next((idx for idx, value in enumerate(normalized) if value == "down"), None)
        return up_idx, down_idx

    def _resolve_tokens(
        self,
        payload: dict[str, Any],
        yes_idx: int,
        no_idx: int,
    ) -> tuple[str | None, str | None]:
        token_values = self._parse_json_list(payload.get("clobTokenIds"))
        if len(token_values) <= max(yes_idx, no_idx):
            return None, None
        yes_token = str(token_values[yes_idx]).strip()
        no_token = str(token_values[no_idx]).strip()
        return (yes_token or None), (no_token or None)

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
