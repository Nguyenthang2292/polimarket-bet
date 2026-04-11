from __future__ import annotations

import json
from typing import Any, cast

import httpx

from src.hedge.models import HedgeMarket
from src.iching.weighted_agents.polymarket_link import (
    GAMMA_BASE,
    PolymarketLinkResolver,
    is_supported_polymarket_link,
)


class HedgeResolverError(ValueError):
    """Raised when a market cannot be resolved into a valid 2-outcome hedge market."""


class HedgeResolver:
    def __init__(
        self,
        *,
        timeout: float = 10.0,
        gamma_base: str = GAMMA_BASE,
        link_resolver: PolymarketLinkResolver | None = None,
    ) -> None:
        self._timeout = timeout
        self._gamma_base = gamma_base.rstrip("/")
        self._link_resolver = link_resolver or PolymarketLinkResolver(timeout=timeout)

    async def resolve(self, market_link: str) -> HedgeMarket:
        raw_link = str(market_link or "").strip()
        if not raw_link:
            raise HedgeResolverError("Please enter a Polymarket link")
        if not is_supported_polymarket_link(raw_link):
            raise HedgeResolverError("Only polymarket.com links are supported")

        linked_market = await self._link_resolver.resolve(raw_link)

        async with httpx.AsyncClient(timeout=self._timeout) as client:
            response = await client.get(f"{self._gamma_base}/markets/{linked_market.market_id}")
        if response.status_code != 200:
            raise HedgeResolverError(
                f"Failed to resolve market metadata ({response.status_code})",
            )

        payload_obj: object = response.json()
        if not isinstance(payload_obj, dict):
            raise HedgeResolverError("Invalid market metadata payload")
        payload = cast(dict[str, Any], payload_obj)

        outcomes = self._parse_text_list(payload.get("outcomes"))
        if len(outcomes) != 2:
            raise HedgeResolverError("Only 2-outcome markets are supported")

        token_ids = self._parse_text_list(payload.get("clobTokenIds"))
        if len(token_ids) != 2:
            raise HedgeResolverError("Market is missing 2 tradable token ids")

        mapping = {
            outcomes[0]: token_ids[0],
            outcomes[1]: token_ids[1],
        }
        if not mapping[outcomes[0]] or not mapping[outcomes[1]]:
            raise HedgeResolverError("Missing token mapping for one or more outcomes")

        prices = self._parse_float_list(payload.get("outcomePrices"))
        if len(prices) == 2:
            outcome_prices = {
                outcomes[0]: prices[0],
                outcomes[1]: prices[1],
            }
        else:
            outcome_prices = {}

        question = str(payload.get("question") or linked_market.question or "").strip()
        slug = str(payload.get("slug") or linked_market.slug or "").strip()

        return HedgeMarket(
            input_link=raw_link,
            market_id=linked_market.market_id,
            slug=slug,
            question=question,
            outcome_labels=(outcomes[0], outcomes[1]),
            outcome_token_ids=mapping,
            outcome_prices=outcome_prices,
            is_live=bool(linked_market.is_live),
            closed=bool(linked_market.closed),
        )

    @staticmethod
    def _parse_text_list(raw: Any) -> list[str]:
        data = raw
        if isinstance(raw, str):
            text = raw.strip()
            if not text:
                return []
            try:
                data = json.loads(text)
            except (ValueError, json.JSONDecodeError):
                return []
        if not isinstance(data, list):
            return []
        values: list[str] = []
        for item in cast(list[object], data):
            text = str(item or "").strip()
            if text:
                values.append(text)
        return values

    @staticmethod
    def _parse_float_list(raw: Any) -> list[float]:
        data = raw
        if isinstance(raw, str):
            text = raw.strip()
            if not text:
                return []
            try:
                data = json.loads(text)
            except (ValueError, json.JSONDecodeError):
                return []
        if not isinstance(data, list):
            return []
        values: list[float] = []
        for item in cast(list[object], data):
            if not isinstance(item, (int, float, str)):
                return []
            try:
                values.append(float(item))
            except (TypeError, ValueError):
                return []
        return values

