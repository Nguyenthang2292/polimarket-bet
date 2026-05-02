from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_DOWN
from typing import Any

import httpx
import structlog

from src.events.schemas import TradeDecisionEvent
from src.execution.trade_executor import ExecutionQuote

logger = structlog.get_logger()

GAMMA_BASE = "https://gamma-api.polymarket.com"
CLOB_BASE = "https://clob.polymarket.com"

# Entry prices outside this range indicate near-certain losers (lottery tickets)
# and should never be entered regardless of Grok signal.
MIN_ENTRY_PRICE = 0.05
MAX_ENTRY_PRICE = 0.95


class QuoteResolutionError(Exception):
    """Raised when market metadata or executable quote cannot be resolved."""


@dataclass(frozen=True)
class ResolvedMarket:
    token_id: str
    tick_size: str
    min_size: float
    neg_risk: bool
    best_bid: float | None
    best_ask: float | None


class PolymarketQuoteResolver:
    def __init__(
        self,
        gamma_base: str = GAMMA_BASE,
        clob_base: str = CLOB_BASE,
        timeout: float = 10.0,
    ):
        self.gamma_base = gamma_base.rstrip("/")
        self.clob_base = clob_base.rstrip("/")
        self.timeout = timeout

    async def resolve(self, decision: TradeDecisionEvent) -> ExecutionQuote:
        if decision.side not in {"YES", "NO"}:
            raise QuoteResolutionError(f"Unsupported decision side: {decision.side}")

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            market = await self._fetch_market(client, decision.market_id)
            resolved_market = self._resolve_market_metadata(market, decision.side)
            midpoint = await self._fetch_midpoint(client, resolved_market.token_id)

        price, price_source = self._select_anchor_price(
            best_bid=resolved_market.best_bid,
            best_ask=resolved_market.best_ask,
            tick_size=resolved_market.tick_size,
            midpoint=midpoint,
        )
        if price is None:
            raise QuoteResolutionError("Unable to determine maker-safe executable price (best bid missing).")
        if not (0.0 < price < 1.0):
            raise QuoteResolutionError(f"Resolved price out of range: {price}")
        if not (MIN_ENTRY_PRICE <= price <= MAX_ENTRY_PRICE):
            raise QuoteResolutionError(
                f"Entry price {price:.4f} outside tradable range "
                f"[{MIN_ENTRY_PRICE}, {MAX_ENTRY_PRICE}] — market too one-sided."
            )
        normalized_price = _normalize_price_to_tick(price, resolved_market.tick_size)
        if not (0.0 < normalized_price < 1.0):
            raise QuoteResolutionError(f"Normalized price out of range: {normalized_price}")
        if not (MIN_ENTRY_PRICE <= normalized_price <= MAX_ENTRY_PRICE):
            raise QuoteResolutionError(
                f"Normalized entry price {normalized_price:.4f} outside tradable range "
                f"[{MIN_ENTRY_PRICE}, {MAX_ENTRY_PRICE}] — market too one-sided."
            )

        return ExecutionQuote(
            token_id=resolved_market.token_id,
            price=normalized_price,
            tick_size=resolved_market.tick_size,
            min_size=resolved_market.min_size,
            neg_risk=resolved_market.neg_risk,
            best_bid=resolved_market.best_bid,
            best_ask=resolved_market.best_ask,
            midpoint=midpoint,
            price_source=price_source,
        )

    async def _fetch_market(self, client: httpx.AsyncClient, market_id: str) -> dict[str, Any]:
        response = await client.get(f"{self.gamma_base}/markets/{market_id}")
        if response.status_code != 200:
            raise QuoteResolutionError(
                f"Gamma market lookup failed {response.status_code}: {response.text[:200]}",
            )

        payload = response.json()
        if not isinstance(payload, dict):
            raise QuoteResolutionError("Gamma market payload is invalid.")

        return payload

    @staticmethod
    def _resolve_market_metadata(market: dict[str, Any], side: str) -> ResolvedMarket:
        import json as _json

        token_ids = market.get("clobTokenIds") or market.get("clob_token_ids")
        # Polymarket API sometimes returns clobTokenIds as a JSON-encoded string
        if isinstance(token_ids, str):
            try:
                token_ids = _json.loads(token_ids)
            except (ValueError, _json.JSONDecodeError):
                token_ids = None
        if not isinstance(token_ids, list) or len(token_ids) < 2:
            raise QuoteResolutionError("Market missing clobTokenIds.")

        token_id = str(token_ids[0] if side == "YES" else token_ids[1])
        tick_size = str(market.get("minimum_tick_size") or market.get("minimumTickSize") or "0.01")
        min_size = PolymarketQuoteResolver._parse_float(
            market.get("orderMinSize") or market.get("order_min_size") or market.get("minSize")
        ) or 0.0
        neg_risk = bool(market.get("neg_risk", market.get("negRisk", False)))
        best_bid, best_ask = PolymarketQuoteResolver._resolve_top_of_book(market, side)

        return ResolvedMarket(
            token_id=token_id,
            tick_size=tick_size,
            min_size=min_size,
            neg_risk=neg_risk,
            best_bid=best_bid,
            best_ask=best_ask,
        )

    async def _fetch_midpoint(self, client: httpx.AsyncClient, token_id: str) -> float | None:
        response = await client.get(
            f"{self.clob_base}/midpoint",
            params={"token_id": token_id},
        )

        if response.status_code != 200:
            logger.warning(
                "execution.midpoint_unavailable",
                token_id=token_id,
                status_code=response.status_code,
            )
            return None

        payload = response.json()
        candidates = []
        if isinstance(payload, dict):
            candidates = [
                payload.get("mid"),
                payload.get("midpoint"),
                payload.get("price"),
                payload.get("value"),
            ]

        for candidate in candidates:
            try:
                if candidate is None:
                    continue
                return float(candidate)
            except (TypeError, ValueError):
                continue
        return None

    @staticmethod
    def _resolve_top_of_book(market: dict[str, Any], side: str) -> tuple[float | None, float | None]:
        yes_best_bid = PolymarketQuoteResolver._parse_float(market.get("bestBid"))
        yes_best_ask = PolymarketQuoteResolver._parse_float(market.get("bestAsk"))

        if side == "YES":
            return yes_best_bid, yes_best_ask

        # For NO side, derive top-of-book from YES book using complement pricing.
        no_best_bid = (1.0 - yes_best_ask) if yes_best_ask is not None else None
        no_best_ask = (1.0 - yes_best_bid) if yes_best_bid is not None else None
        return no_best_bid, no_best_ask

    @staticmethod
    def _select_anchor_price(
        *,
        best_bid: float | None,
        best_ask: float | None,
        tick_size: str,
        midpoint: float | None,
    ) -> tuple[float | None, str]:
        if best_bid is not None:
            tick = float(_normalize_tick_size_decimal(tick_size))
            if best_ask is not None:
                post_only_cap = best_ask - tick
                if post_only_cap <= 0:
                    return None, "unavailable"
                if best_bid > post_only_cap:
                    return post_only_cap, "best_bid_post_only_cap"
            return best_bid, "best_bid"
        if best_ask is not None:
            tick = float(_normalize_tick_size_decimal(tick_size))
            post_only_price = best_ask - tick
            if post_only_price > 0:
                return post_only_price, "best_ask_post_only_cap"
        _ = midpoint
        return None, "unavailable"

    @staticmethod
    def _parse_float(value: Any) -> float | None:
        try:
            if value is None:
                return None
            return float(value)
        except (TypeError, ValueError):
            return None


def _normalize_price_to_tick(price: float, tick_size: str) -> float:
    tick = _normalize_tick_size_decimal(tick_size)
    value = Decimal(str(price))
    return float(value.quantize(tick, rounding=ROUND_DOWN))


def _normalize_tick_size_decimal(tick_size: str) -> Decimal:
    try:
        tick = Decimal(str(tick_size).strip())
    except Exception:
        return Decimal("0.01")
    if tick <= 0:
        return Decimal("0.01")
    return tick
