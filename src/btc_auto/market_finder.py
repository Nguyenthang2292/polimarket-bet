from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, cast

import httpx

from src.btc_auto import BTCAutoConfig
from src.ingestion.gamma_client import GammaAPIError, PolymarketGammaClient, RawMarket

_LOGGER = logging.getLogger(__name__)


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
    asset_code: str | None = None
    ccxt_symbol: str | None = None
    condition_id: str | None = None
    minimum_order_size: float | None = None
    minimum_tick_size: float | None = None
    neg_risk: bool = False
    strike_price: float | None = None
    strike_source: str | None = None


class BTCMarketFinder:
    ASSET_ALIASES: dict[str, tuple[str, ...]] = {
        "BTC": ("bitcoin", "btc"),
        "ETH": ("ethereum", "eth"),
        "SOL": ("solana", "sol"),
        "XRP": ("ripple", "xrp"),
        "DOGE": ("dogecoin", "doge"),
        "BNB": ("bnb", "binance coin", "binancecoin"),
        "HYPE": ("hype", "hyperliquid"),
        "LINK": ("chainlink", "link"),
        "ENA": ("ethena", "ena"),
        "PENGU": ("pengu", "pudgy penguins"),
    }
    CCXT_SYMBOL_MAP: dict[str, str] = {
        "BTC": "BTC/USDT",
        "ETH": "ETH/USDT",
        "SOL": "SOL/USDT",
        "XRP": "XRP/USDT",
        "DOGE": "DOGE/USDT",
        "BNB": "BNB/USDT",
        "HYPE": "HYPE/USDT",
        "LINK": "LINK/USDT",
        "ENA": "ENA/USDT",
        "PENGU": "PENGU/USDT",
    }
    _INTRADAY_RANGE_RE = re.compile(
        r"\b\d{1,2}:\d{2}\s*(?:am|pm)\s*-\s*\d{1,2}:\d{2}\s*(?:am|pm)\b",
        re.IGNORECASE,
    )
    _SUPPORTED_MARKET_WINDOW_RE = re.compile(
        r"\b(?:5|15)\s*minute\b|\b(?:5|15)-minute\b|\b(?:5|15)\s*min\b|\b(?:5|15)min\b",
        re.IGNORECASE,
    )
    _STRIKE_CONTEXT_RE = re.compile(
        r"\b(?:above|over|below|under|at|than)\s*\$?\s*([0-9][0-9,]*(?:\.[0-9]+)?)\b",
        re.IGNORECASE,
    )
    _STRIKE_NUMBER_RE = re.compile(r"\$?\s*([0-9][0-9,]{3,}(?:\.[0-9]+)?)")

    def __init__(
        self,
        *,
        config: BTCAutoConfig | None = None,
        gamma_base_url: str = "https://gamma-api.polymarket.com",
        timeout: float = 10.0,
        gamma_client: PolymarketGammaClient | None = None,
        gamma_scan_limit: int = 1000,
    ) -> None:
        self._config = config or BTCAutoConfig()
        self._base = gamma_base_url.rstrip("/")
        self._timeout = timeout
        self._gamma = gamma_client or PolymarketGammaClient(timeout=timeout)
        self._gamma_scan_limit = max(1, int(gamma_scan_limit))
        self.last_skip_reason: str = ""
        self.last_cycle_stats: dict[str, Any] = {
            "gamma_markets": 0,
            "parsed_markets": 0,
            "symbol_candidates": 0,
            "reject_counts": {},
        }

    async def find_active_markets(self) -> list[Market]:
        raw_markets = await self._fetch_raw_markets()
        markets = [self._raw_to_payload(item) for item in raw_markets]
        now = _utc_now()
        parsed: list[Market] = []

        reject_counts: dict[str, int] = {}
        self.last_cycle_stats = {
            "gamma_markets": len(markets),
            "parsed_markets": 0,
            "symbol_candidates": 0,
            "reject_counts": reject_counts,
        }

        for item in markets:
            normalized = self._parse_market(item, now)
            if normalized is None:
                reason = self.last_skip_reason or "unknown"
                reject_counts[reason] = reject_counts.get(reason, 0) + 1
                continue
            parsed.append(normalized)

        self.last_cycle_stats["parsed_markets"] = len(parsed)

        if not parsed:
            _LOGGER.warning(
                "[BTCA] gamma_markets=%d parsed=0 reject_breakdown=%s",
                len(markets),
                reject_counts,
            )
            if reject_counts.get("keyword", 0) == len(markets) and markets:
                samples = [
                    str(m.get("question") or m.get("title") or "")
                    for m in markets[:5]
                ]
                _LOGGER.warning("[BTCA] sample questions: %s", samples)
        else:
            _LOGGER.debug(
                "[BTCA] gamma_markets=%d parsed=%d",
                len(markets),
                len(parsed),
            )

        return parsed

    async def find_symbol_candidates(self) -> list[Market]:
        markets = await self.find_active_markets()
        if not markets:
            self.last_skip_reason = "no_valid_market"
            return []

        grouped: dict[str, list[Market]] = {}
        for market in markets:
            symbol = str(market.ccxt_symbol or "").strip().upper()
            if not symbol:
                continue
            grouped.setdefault(symbol, []).append(market)

        candidates: list[Market] = []
        for symbol, symbol_markets in grouped.items():
            selected = self._select_symbol_market(symbol_markets)
            if selected is not None:
                candidates.append(selected)

        candidates.sort(key=lambda m: str(m.ccxt_symbol or ""))
        self.last_cycle_stats["symbol_candidates"] = len(candidates)
        if not candidates:
            self.last_skip_reason = "no_symbol_candidate"
        else:
            self.last_skip_reason = ""
        return candidates

    async def find_active_market(self) -> Market | None:
        candidates = await self.find_symbol_candidates()
        if not candidates:
            return None

        fallback_symbol = str(self._config.signal.symbol or "").strip().upper()
        if fallback_symbol:
            for market in candidates:
                if str(market.ccxt_symbol or "").upper() == fallback_symbol:
                    return market

        # Backward-compatible fallback: if the configured symbol is not found,
        # return the earliest-closing candidate from any symbol. This is an
        # intentional behavior change from the original (which returned None) —
        # it preserves liveness when Polymarket doesn't have the configured symbol
        # active. Callers that need strict symbol matching should use
        # find_symbol_candidates() and filter themselves.
        candidates.sort(key=lambda m: (m.closes_at, -m.liquidity, m.market_id))
        return candidates[0]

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

    async def _fetch_raw_markets(self) -> list[RawMarket]:
        try:
            return await self._gamma.fetch_markets(
                active_only=True,
                order="endDate",
                end_date_min=_utc_now(),
                limit=self._gamma_scan_limit,
            )
        except GammaAPIError as exc:
            raise RuntimeError(str(exc)) from exc

    @staticmethod
    def _raw_to_payload(market: RawMarket | dict[str, Any]) -> dict[str, Any]:
        if isinstance(market, dict):
            return market

        yes_price = min(max(float(market.yes_price), 0.0), 1.0)
        no_price = min(max(1.0 - yes_price, 0.0), 1.0)
        return {
            "id": market.market_id,
            "conditionId": market.condition_id,
            "question": market.question,
            "endDate": market.closes_at.isoformat(),
            "liquidity": market.liquidity,
            "outcomes": json.dumps(["Yes", "No"]),
            "outcomePrices": json.dumps([yes_price, no_price]),
            "clobTokenIds": json.dumps([market.token_yes, market.token_no]),
        }

    def _parse_market(self, payload: dict[str, Any], now: datetime) -> Market | None:
        question = str(payload.get("question") or payload.get("title") or "").strip()
        if not self._is_supported_up_down_market(question):
            self.last_skip_reason = "keyword"
            return None

        asset_code = self._extract_asset_code(question)
        if not asset_code:
            self.last_skip_reason = "asset_ambiguous"
            return None
        ccxt_symbol = self.CCXT_SYMBOL_MAP.get(asset_code)
        if not ccxt_symbol:
            self.last_skip_reason = "asset_unmapped"
            return None

        closes_at = self._parse_closes_at(payload)
        if closes_at is None:
            self.last_skip_reason = "missing_close_time"
            return None

        remaining = int((closes_at - now).total_seconds())
        min_sec = int(self._config.market_selection.close_window_min_sec)
        max_sec = int(self._config.market_selection.close_window_max_sec)
        if remaining < min_sec:
            self.last_skip_reason = "too_close"
            return None
        if remaining > max_sec:
            self.last_skip_reason = "too_far"
            return None

        liquidity = self._coerce_float(payload.get("liquidity"), default=0.0)
        if liquidity < float(self._config.market_selection.min_liquidity):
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
        if yes_token is None or no_token is None:
            self.last_skip_reason = "missing_tokens"
            return None
        strike_price, strike_source = self._resolve_strike_price(payload, question)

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
            asset_code=asset_code,
            ccxt_symbol=ccxt_symbol,
            condition_id=str(payload.get("conditionId") or payload.get("condition_id") or "").strip() or None,
            minimum_order_size=self._optional_positive_float(
                payload.get("minimum_order_size", payload.get("minimumOrderSize"))
            ),
            minimum_tick_size=self._optional_positive_float(
                payload.get("minimum_tick_size", payload.get("minimumTickSize"))
            ),
            neg_risk=bool(payload.get("negRisk") or payload.get("neg_risk") or False),
            strike_price=strike_price,
            strike_source=strike_source,
        )

    def _is_supported_up_down_market(self, text: str) -> bool:
        lowered = text.lower()
        has_supported_window = bool(self._SUPPORTED_MARKET_WINDOW_RE.search(lowered))
        has_intraday_range = bool(self._INTRADAY_RANGE_RE.search(lowered))
        has_direction = ("up" in lowered) and ("down" in lowered)
        return has_direction and (has_supported_window or has_intraday_range)

    def _extract_asset_code(self, text: str) -> str | None:
        lowered = text.lower()
        matches: list[str] = []
        for asset_code, aliases in self.ASSET_ALIASES.items():
            for alias in aliases:
                if re.search(rf"\b{re.escape(alias)}\b", lowered):
                    matches.append(asset_code)
                    break

        unique = sorted(set(matches))
        if len(unique) != 1:
            return None
        return unique[0]

    def _select_symbol_market(self, markets: list[Market]) -> Market | None:
        if not markets:
            return None
        markets.sort(key=lambda m: (m.closes_at, -m.liquidity, m.market_id))
        return markets[0]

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

    def _resolve_strike_price(
        self,
        payload: dict[str, Any],
        question: str,
    ) -> tuple[float | None, str | None]:
        for key in (
            "strike",
            "strike_price",
            "strikePrice",
            "target",
            "target_price",
            "targetPrice",
        ):
            value = self._optional_positive_float(payload.get(key))
            if value is not None:
                return value, f"payload:{key}"

        context_match = self._STRIKE_CONTEXT_RE.search(question)
        if context_match is not None:
            value = self._optional_positive_float(context_match.group(1).replace(",", ""))
            if value is not None:
                return value, "question_context"

        number_match = self._STRIKE_NUMBER_RE.search(question)
        if number_match is not None:
            value = self._optional_positive_float(number_match.group(1).replace(",", ""))
            if value is not None:
                return value, "question_number"

        return None, None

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

    @staticmethod
    def _optional_positive_float(value: Any) -> float | None:
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        return number if number > 0.0 else None
