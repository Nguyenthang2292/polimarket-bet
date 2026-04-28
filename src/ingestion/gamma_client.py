from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import json
from typing import Any

import httpx

GAMMA_BASE = "https://gamma-api.polymarket.com"
PAGE_LIMIT = 500


@dataclass(frozen=True)
class RawMarket:
    market_id: str
    condition_id: str
    question: str
    yes_price: float
    liquidity: float
    volume: float
    closes_at: datetime
    token_yes: str
    token_no: str
    no_price: float = 0.0
    best_bid: float = 0.0
    best_ask: float = 0.0
    tags: frozenset[str] = field(default_factory=frozenset)
    game_start_time: datetime | None = None
    outcome_labels: tuple[str, ...] = ()


class GammaAPIError(Exception):
    """Raised when Gamma API calls fail."""


class PolymarketGammaClient:
    def __init__(self, timeout: float = 10.0) -> None:
        self._timeout = timeout

    async def fetch_markets(
        self,
        *,
        active_only: bool = True,
        order: str = "endDate",
        end_date_min: datetime | None = None,
        limit: int | None = None,
    ) -> list[RawMarket]:
        if limit is not None and limit <= 0:
            return []

        base_params: dict[str, str] = {}
        if active_only:
            base_params["active"] = "true"
            base_params["closed"] = "false"
        if order.strip():
            base_params["order"] = order
        if end_date_min is not None:
            base_params["end_date_min"] = end_date_min.isoformat()

        markets: list[RawMarket] = []
        offset = 0

        async with httpx.AsyncClient(timeout=self._timeout) as client:
            while True:
                remaining = None if limit is None else max(limit - len(markets), 0)
                if remaining == 0:
                    break
                page_limit = PAGE_LIMIT if remaining is None else max(1, min(PAGE_LIMIT, remaining))
                params = {
                    **base_params,
                    "limit": str(page_limit),
                    "offset": str(offset),
                }
                try:
                    response = await client.get(f"{GAMMA_BASE}/markets", params=params)
                except httpx.HTTPError as exc:
                    raise GammaAPIError(
                        f"Gamma /markets request failed: {_format_httpx_error(exc)}"
                    ) from exc

                if response.status_code != 200:
                    raise GammaAPIError(
                        f"Gamma /markets returned {response.status_code}: {response.text[:200]}"
                    )

                payload = response.json()
                if not isinstance(payload, list):
                    raise GammaAPIError("Gamma /markets returned invalid payload (expected list).")
                if not payload:
                    break

                for item in payload:
                    if not isinstance(item, dict):
                        continue
                    parsed = self._parse_raw(item)
                    if parsed is None:
                        continue
                    markets.append(parsed)
                    if limit is not None and len(markets) >= limit:
                        return markets[:limit]

                if len(payload) < page_limit:
                    break
                offset += len(payload)

        if limit is not None:
            return markets[:limit]
        return markets

    async def fetch_market_by_id(self, market_id: str) -> RawMarket | None:
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            try:
                response = await client.get(
                    f"{GAMMA_BASE}/markets",
                    params={"id": market_id, "limit": "1"},
                )
            except httpx.HTTPError as exc:
                raise GammaAPIError(
                    f"Gamma /markets?id= request failed: {_format_httpx_error(exc)}"
                ) from exc

        if response.status_code != 200:
            return None
        try:
            payload = response.json()
        except ValueError:
            return None
        row = payload[0] if isinstance(payload, list) and payload else None
        if not isinstance(row, dict):
            return None
        return self._parse_raw(row)

    def _parse_raw(self, payload: dict[str, Any]) -> RawMarket | None:
        market_id = str(payload.get("id") or "").strip()
        condition_id = str(payload.get("conditionId") or "").strip()
        question = self._extract_question(payload)
        if not market_id:
            return None
        if not question:
            question = market_id

        token_ids = self._parse_token_ids(payload.get("clobTokenIds"))
        if len(token_ids) < 2:
            return None
        outcome_labels = self._parse_outcome_labels(payload.get("outcomes"))

        closes_at = self._parse_closes_at(payload)
        if closes_at is None:
            return None
        game_start_time = self._parse_game_start_time(payload)

        best_bid_raw = payload.get("bestBid")
        best_ask_raw = payload.get("bestAsk")
        best_bid = self._coerce_float(best_bid_raw, default=0.0)
        best_ask = self._coerce_float(best_ask_raw, default=0.0)
        has_bid_ask = best_bid_raw is not None and best_ask_raw is not None

        yes_price = self._coerce_float(payload.get("outcomePrices"), index=0, default=-1.0)
        if not (0.0 <= yes_price <= 1.0):
            if has_bid_ask and 0.0 <= best_bid <= 1.0 and 0.0 <= best_ask <= 1.0:
                yes_price = (best_bid + best_ask) / 2.0
        if not (0.0 <= yes_price <= 1.0):
            return None
        no_price = self._coerce_float(
            payload.get("outcomePrices"),
            index=1,
            default=round(1.0 - yes_price, 6),
        )
        if not (0.0 <= no_price <= 1.0):
            no_price = round(1.0 - yes_price, 6)

        liquidity = self._coerce_float(payload.get("liquidity"), default=0.0)
        volume = self._coerce_float(
            payload.get("volume"),
            default=self._coerce_float(payload.get("volume24hr"), default=0.0),
        )
        tags = self._extract_tags(payload)

        return RawMarket(
            market_id=market_id,
            condition_id=condition_id,
            question=question,
            yes_price=yes_price,
            liquidity=liquidity,
            volume=volume,
            closes_at=closes_at,
            token_yes=token_ids[0],
            token_no=token_ids[1],
            no_price=no_price,
            best_bid=best_bid,
            best_ask=best_ask,
            tags=frozenset(tags),
            game_start_time=game_start_time,
            outcome_labels=tuple(outcome_labels),
        )

    @staticmethod
    def _extract_question(payload: dict[str, Any]) -> str:
        candidates = [
            payload.get("question"),
            payload.get("title"),
            payload.get("groupItemTitle"),
            payload.get("slug"),
        ]

        events = payload.get("events")
        if isinstance(events, list):
            for event in events:
                if isinstance(event, dict):
                    candidates.extend([event.get("title"), event.get("description"), event.get("slug")])

        for value in candidates:
            text = str(value or "").strip()
            if text:
                return text
        return ""

    @staticmethod
    def _parse_token_ids(raw_token_ids: Any) -> list[str]:
        token_ids = raw_token_ids
        if isinstance(raw_token_ids, str):
            try:
                token_ids = json.loads(raw_token_ids)
            except json.JSONDecodeError:
                return []
        if not isinstance(token_ids, list):
            return []
        parsed = [str(token_id).strip() for token_id in token_ids if str(token_id).strip()]
        if len(parsed) < 2:
            return []
        return parsed

    @staticmethod
    def _parse_outcome_labels(raw_outcomes: Any) -> list[str]:
        outcomes = raw_outcomes
        if isinstance(raw_outcomes, str):
            try:
                outcomes = json.loads(raw_outcomes)
            except json.JSONDecodeError:
                return []
        if not isinstance(outcomes, list):
            return []
        return [str(item).strip() for item in outcomes if str(item).strip()]

    @staticmethod
    def _coerce_float(value: Any, *, index: int | None = None, default: float = 0.0) -> float:
        target = value
        if index is not None:
            parsed_list: list[Any] = []
            if isinstance(value, list):
                parsed_list = value
            elif isinstance(value, str):
                try:
                    decoded = json.loads(value)
                except json.JSONDecodeError:
                    decoded = None
                if isinstance(decoded, list):
                    parsed_list = decoded
            if 0 <= index < len(parsed_list):
                target = parsed_list[index]
            else:
                return float(default)

        try:
            return float(target)
        except (TypeError, ValueError):
            return float(default)

    @staticmethod
    def _parse_closes_at(payload: dict[str, Any]) -> datetime | None:
        for key in ("endDate", "closesAt", "closeTime", "resolve_time"):
            raw = payload.get(key)
            if raw is None:
                continue
            try:
                return datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
            except ValueError:
                continue
        return None

    @staticmethod
    def _parse_game_start_time(payload: dict[str, Any]) -> datetime | None:
        candidates: list[Any] = [payload.get("gameStartTime"), payload.get("startTime")]
        events = payload.get("events")
        if isinstance(events, list):
            for event in events:
                if isinstance(event, dict):
                    candidates.extend([event.get("gameStartTime"), event.get("startTime")])

        for raw in candidates:
            if raw is None:
                continue
            try:
                return datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
            except ValueError:
                continue
        return None

    @classmethod
    def _extract_tags(cls, payload: dict[str, Any]) -> set[str]:
        tags: set[str] = set()
        raw_tags = payload.get("tags")
        if isinstance(raw_tags, dict):
            raw_tags = [raw_tags]

        if isinstance(raw_tags, str):
            tags.update(cls._coerce_tag_values(raw_tags))
            return tags

        if not isinstance(raw_tags, list):
            return tags

        for item in raw_tags:
            if isinstance(item, dict):
                tags.update(cls._coerce_tag_values(item.get("slug")))
                tags.update(cls._coerce_tag_values(item.get("id")))
                tags.update(cls._coerce_tag_values(item.get("tag_id")))
            else:
                tags.update(cls._coerce_tag_values(item))
        return tags

    @staticmethod
    def _coerce_tag_values(raw: Any) -> set[str]:
        if raw is None:
            return set()
        if isinstance(raw, (list, tuple, set)):
            out: set[str] = set()
            for item in raw:
                out.update(PolymarketGammaClient._coerce_tag_values(item))
            return out
        text = str(raw).strip().lower()
        if not text:
            return set()
        return {part.strip() for part in text.split(",") if part.strip()}


def _format_httpx_error(exc: httpx.HTTPError) -> str:
    message = str(exc).strip()
    if message:
        return message
    return type(exc).__name__
